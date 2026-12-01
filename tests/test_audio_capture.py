"""Tests for the audio capture helpers.

These cover the behaviours that were expensive to get right on real hardware:
the WASAPI ``auto_convert`` flag (without it a Realtek microphone-array endpoint
records near-silence), the device-resolution priority, and the mixing maths.
Nothing here touches a real audio device.
"""

from __future__ import annotations

import io
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import sounddevice as sd
import soundfile as sf

import main
from core.audio_optimizer import optimize_wav_files
from core.audio_recorder import (
    AudioChunkWriter,
    AudioDeviceSelection,
    AudioRecorderError,
    MeetingAudioRecorder,
    endpoint_match_key,
    find_input_device_by_name,
    load_resampled_mono,
    looks_like_system_capture_device,
    pad_to_length,
)
from core.capture_quality import VoiceBandDetector, input_overflow_warning, loopback_reconnect_warning
from core.meetings import remix_meeting_audio

HOST_APIS = [
    {"name": "MME", "default_input_device": 1, "default_output_device": 4},
    {"name": "Windows WASAPI", "default_input_device": 15, "default_output_device": 13},
]


def make_device(name: str, in_channels: int = 1, out_channels: int = 0, hostapi: int = 1, samplerate: int = 48000):
    """Build the subset of a sounddevice device description that the code reads."""

    return {
        "name": name,
        "max_input_channels": in_channels,
        "max_output_channels": out_channels,
        "hostapi": hostapi,
        "default_samplerate": samplerate,
    }


def query_hostapis(*args):
    """Mirror sounddevice: no argument returns the list, an index returns one dict."""

    if args:
        return HOST_APIS[args[0]]
    return HOST_APIS


class WasapiSettingsTests(unittest.TestCase):
    """Guard auto_convert: losing it silently turns the microphone into silence."""

    def test_wasapi_device_requests_auto_convert(self):
        device = make_device("Varios microfonos (Realtek)", hostapi=1)
        with (
            mock.patch("core.audio_recorder.sd.query_devices", return_value=device),
            mock.patch("core.audio_recorder.sd.query_hostapis", side_effect=query_hostapis),
            mock.patch("core.audio_recorder.sd.WasapiSettings") as settings,
        ):
            MeetingAudioRecorder.wasapi_settings(15)

        settings.assert_called_once_with(auto_convert=True)

    def test_non_wasapi_device_gets_no_extra_settings(self):
        device = make_device("Varios microfonos (Realtek)", hostapi=0)
        with (
            mock.patch("core.audio_recorder.sd.query_devices", return_value=device),
            mock.patch("core.audio_recorder.sd.query_hostapis", side_effect=query_hostapis),
            mock.patch("core.audio_recorder.sd.WasapiSettings") as settings,
        ):
            extra = MeetingAudioRecorder.wasapi_settings(1)

        self.assertIsNone(extra)
        settings.assert_not_called()

    def test_unknown_device_index_is_tolerated(self):
        with mock.patch(
            "core.audio_recorder.sd.query_devices",
            side_effect=sd.PortAudioError("Invalid device"),
        ):
            self.assertIsNone(MeetingAudioRecorder.wasapi_settings(99))


class MicrophoneResolutionTests(unittest.TestCase):
    """The priority order matters: sd.default.device gives the MME endpoint, not WASAPI."""

    def build(self, device_index: int | None = None, name: str | None = None) -> MeetingAudioRecorder:
        return MeetingAudioRecorder(
            output_dir=Path("."),
            devices=AudioDeviceSelection(microphone_device=device_index),
            microphone_device_name=name,
        )

    def test_explicit_device_wins(self):
        with mock.patch("core.audio_recorder.sd.query_hostapis", return_value=HOST_APIS):
            self.assertEqual(self.build(device_index=7).resolve_microphone_device(), 7)

    def test_name_match_wins_over_defaults(self):
        recorder = self.build(name="Auriculares (AirPods Pro)")
        with (
            mock.patch("core.audio_recorder.sd.query_hostapis", return_value=HOST_APIS),
            mock.patch("core.audio_recorder.find_input_device_by_name", return_value=14) as finder,
        ):
            self.assertEqual(recorder.resolve_microphone_device(), 14)

        finder.assert_called_once_with("(AirPods Pro)")

    def test_wasapi_default_wins_over_mme_default(self):
        with (
            mock.patch("core.audio_recorder.sd.query_hostapis", return_value=HOST_APIS),
            mock.patch("core.audio_recorder.sd.default.device", [1, 4]),
        ):
            self.assertEqual(self.build().resolve_microphone_device(), 15)

    def test_falls_back_to_system_default_without_wasapi(self):
        host_apis = [{"name": "MME", "default_input_device": 1, "default_output_device": 4}]
        with (
            mock.patch("core.audio_recorder.sd.query_hostapis", return_value=host_apis),
            mock.patch("core.audio_recorder.sd.default.device", [3, 4]),
        ):
            self.assertEqual(self.build().resolve_microphone_device(), 3)

    def test_raises_when_nothing_is_configured(self):
        host_apis = [{"name": "MME", "default_input_device": 1, "default_output_device": 4}]
        with (
            mock.patch("core.audio_recorder.sd.query_hostapis", return_value=host_apis),
            mock.patch("core.audio_recorder.sd.default.device", [-1, -1]),
        ):
            with self.assertRaises(Exception):
                self.build().resolve_microphone_device()


