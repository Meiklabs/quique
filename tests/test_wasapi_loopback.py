from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from core.audio_recorder import AudioChunkWriter, AudioRecorderError, MeetingAudioRecorder
from core.capture_quality import VoiceBandDetector
from core.wasapi_loopback import LoopbackDevice, WasapiLoopbackRecorder


def device(index: int, name: str, default: bool = False) -> LoopbackDevice:
    return LoopbackDevice(index, name + " [Loopback]", 2, 48000, default)


class LoopbackSelectionTests(unittest.TestCase):
    def resolve(self, devices, index=None, name=None):
        recorder = WasapiLoopbackRecorder(Path("."), device_index=index, device_name_hint=name)
        with mock.patch("core.wasapi_loopback.list_loopback_devices", return_value=devices):
            return recorder.resolve_device()

    def test_selected_output_is_resolved_after_index_changes(self):
        selected = device(21, "AirPods")
        self.assertEqual(self.resolve([selected], index=14, name="AirPods"), selected)

    def test_reused_index_does_not_capture_another_output(self):
        selected = device(21, "AirPods")
        self.assertEqual(
            self.resolve([device(14, "Speakers", True), selected], index=14, name="AirPods"),
            selected,
        )

    def test_disconnected_output_does_not_fall_back_to_default_or_partial_match(self):
        for available in ([device(14, "Speakers", True)], [device(14, "AirPods Other", True)]):
            with self.subTest(devices=available), self.assertRaisesRegex(
                AudioRecorderError, "Actualizar dispositivos"
            ):
                self.resolve(available, index=14, name="AirPods")

    def test_duplicate_names_without_matching_index_are_rejected(self):
        with self.assertRaisesRegex(AudioRecorderError, "identificar de forma unica"):
            self.resolve([device(20, "AirPods"), device(21, "AirPods")], index=14, name="AirPods")

    def test_unchanged_index_and_name_are_preserved(self):
        selected = device(14, "AirPods")
        self.assertEqual(self.resolve([selected], index=14, name="AirPods"), selected)

    def test_cli_index_hint_and_default_selection_are_preserved(self):
        devices = [device(20, "Speakers"), device(21, "AirPods", True)]
        self.assertEqual(self.resolve(devices, index=20), devices[0])
        self.assertEqual(self.resolve(devices, name="air"), devices[1])
        self.assertEqual(self.resolve(devices), devices[1])
        with self.assertRaisesRegex(AudioRecorderError, "14 no existe"):
            self.resolve(devices, index=14)

    def test_start_resolves_with_the_engine_that_opens_the_stream(self):
        with tempfile.TemporaryDirectory() as directory:
            recorder = WasapiLoopbackRecorder(
                Path(directory), device_index=14, device_name_hint="AirPods"
            )
            pyaudio = mock.Mock(paFloat32=1, paWASAPI=13)
            engine = pyaudio.PyAudio.return_value
            selected = device(21, "AirPods")
            with (
                mock.patch("core.wasapi_loopback._import_pyaudio", return_value=pyaudio),
                mock.patch("core.wasapi_loopback._list_loopback_devices", return_value=[selected]) as listing,
                mock.patch("core.wasapi_loopback.AudioChunkWriter"),
                mock.patch("core.wasapi_loopback.threading.Thread"),
            ):
                self.assertEqual(recorder.start(), selected)
            listing.assert_called_once_with(engine, pyaudio)
            pyaudio.PyAudio.assert_called_once_with()
            self.assertEqual(engine.open.call_args.kwargs["input_device_index"], 21)

    def test_missing_output_terminates_engine_without_opening_stream(self):
        with tempfile.TemporaryDirectory() as directory:
            recorder = WasapiLoopbackRecorder(
                Path(directory), device_index=14, device_name_hint="AirPods"
            )
            pyaudio = mock.Mock(paWASAPI=13)
            engine = pyaudio.PyAudio.return_value
            with (
                mock.patch("core.wasapi_loopback._import_pyaudio", return_value=pyaudio),
                mock.patch("core.wasapi_loopback._list_loopback_devices", return_value=[device(14, "Speakers")]),
                self.assertRaises(AudioRecorderError),
            ):
                recorder.start()
            engine.open.assert_not_called()
            engine.terminate.assert_called_once_with()

    def test_capture_error_offers_backend_specific_recovery(self):
        for backend in ("wasapi-loopback", "stereo-mix"):
            with self.subTest(backend=backend), tempfile.TemporaryDirectory() as directory:
                recorder = MeetingAudioRecorder(Path(directory), backend=backend)
                with (
                    mock.patch.object(recorder, "_start_wasapi_loopback", side_effect=AudioRecorderError("missing")),
                    mock.patch.object(recorder, "_start_system_loopback", side_effect=AudioRecorderError("missing")),
                    self.assertRaises(AudioRecorderError) as error,
                ):
                    recorder.start()
                message = str(error.exception)
                if backend == "wasapi-loopback":
                    self.assertIn("--loopback-device", message)
                    self.assertNotIn("system-capture-candidate", message)
                else:
                    self.assertIn("system-capture-candidate", message)
                self.assertIn("missing", message)