class EndpointMatchKeyTests(unittest.TestCase):
    """A headset exposes differently named playback and capture endpoints."""

    def test_extracts_the_parenthesised_part(self):
        self.assertEqual(
            endpoint_match_key("Auriculares (AirPods Pro - Find My)"),
            "(AirPods Pro - Find My)",
        )

    def test_pairs_playback_and_capture_names(self):
        playback = endpoint_match_key("Auriculares (AirPods Pro - Find My)")
        capture = "Auriculares con microfono (AirPods Pro - Find My)"
        self.assertIn(playback, capture)

    def test_without_parentheses_returns_the_name(self):
        self.assertEqual(endpoint_match_key("Varios microfonos"), "Varios microfonos")

    def test_collapses_embedded_newlines(self):
        self.assertEqual(endpoint_match_key("Auriculares\n(AirPods)"), "(AirPods)")


class FindInputDeviceTests(unittest.TestCase):
    def test_prefers_wasapi_and_ignores_output_only_endpoints(self):
        devices = [
            make_device("Auriculares (AirPods)", hostapi=0),
            make_device("Altavoces (AirPods)", in_channels=0, out_channels=2, hostapi=1),
            make_device("Auriculares (AirPods)", hostapi=1),
        ]
        with (
            mock.patch("core.audio_recorder.sd.query_devices", return_value=devices),
            mock.patch("core.audio_recorder.sd.query_hostapis", return_value=HOST_APIS),
        ):
            self.assertEqual(find_input_device_by_name("AirPods"), 2)

    def test_returns_fallback_when_only_non_wasapi_matches(self):
        devices = [make_device("Auriculares (AirPods)", hostapi=0)]
        with (
            mock.patch("core.audio_recorder.sd.query_devices", return_value=devices),
            mock.patch("core.audio_recorder.sd.query_hostapis", return_value=HOST_APIS),
        ):
            self.assertEqual(find_input_device_by_name("AirPods"), 0)

    def test_returns_none_without_a_match(self):
        devices = [make_device("Varios microfonos (Realtek)")]
        with (
            mock.patch("core.audio_recorder.sd.query_devices", return_value=devices),
            mock.patch("core.audio_recorder.sd.query_hostapis", return_value=HOST_APIS),
        ):
            self.assertIsNone(find_input_device_by_name("AirPods"))

    def test_empty_hint_returns_none(self):
        self.assertIsNone(find_input_device_by_name("   "))


class SystemCaptureDetectionTests(unittest.TestCase):
    def test_detects_spanish_stereo_mix(self):
        self.assertTrue(looks_like_system_capture_device("Mezcla estereo (Realtek HD Audio Stereo input)"))

    def test_detects_english_stereo_mix(self):
        self.assertTrue(looks_like_system_capture_device("Stereo Mix (Realtek(R) Audio)"))

    def test_detects_loopback_monitor(self):
        self.assertTrue(looks_like_system_capture_device("Monitor of Speakers"))

    def test_rejects_a_plain_microphone(self):
        self.assertFalse(looks_like_system_capture_device("Varios microfonos (Realtek(R) Audio)"))

    def test_rejects_speakers(self):
        self.assertFalse(looks_like_system_capture_device("Altavoces (Realtek(R) Audio)"))