class CaptureShutdownTests(unittest.TestCase):
    def test_restart_is_blocked_while_previous_capture_thread_is_alive(self):
        recorder = WasapiLoopbackRecorder(Path("."))
        recorder._thread = mock.Mock()
        recorder._thread.is_alive.return_value = True
        with (
            mock.patch("core.wasapi_loopback._import_pyaudio") as pyaudio,
            self.assertRaisesRegex(AudioRecorderError, "Reinicia la aplicacion"),
        ):
            recorder.start()
        pyaudio.assert_not_called()

    def test_shutdown_failure_still_produces_readable_system_and_microphone_wavs(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            recorder = MeetingAudioRecorder(output)
            recorder._started_at = 1.0
            loopback = WasapiLoopbackRecorder(output)
            loopback._started_at = 1.0
            loopback._stream = mock.Mock()
            loopback._stream.stop_stream.side_effect = OSError("Stream not open")
            loopback._engine = mock.Mock()
            system_writer = AudioChunkWriter(loopback.raw_path, 48000, 2)
            mic_path = output / "microphone_raw.wav"
            mic_writer = AudioChunkWriter(mic_path, 48000, 1)
            system_writer.start()
            mic_writer.start()
            loopback._writer = system_writer
            recorder._loopback = loopback
            recorder._writers = [mic_writer]
            system_writer.write(np.ones((2048, 2), dtype=np.float32) * 0.1)
            mic_writer.write(np.ones((1024, 1), dtype=np.float32) * 0.1)
            try:
                # The streams failed to close, but both tracks are on disk, so the
                # recording is worth keeping: the failure becomes a warning and
                # the mixed file the library plays is still produced.
                result = recorder.stop()
                self.assertIn("Stream not open", result.close_warning or "")
                self.assertFalse(system_writer._thread.is_alive())
                self.assertFalse(mic_writer._thread.is_alive())
                self.assertEqual(sf.info(loopback.raw_path).frames, 2048)
                self.assertEqual(sf.info(mic_path).frames, 1024)
                self.assertTrue((output / "meeting_audio.wav").is_file())
            finally:
                if system_writer._thread.is_alive():
                    system_writer.stop()
                if mic_writer._thread.is_alive():
                    mic_writer.stop()

    def test_loopback_stop_finalizes_writer_even_when_stream_stop_fails(self):
        recorder = WasapiLoopbackRecorder(Path("."))
        recorder._started_at = 1.0
        stream = recorder._stream = mock.Mock()
        stream.stop_stream.side_effect = OSError("Stream not open")
        engine = recorder._engine = mock.Mock()
        writer = recorder._writer = mock.Mock()

        with self.assertRaisesRegex(AudioRecorderError, "Stream not open"):
            recorder.stop()

        stream.close.assert_called_once_with()
        engine.terminate.assert_called_once_with()
        writer.stop.assert_called_once_with()
        self.assertIsNone(recorder._started_at)

    def test_meeting_stop_finalizes_all_sources_when_loopback_stop_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            recorder = MeetingAudioRecorder(Path(directory))
            recorder._started_at = 1.0
            loopback = recorder._loopback = mock.Mock()
            # A path that exists in the folder listing but has no samples: the
            # capture closed badly and there is nothing to mix.
            loopback.raw_path = Path(directory) / "system_loopback_raw.wav"
            loopback.stop.side_effect = AudioRecorderError("Stream not open")
            loopback.session_peak.return_value = 0.1
            writer = mock.Mock(dropped_blocks=0)
            recorder._writers = [writer]

            # Both failures reach the caller: the close one explains what broke.
            with self.assertRaisesRegex(AudioRecorderError, "Stream not open"):
                recorder.stop()

            writer.stop.assert_called_once_with()
            self.assertIsNone(recorder._loopback)
            self.assertIsNone(recorder._started_at)

    def test_meeting_closes_stream_even_when_stopping_it_fails(self):
        recorder = MeetingAudioRecorder(Path("."))
        recorder._started_at = 1.0
        stream = mock.Mock()
        stream.stop.side_effect = OSError("Stream not open")
        recorder._streams = [stream]
        writer = mock.Mock(dropped_blocks=0)
        recorder._writers = [writer]

        with self.assertRaisesRegex(AudioRecorderError, "Stream not open"):
            recorder.stop()

        stream.close.assert_called_once_with()
        writer.stop.assert_called_once_with()
        self.assertIsNone(recorder._started_at)

    def test_multiple_shutdown_errors_do_not_skip_other_resources(self):
        recorder = WasapiLoopbackRecorder(Path("."))
        recorder._started_at = 1.0
        recorder._stream = mock.Mock()
        recorder._stream.stop_stream.side_effect = OSError("stop failed")
        recorder._stream.close.side_effect = OSError("close failed")
        recorder._engine = mock.Mock()
        recorder._engine.terminate.side_effect = OSError("terminate failed")
        writer = recorder._writer = mock.Mock()
        writer.stop.side_effect = AudioRecorderError("disk failed")
        with self.assertRaises(AudioRecorderError) as error:
            recorder.stop()
        for message in ("stop failed", "close failed", "terminate failed", "disk failed"):
            self.assertIn(message, str(error.exception))
        writer.stop.assert_called_once_with()
        self.assertIsNone(recorder._engine)
        self.assertIsNone(recorder._stream)
        self.assertIsNone(recorder._writer)
        self.assertIsNone(recorder._started_at)

    def test_all_streams_and_writers_are_closed_even_if_one_of_each_fails(self):
        recorder = MeetingAudioRecorder(Path("."))
        recorder._started_at = 1.0
        good_stream, bad_stream = mock.Mock(), mock.Mock()
        bad_stream.stop.side_effect = OSError("stream failed")
        good_writer, bad_writer = mock.Mock(dropped_blocks=0), mock.Mock(dropped_blocks=0)
        bad_writer.stop.side_effect = AudioRecorderError("writer failed")
        recorder._streams = [good_stream, bad_stream]
        recorder._writers = [good_writer, bad_writer]
        with self.assertRaises(AudioRecorderError) as error:
            recorder.stop()
        self.assertIn("stream failed", str(error.exception))
        self.assertIn("writer failed", str(error.exception))
        good_stream.close.assert_called_once_with()
        bad_stream.close.assert_called_once_with()
        good_writer.stop.assert_called_once_with()
        self.assertEqual(recorder._streams, [])
        self.assertEqual(recorder._writers, [])

    def test_microphone_start_failure_stops_running_loopback(self):
        with tempfile.TemporaryDirectory() as directory:
            recorder = MeetingAudioRecorder(Path(directory), backend="wasapi-loopback")
            loopback = mock.Mock()
            loopback.session_peak.return_value = 0.1

            def start_loopback():
                recorder._loopback = loopback

            with (
                mock.patch.object(recorder, "_start_wasapi_loopback", side_effect=start_loopback),
                mock.patch.object(
                    recorder, "_start_microphone_capture", side_effect=AudioRecorderError("mic failed")
                ),
                self.assertRaisesRegex(AudioRecorderError, "mic failed"),
            ):
                recorder.start()
            loopback.stop.assert_called_once_with()
            self.assertIsNone(recorder._loopback)

    def test_pump_failure_is_reported_after_writer_is_finalized(self):
        recorder = WasapiLoopbackRecorder(Path("."))
        recorder.device = device(21, "AirPods")
        recorder._started_at = 1.0
        recorder._stream = mock.Mock()
        recorder._stream.read.side_effect = OSError("device disconnected")
        recorder._engine = mock.Mock()
        writer = recorder._writer = mock.Mock()
        with mock.patch("core.wasapi_loopback.logger.exception") as log:
            recorder._pump()
        log.assert_called_once()
        with self.assertRaisesRegex(AudioRecorderError, "device disconnected"):
            recorder.stop()
        writer.stop.assert_called_once_with()

    def test_pump_does_not_report_read_failure_during_requested_shutdown(self):
        recorder = WasapiLoopbackRecorder(Path("."))
        recorder.device = device(21, "AirPods")
        stream = recorder._stream = mock.Mock()
        recorder._writer = mock.Mock()

        def interrupted_read(*args, **kwargs):
            recorder._stop_flag.set()
            raise OSError("Stream not open")

        stream.read.side_effect = interrupted_read
        with mock.patch("core.wasapi_loopback.logger.exception") as log:
            recorder._pump()
        self.assertIsNone(recorder._capture_error)
        log.assert_not_called()

    def _pump_blocks(self, blocks: list[np.ndarray]) -> WasapiLoopbackRecorder:
        recorder = WasapiLoopbackRecorder(Path("."))
        recorder.device = device(21, "AirPods")
        recorder._voice_detector = VoiceBandDetector(48_000)
        stream = recorder._stream = mock.Mock()
        recorder._writer = mock.Mock()
        payloads = [block.astype(np.float32).tobytes() for block in blocks]

        def read(*_args, **_kwargs):
            if payloads:
                return payloads.pop(0)
            recorder._stop_flag.set()
            return b""

        stream.read.side_effect = read
        recorder._pump()
        return recorder

    def test_pump_marks_loopback_audio_as_activity(self):
        recorder = self._pump_blocks([np.full((1024, 2), 0.3, dtype=np.float32)])

        self.assertIsNotNone(recorder.last_activity_at())

    def test_pump_leaves_loopback_silence_without_activity(self):
        recorder = self._pump_blocks([np.zeros((1024, 2), dtype=np.float32)])

        self.assertIsNone(recorder.last_activity_at())

    def test_pump_marks_voice_only_for_speech_band_audio(self):
        times = np.arange(1024) / 48_000
        voice = np.tile((0.3 * np.sin(2 * np.pi * 500 * times))[:, None], (1, 2)).astype(np.float32)
        high_tone = np.tile((0.3 * np.sin(2 * np.pi * 9_000 * times))[:, None], (1, 2)).astype(np.float32)

        self.assertIsNotNone(self._pump_blocks([voice]).last_voice_at())
        self.assertIsNone(self._pump_blocks([high_tone]).last_voice_at())

    def test_pump_only_resets_the_stall_clock_when_data_arrives(self):
        recorder = WasapiLoopbackRecorder(Path("."))
        recorder._started_at = 100.0
        with mock.patch("core.wasapi_loopback.time.monotonic", return_value=130.0):
            self.assertEqual(recorder.stalled_seconds(), 30.0)

        recorder._last_block_at = 132.0
        with mock.patch("core.wasapi_loopback.time.monotonic", return_value=140.0):
            self.assertEqual(recorder.stalled_seconds(), 8.0)

    def test_delivered_block_keeps_the_stall_clock_current(self):
        recorder = self._pump_blocks([np.zeros((1024, 2), dtype=np.float32)])

        self.assertLess(recorder.stalled_seconds(), 1.0)

    def test_watchdog_reopens_a_starved_stream(self):
        recorder = WasapiLoopbackRecorder(Path("."))
        recorder._started_at = 1.0
        recorder.device = device(21, "AirPods")
        with (
            mock.patch("core.wasapi_loopback.time.monotonic", return_value=600.0),
            mock.patch.object(recorder, "_reopen_stream") as reopen,
        ):
            recorder._watchdog_tick()

        reopen.assert_called_once_with()
        self.assertEqual(recorder._reconnect_attempts, 1)

    def test_watchdog_waits_while_audio_is_arriving(self):
        recorder = WasapiLoopbackRecorder(Path("."), stall_seconds=15.0)
        recorder._started_at = 1.0
        recorder._last_block_at = 590.0
        with (
            mock.patch("core.wasapi_loopback.time.monotonic", return_value=600.0),
            mock.patch.object(recorder, "_reopen_stream") as reopen,
        ):
            recorder._watchdog_tick()

        reopen.assert_not_called()

    def test_watchdog_gives_up_and_reports_after_the_attempt_limit(self):
        recorder = WasapiLoopbackRecorder(Path("."), stall_seconds=15.0, max_reconnects=2)
        recorder._started_at = 1.0
        with (
            mock.patch("core.wasapi_loopback.time.monotonic", return_value=600.0),
            mock.patch.object(recorder, "_reopen_stream", side_effect=OSError("gone")) as reopen,
        ):
            recorder._watchdog_tick()
            recorder._watchdog_tick()
            recorder._watchdog_tick()

        self.assertEqual(reopen.call_count, 2)
        self.assertIn("no se pudo reabrir", recorder._capture_error or "")

    def test_pump_does_not_report_errors_during_a_requested_reopen(self):
        recorder = WasapiLoopbackRecorder(Path("."))
        recorder.device = device(21, "AirPods")
        stream = recorder._stream = mock.Mock()
        recorder._writer = mock.Mock()
        recorder._reopen_requested = True
        stream.read.side_effect = OSError("stream aborted")

        recorder._pump()

        self.assertIsNone(recorder._capture_error)

    def test_reopen_keeps_the_writer_and_counts_the_reconnect(self):
        recorder = WasapiLoopbackRecorder(Path("."))
        recorder.device = device(21, "AirPods")
        recorder._engine = mock.Mock()
        recorder._pyaudio = mock.Mock()
        recorder._pyaudio.paFloat32 = 1
        recorder._writer = mock.Mock()
        recorder._stream = mock.Mock()
        recorder._thread = None
        payload = np.zeros((1024, 2), dtype=np.float32).tobytes()
        reads = {"count": 0}

        def read(*_args, **_kwargs):
            reads["count"] += 1
            if reads["count"] == 1:
                return payload
            recorder._stop_flag.set()
            return b""

        new_stream = recorder._engine.open.return_value
        new_stream.read.side_effect = read
        recorder._reopen_stream()
        if recorder._thread is not None:
            recorder._thread.join(timeout=5)

        self.assertEqual(recorder.reconnects, 1)
        self.assertIs(recorder._stream, new_stream)
        self.assertFalse(recorder._reopen_requested)
        recorder._writer.write.assert_called_once()

    def test_successful_stop_still_mixes_finalized_wavs(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            recorder = MeetingAudioRecorder(output)
            recorder._started_at = 1.0
            recorder._system_raw_path = output / "system_raw.wav"
            recorder._microphone_raw_path = output / "microphone_raw.wav"
            for path in (recorder._system_raw_path, recorder._microphone_raw_path):
                writer = AudioChunkWriter(path, 16000, 1)
                writer.start()
                writer.write(np.ones((1600, 1), dtype=np.float32) * 0.1)
                recorder._writers.append(writer)
            result = recorder.stop()
            self.assertEqual(sf.info(result.mixed_wav).frames, 1600)
            self.assertEqual(recorder._writers, [])
            self.assertIsNone(recorder._started_at)