class DeviceListingTests(unittest.TestCase):
    def test_keeps_one_line_per_device_for_names_with_newlines(self):
        devices = [make_device("Auriculares con microfono\n(Hands-Free)", hostapi=1)]
        with (
            mock.patch("core.audio_recorder.sd.query_devices", return_value=devices),
            mock.patch("core.audio_recorder.sd.query_hostapis", return_value=HOST_APIS),
        ):
            listing = MeetingAudioRecorder.list_devices()

        device_lines = [line for line in listing.splitlines() if line.startswith("[")]
        self.assertEqual(len(device_lines), 1)

    def test_marks_system_capture_candidates(self):
        devices = [
            make_device("Mezcla estereo (Realtek)", in_channels=2, hostapi=1),
            make_device("Varios microfonos (Realtek)", in_channels=2, hostapi=1),
        ]
        with (
            mock.patch("core.audio_recorder.sd.query_devices", return_value=devices),
            mock.patch("core.audio_recorder.sd.query_hostapis", return_value=HOST_APIS),
        ):
            listing = MeetingAudioRecorder.list_devices()

        candidates = [line for line in listing.splitlines() if "system-capture-candidate" in line]
        self.assertEqual(len(candidates), 1)


class BoundedWriterTests(unittest.TestCase):
    """A stalled disk must not turn an hours-long meeting into unbounded memory."""

    def test_drops_blocks_instead_of_growing_without_bound(self):
        with tempfile.TemporaryDirectory() as directory:
            writer = AudioChunkWriter(Path(directory) / "system_raw.wav", 8_000, 1, max_blocks=2)

            for _ in range(5):
                writer.write(np.zeros(80, dtype=np.float32))

            self.assertEqual(writer.dropped_blocks, 3)
            writer.start()
            writer.stop()


class AudioMathTests(unittest.TestCase):
    def test_missing_file_loads_as_empty(self):
        self.assertEqual(load_resampled_mono(Path("does-not-exist.wav"), 16000).size, 0)

    def test_none_loads_as_empty(self):
        self.assertEqual(load_resampled_mono(None, 16000).size, 0)

    def test_resamples_to_the_target_rate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tone.wav"
            timeline = np.arange(48000, dtype=np.float32) / 48000
            sf.write(path, np.sin(2 * np.pi * 440 * timeline), 48000, subtype="PCM_16")

            mono = load_resampled_mono(path, 16000)

        self.assertAlmostEqual(len(mono), 16000, delta=50)

    def test_downsamples_stereo_to_mono(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stereo.wav"
            left = np.full(16000, 0.5, dtype=np.float32)
            right = np.full(16000, -0.5, dtype=np.float32)
            sf.write(path, np.stack([left, right], axis=1), 16000, subtype="PCM_16")

            mono = load_resampled_mono(path, 16000)

        self.assertLess(float(np.abs(mono).max()), 0.05)

    def test_pad_to_length_trims(self):
        audio = np.arange(10, dtype=np.float32)
        self.assertEqual(len(pad_to_length(audio, 4)), 4)

    def test_pad_to_length_extends_with_zeros(self):
        padded = pad_to_length(np.ones(3, dtype=np.float32), 5)
        self.assertEqual(len(padded), 5)
        self.assertEqual(float(padded[-1]), 0.0)


class MixToTargetWavTests(unittest.TestCase):
    def test_mix_resamples_and_pads_the_shorter_channel(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            sf.write(output_dir / "system_raw.wav", np.full(48000, 0.3, dtype=np.float32), 48000, subtype="PCM_16")
            sf.write(output_dir / "microphone_raw.wav", np.full(16000, 0.2, dtype=np.float32), 16000, subtype="PCM_16")

            recorder = MeetingAudioRecorder(output_dir=output_dir, target_sample_rate=16000)
            mixed_path = output_dir / "meeting_audio.wav"
            recorder.mix_to_target_wav(mixed_path)

            audio, rate = sf.read(mixed_path)

        self.assertEqual(rate, 16000)
        self.assertAlmostEqual(len(audio), 16000, delta=50)
        self.assertAlmostEqual(float(np.abs(audio).max()), 0.5, delta=0.05)

    def test_mix_raises_when_both_sources_are_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            recorder = MeetingAudioRecorder(output_dir=output_dir, target_sample_rate=16000)

            with self.assertRaises(Exception):
                recorder.mix_to_target_wav(output_dir / "meeting_audio.wav")

    def test_mix_from_saved_tracks_needs_no_recorder(self):
        """The library repairs a folder whose mixed file was lost."""
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            sf.write(output_dir / "system_loopback_raw.wav", np.full(16000, 0.4, dtype=np.float32), 16000, subtype="PCM_16")
            sf.write(output_dir / "microphone_raw.wav", np.full(16000, 0.1, dtype=np.float32), 16000, subtype="PCM_16")

            mixed_path = remix_meeting_audio(output_dir)

            audio, rate = sf.read(mixed_path)

        self.assertEqual(rate, 16000)
        self.assertEqual(mixed_path.name, "meeting_audio.wav")
        self.assertAlmostEqual(float(np.abs(audio).max()), 0.5, delta=0.05)

    def test_remix_mixes_mp3_tracks_when_the_wavs_are_gone(self):
        if shutil.which("ffmpeg") is None:
            self.skipTest("FFmpeg is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            sf.write(output_dir / "microphone_raw.wav", np.full(16000, 0.2, dtype=np.float32), 16000, subtype="PCM_16")
            # The folder as the app leaves it: the track compressed, the WAV gone.
            self.assertFalse(optimize_wav_files(output_dir).warnings)
            self.assertTrue((output_dir / "microphone_raw.mp3").is_file())

            mixed_path = remix_meeting_audio(output_dir)

            audio, rate = sf.read(mixed_path)

        self.assertEqual(rate, 16000)
        self.assertGreater(len(audio), 0)

    def test_remix_keeps_an_existing_mix_and_lists_nothing_to_do(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            mixed = output_dir / "meeting_audio.mp3"
            mixed.write_bytes(b"not really an mp3")
            self.assertEqual(remix_meeting_audio(output_dir), mixed)

    def test_remix_refuses_a_folder_without_tracks(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                remix_meeting_audio(Path(tmp))

    def test_stop_mixes_even_when_the_capture_fails_to_close(self):
        """A WASAPI hiccup used to cost the meeting its playable audio."""
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            sf.write(output_dir / "system_raw.wav", np.full(8000, 0.3, dtype=np.float32), 16000, subtype="PCM_16")
            recorder = MeetingAudioRecorder(output_dir=output_dir, target_sample_rate=16000)
            recorder._started_at = 0.0

            with mock.patch.object(
                recorder,
                "_stop_capture",
                side_effect=AudioRecorderError("Se interrumpio la captura WASAPI"),
            ):
                result = recorder.stop()

            self.assertTrue((output_dir / "meeting_audio.wav").is_file())
            self.assertEqual(result.mixed_wav.name, "meeting_audio.wav")
            self.assertIn("WASAPI", result.close_warning or "")

    def test_stop_without_errors_reports_no_close_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            sf.write(output_dir / "system_raw.wav", np.full(8000, 0.3, dtype=np.float32), 16000, subtype="PCM_16")
            recorder = MeetingAudioRecorder(output_dir=output_dir, target_sample_rate=16000)
            recorder._started_at = 0.0

            with mock.patch.object(recorder, "_stop_capture"):
                result = recorder.stop()

            self.assertIsNone(result.close_warning)


class SessionPeakTests(unittest.TestCase):
    """Session peaks back the post-recording silent-channel warning."""

    def test_records_the_highest_peak_per_source(self):
        recorder = MeetingAudioRecorder(output_dir=Path("."))
        recorder.record_level("system", np.array([[0.2], [0.1]], dtype=np.float32))
        recorder.record_level("system", np.array([[0.05]], dtype=np.float32))
        recorder.record_level("microphone", np.array([[0.4]], dtype=np.float32))

        peaks = recorder.session_peaks()

        self.assertAlmostEqual(peaks["system"], 0.2)
        self.assertAlmostEqual(peaks["microphone"], 0.4)

    def test_handles_mono_and_multichannel_input(self):
        recorder = MeetingAudioRecorder(output_dir=Path("."))
        recorder.record_level("system", np.array([0.3, -0.6], dtype=np.float32))
        self.assertAlmostEqual(recorder.session_peaks()["system"], 0.6)

    def test_ignores_empty_buffers(self):
        recorder = MeetingAudioRecorder(output_dir=Path("."))
        recorder.record_level("system", np.array([], dtype=np.float32))
        self.assertEqual(recorder.session_peaks()["system"], 0.0)


class SilenceAutostopTests(unittest.TestCase):
    """The silence auto-stop is what bounds a recording nobody stopped.

    Without it a meeting that ended kept writing system-loopback silence for
    hours, so these cover the boundary between "the meeting is running" and
    "the meeting is over".
    """

    def setUp(self):
        self.clock = 1_000.0
        patcher = mock.patch("core.audio_recorder.time.monotonic", side_effect=lambda: self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.recorder = MeetingAudioRecorder(output_dir=Path("."))

    def start_recording(self) -> None:
        self.recorder._started_at = self.clock

    def advance(self, seconds: float) -> None:
        self.clock += seconds

    def speak(self, amplitude: float = 0.2) -> None:
        self.recorder.record_level("microphone", np.full(160, amplitude, dtype=np.float32))

    def test_never_stops_a_recording_that_captured_no_audio(self):
        self.start_recording()
        self.advance(3_600)

        self.assertFalse(self.recorder.has_audio_activity())
        self.assertGreaterEqual(self.recorder.silence_seconds(), 3_600)
        self.assertFalse(self.recorder.silence_autostop_due(600.0))

    def test_audio_restarts_the_silence_clock(self):
        self.start_recording()
        self.advance(500)
        self.speak()
        self.advance(500)

        self.assertTrue(self.recorder.has_audio_activity())
        self.assertAlmostEqual(self.recorder.silence_seconds(), 500.0)
        self.assertFalse(self.recorder.silence_autostop_due(600.0))

    def test_stops_after_the_timeout_without_audio(self):
        self.start_recording()
        self.speak()
        self.advance(601)

        self.assertTrue(self.recorder.silence_autostop_due(600.0))

    def test_low_noise_does_not_count_as_audio(self):
        self.start_recording()
        self.speak(0.001)
        self.advance(601)

        self.assertFalse(self.recorder.has_audio_activity())
        self.assertFalse(self.recorder.silence_autostop_due(600.0))

    def test_zero_timeout_disables_the_autostop(self):
        self.start_recording()
        self.speak()
        self.advance(3_600)

        self.assertFalse(self.recorder.silence_autostop_due(0.0))

    def test_loopback_audio_counts_as_activity(self):
        loopback = mock.Mock()
        loopback.last_activity_at.side_effect = lambda: self.clock
        self.recorder._loopback = loopback
        self.start_recording()
        self.advance(601)

        self.assertTrue(self.recorder.has_audio_activity())
        self.assertFalse(self.recorder.silence_autostop_due(600.0))

    def test_idle_recorder_reports_no_silence(self):
        self.advance(3_600)

        self.assertEqual(self.recorder.silence_seconds(), 0.0)
        self.assertFalse(self.recorder.silence_autostop_due(600.0))


class _SilenceStubRecorder:

    def __init__(self, due_after_polls: int) -> None:
        self.polls = 0
        self.due_after_polls = due_after_polls

    def elapsed_seconds(self) -> float:
        return float(self.polls)

    def levels(self) -> dict[str, float]:
        return {"system": 0.0, "microphone": 0.0}

    def silence_seconds(self) -> float:
        return float(self.polls) * 60.0

    def silence_autostop_due(self, timeout_seconds: float) -> bool:
        self.polls += 1
        return self.polls > self.due_after_polls

    def system_stalled_seconds(self) -> float:
        return 0.0

    def system_voice_silence_seconds(self) -> float:
        return 0.0

    def has_voice_activity(self) -> bool:
        return True

    def record_level(self, *_args) -> None:
        pass


class RecordingStatusLoopTests(unittest.TestCase):
    def test_loop_exits_and_reports_when_silence_limit_is_reached(self):
        recorder = _SilenceStubRecorder(due_after_polls=2)
        stream = io.StringIO()
        with (
            mock.patch("sys.stdout", stream),
            mock.patch("main.time.sleep"),
        ):
            main._run_recording_status(
                recorder,  # type: ignore[arg-type]
                threading.Event(),
                max_seconds=0.0,
                silence_stop_seconds=600.0,
            )

        self.assertIn("se detiene la grabacion automaticamente", stream.getvalue())


class VoiceBandDetectorTests(unittest.TestCase):
    """The "does the meeting continue?" prompt has to react to voice, not to noise."""

    sample_rate = 48_000

    def tone(self, frequency: float, amplitude: float = 0.3, seconds: float = 0.02) -> np.ndarray:
        samples = int(self.sample_rate * seconds)
        times = np.arange(samples) / self.sample_rate
        return (amplitude * np.sin(2 * np.pi * frequency * times)).astype(np.float32)

    def test_speech_band_tone_counts_as_voice(self):
        detector = VoiceBandDetector(self.sample_rate)

        self.assertTrue(detector.is_voice(self.tone(500)))

    def test_high_frequency_tone_is_not_voice(self):
        detector = VoiceBandDetector(self.sample_rate)

        self.assertFalse(detector.is_voice(self.tone(9_000)))

    def test_broadband_noise_is_not_voice(self):
        detector = VoiceBandDetector(self.sample_rate)
        noise = np.random.default_rng(7).normal(0.0, 0.05, int(self.sample_rate * 0.02)).astype(np.float32)

        self.assertFalse(detector.is_voice(noise))

    def test_quiet_speech_band_tone_is_not_voice(self):
        detector = VoiceBandDetector(self.sample_rate)

        self.assertFalse(detector.is_voice(self.tone(500, amplitude=0.001)))

    def test_short_blocks_are_ignored(self):
        detector = VoiceBandDetector(self.sample_rate)

        self.assertFalse(detector.is_voice(np.zeros(8, dtype=np.float32)))

    def test_check_analyses_at_most_once_per_interval(self):
        detector = VoiceBandDetector(self.sample_rate)
        voice = self.tone(500)

        self.assertTrue(detector.check(voice, 10.0))
        self.assertFalse(detector.check(voice, 10.05))
        self.assertTrue(detector.check(voice, 10.2))

    def test_the_band_mask_is_cached_per_block_size(self):
        detector = VoiceBandDetector(self.sample_rate)

        detector.is_voice(self.tone(500))
        detector.is_voice(self.tone(500))

        self.assertEqual(list(detector._band_masks), [len(self.tone(500))])


class RecorderVoiceTrackingTests(unittest.TestCase):
    """Voice silence drives the continuity prompt; energy silence drives the auto-stop."""

    def setUp(self):
        self.clock = 1_000.0
        patcher = mock.patch("core.audio_recorder.time.monotonic", side_effect=lambda: self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.recorder = MeetingAudioRecorder(output_dir=Path("."))
        self.recorder._started_at = self.clock

    def advance(self, seconds: float) -> None:
        self.clock += seconds

    def speak(self) -> None:
        samples = np.arange(960) / 48_000
        tone = (0.3 * np.sin(2 * np.pi * 500 * samples)).astype(np.float32)
        self.recorder.record_level("microphone", tone[:, None], sample_rate=48_000)

    def record_system_voice(self) -> None:
        samples = np.arange(960) / 48_000
        tone = (0.3 * np.sin(2 * np.pi * 500 * samples)).astype(np.float32)
        self.recorder.record_level("system", tone[:, None], sample_rate=48_000)

    def noise(self) -> None:
        samples = np.arange(960) / 48_000
        tone = (0.3 * np.sin(2 * np.pi * 9_000 * samples)).astype(np.float32)
        self.recorder.record_level("microphone", tone[:, None], sample_rate=48_000)

    def test_speech_band_audio_marks_voice_activity(self):
        self.speak()

        self.assertTrue(self.recorder.has_voice_activity())
        self.assertAlmostEqual(self.recorder.voice_silence_seconds(), 0.0)

    def test_out_of_band_audio_keeps_voice_silence_running(self):
        self.noise()
        self.advance(200)

        self.assertFalse(self.recorder.has_voice_activity())
        self.assertAlmostEqual(self.recorder.voice_silence_seconds(), 200.0)

    def test_voice_resets_the_prompt_clock(self):
        self.speak()
        self.advance(100)
        self.speak()
        self.advance(50)

        self.assertAlmostEqual(self.recorder.voice_silence_seconds(), 50.0)

    def test_system_stall_is_measured_from_the_last_delivered_block(self):
        self.recorder.record_level("system", np.zeros((480, 1), dtype=np.float32), sample_rate=48_000)
        self.advance(45)

        self.assertAlmostEqual(self.recorder.system_stalled_seconds(), 45.0)

    def test_system_stall_counts_from_the_recording_start_before_any_block(self):
        self.advance(20)

        self.assertAlmostEqual(self.recorder.system_stalled_seconds(), 20.0)

    def test_system_voice_silence_tracks_the_meeting_channel_only(self):
        self.speak()  # only the microphone has voice
        self.advance(120)

        self.assertAlmostEqual(self.recorder.system_voice_silence_seconds(), 120.0)
        self.assertFalse(self.recorder.has_system_voice())

    def test_meeting_voice_resets_the_system_voice_clock(self):
        self.speak()
        self.advance(120)
        self.record_system_voice()
        self.advance(30)

        self.assertTrue(self.recorder.has_system_voice())
        self.assertAlmostEqual(self.recorder.system_voice_silence_seconds(), 30.0)

    def test_the_stall_of_the_finished_session_survives_the_stop(self):
        self.recorder.record_level("system", np.zeros((480, 1), dtype=np.float32), sample_rate=48_000)
        self.advance(120)
        with (
            mock.patch.object(self.recorder, "_stop_capture"),
            mock.patch.object(self.recorder, "mix_to_target_wav"),
        ):
            self.recorder.stop()

        self.assertAlmostEqual(self.recorder.system_stalled_seconds(), 120.0)


class _StubRecorder:
    """Minimal duck type for the capture-quality reporter."""

    def __init__(self, peaks: dict[str, float], stalled_seconds: float = 0.0) -> None:
        self._peaks = peaks
        self._stalled_seconds = stalled_seconds

    def session_peaks(self) -> dict[str, float]:
        return self._peaks

    def system_stalled_seconds(self) -> float:
        return self._stalled_seconds

    def system_reconnects(self) -> int:
        return 0

    def elapsed_seconds(self) -> float:
        return 3_600.0


class CaptureQualityWarningTests(unittest.TestCase):
    def report(
        self,
        peaks: dict[str, float],
        system_only: bool = False,
        stalled_seconds: float = 0.0,
        reconnects: int = 0,
    ) -> str:
        stream = io.StringIO()
        with mock.patch("sys.stdout", stream):
            main.report_capture_quality(
                _StubRecorder(peaks, stalled_seconds),  # type: ignore[arg-type]
                system_only,
                3_600.0,
                15.0,
                reconnects,
            )
        return stream.getvalue()

    def test_warns_when_both_channels_are_silent(self):
        text = self.report({"system": 0.0, "microphone": 0.0})
        self.assertIn("AVISO", text)
        self.assertIn("SISTEMA", text)
        self.assertIn("MICROFONO", text)

    def test_warns_when_a_channel_is_very_low(self):
        text = self.report({"system": 0.2, "microphone": 0.001})
        self.assertIn("muy bajo", text)

    def test_is_quiet_when_both_channels_have_signal(self):
        text = self.report({"system": 0.2, "microphone": 0.1})
        self.assertNotIn("AVISO", text)
        self.assertIn("Niveles grabados", text)

    def test_system_only_does_not_warn_about_the_microphone(self):
        text = self.report({"system": 0.2, "microphone": 0.0}, system_only=True)
        self.assertNotIn("AVISO", text)
        self.assertNotIn("MICROFONO", text)

    def test_reports_a_stalled_system_channel_with_its_minute(self):
        text = self.report({"system": 0.2, "microphone": 0.1}, stalled_seconds=1_800.0)

        self.assertIn("AVISO", text)
        self.assertIn("dejo de recibir audio en el minuto 30", text)

    def test_no_stall_warning_for_a_healthy_system_channel(self):
        text = self.report({"system": 0.2, "microphone": 0.1}, stalled_seconds=1.0)

        self.assertNotIn("dejo de recibir", text)

    def test_reports_reopened_system_channels(self):
        text = self.report({"system": 0.2, "microphone": 0.1}, reconnects=2)

        self.assertIn("se reanudo 2 veces", text)

    def test_no_reconnect_warning_without_reconnects(self):
        text = self.report({"system": 0.2, "microphone": 0.1})

        self.assertNotIn("se reanudo", text)


class LoopbackReconnectWarningTests(unittest.TestCase):
    def test_no_warning_without_reconnects(self):
        self.assertIsNone(loopback_reconnect_warning(0))

    def test_uses_the_singular_for_one_reconnect(self):
        self.assertIn("1 vez", loopback_reconnect_warning(1) or "")

    def test_uses_the_plural_for_many_reconnects(self):
        self.assertIn("4 veces", loopback_reconnect_warning(4) or "")


class InputOverflowWarningTests(unittest.TestCase):
    def test_no_warning_without_overflows(self):
        self.assertIsNone(input_overflow_warning(0))

    def test_reports_the_overflow_count(self):
        self.assertIn("3 desbordamientos", input_overflow_warning(3) or "")


if __name__ == "__main__":
    unittest.main()
