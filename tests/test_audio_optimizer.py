from __future__ import annotations

import io
import math
import shutil
import struct
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from core.audio_optimizer import optimize_wav_files, read_mp3_duration


class AudioOptimizerTests(unittest.TestCase):
    def test_no_wavs_needs_no_ffmpeg(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            with mock.patch("core.audio_optimizer.shutil.which") as which:
                report = optimize_wav_files(Path(temporary_dir))
            which.assert_not_called()
            self.assertEqual(report.converted, ())
            self.assertEqual(report.warnings, ())

    def test_empty_or_duration_mismatch_output_preserves_source(self):
        for duration in (None, 4.0):
            with self.subTest(duration=duration), tempfile.TemporaryDirectory() as temporary_dir:
                meeting_dir = Path(temporary_dir)
                wav_path = meeting_dir / "meeting_audio.wav"
                self._write_wav(wav_path)

                def encode(command, **kwargs):
                    Path(command[-1]).write_bytes(b"" if duration is None else b"fake MP3")
                    return subprocess.CompletedProcess(command, 0, "", "")

                with (
                    mock.patch("core.audio_optimizer.shutil.which", return_value="ffmpeg"),
                    mock.patch("core.audio_optimizer.subprocess.run", side_effect=encode),
                    mock.patch("core.audio_optimizer._validate_mp3", return_value=duration),
                ):
                    report = optimize_wav_files(meeting_dir)
                self.assertTrue(wav_path.exists())
                self.assertTrue(report.warnings)
                self.assertFalse((meeting_dir / "meeting_audio.mp3").exists())
                self.assertFalse((meeting_dir / ".meeting_audio.converting.mp3").exists())

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is not installed")
    def test_retry_after_missing_ffmpeg_converts_without_changing_documents(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir)
            wav_path = meeting_dir / "meeting_audio.wav"
            self._write_wav(wav_path)
            documents = ("transcript_raw.md", "meeting_report.md", "meeting_title.txt")
            for name in documents:
                (meeting_dir / name).write_text("Original document", encoding="utf-8")
            with mock.patch("core.audio_optimizer.shutil.which", return_value=None):
                self.assertTrue(optimize_wav_files(meeting_dir).warnings)
            self.assertTrue(wav_path.exists())
            report = optimize_wav_files(meeting_dir)
            self.assertFalse(report.warnings)
            self.assertFalse(wav_path.exists())
            for name in documents:
                self.assertEqual((meeting_dir / name).read_text(encoding="utf-8"), "Original document")

    def test_missing_ffmpeg_preserves_all_wav_files(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir)
            wav_paths = (meeting_dir / "meeting_audio.wav", meeting_dir / "microphone_raw.wav")
            for wav_path in wav_paths:
                self._write_wav(wav_path)

            with mock.patch("core.audio_optimizer.shutil.which", return_value=None):
                report = optimize_wav_files(meeting_dir)

            self.assertEqual(report.converted, ())
            self.assertEqual(len(report.warnings), 1)
            self.assertTrue(all(wav_path.exists() for wav_path in wav_paths))

    def test_ffmpeg_failure_preserves_source_and_cleans_temporary_output(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir)
            wav_path = meeting_dir / "meeting_audio.wav"
            temporary_mp3 = meeting_dir / ".meeting_audio.converting.mp3"
            self._write_wav(wav_path)
            failure = subprocess.CompletedProcess(
                args=["ffmpeg"],
                returncode=1,
                stdout="",
                stderr="encoder failed",
            )

            with (
                mock.patch("core.audio_optimizer.shutil.which", return_value="ffmpeg.exe"),
                mock.patch("core.audio_optimizer.subprocess.run", return_value=failure),
            ):
                report = optimize_wav_files(meeting_dir)

            self.assertEqual(report.converted, ())
            self.assertIn("encoder failed", report.warnings[0])
            self.assertTrue(wav_path.exists())
            self.assertFalse(temporary_mp3.exists())

    def test_progress_callback_reports_ffmpeg_media_time_and_completion(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir)
            wav_path = meeting_dir / "meeting_audio.wav"
            self._write_wav(wav_path)
            progress: list[tuple[float, str]] = []

            def start_ffmpeg(command, **_kwargs):
                Path(command[-1]).write_bytes(b"valid mp3")
                return mock.Mock(
                    stdout=io.StringIO(
                        "out_time_us=500000\nprogress=continue\n"
                        "out_time_us=1000000\nprogress=end\n"
                    ),
                    wait=mock.Mock(return_value=0),
                    poll=mock.Mock(return_value=0),
                    kill=mock.Mock(),
                )

            with (
                mock.patch("core.audio_optimizer.shutil.which", return_value="ffmpeg"),
                mock.patch("core.audio_optimizer.subprocess.Popen", side_effect=start_ffmpeg),
                mock.patch("core.audio_optimizer._validate_mp3", return_value=1.0),
            ):
                report = optimize_wav_files(
                    meeting_dir,
                    on_progress=lambda percent, detail: progress.append((percent, detail)),
                )

        self.assertEqual(report.warnings, ())
        self.assertTrue(any(percent == 50.0 for percent, _detail in progress))
        self.assertEqual(progress[-1][0], 100.0)
        self.assertIn("meeting_audio.wav", progress[-1][1])

    def test_invalid_mp3_is_rejected_and_wav_is_retained(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir)
            wav_path = meeting_dir / "meeting_audio.wav"
            self._write_wav(wav_path)

            def write_invalid_mp3(command, **_kwargs):
                Path(command[-1]).write_bytes(b"not an mp3")
                return subprocess.CompletedProcess(
                    args=command,
                    returncode=0,
                    stdout="",
                    stderr="",
                )

            with (
                mock.patch("core.audio_optimizer.shutil.which", return_value="ffmpeg.exe"),
                mock.patch("core.audio_optimizer.subprocess.run", side_effect=write_invalid_mp3),
            ):
                report = optimize_wav_files(meeting_dir)

            self.assertEqual(report.converted, ())
            self.assertTrue(report.warnings)
            self.assertTrue(wav_path.exists())
            self.assertFalse((meeting_dir / "meeting_audio.mp3").exists())

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is not installed")
    def test_success_converts_and_removes_all_wav_files(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir)
            wav_paths = (meeting_dir / "meeting_audio.wav", meeting_dir / "microphone_raw.wav")
            for wav_path in wav_paths:
                self._write_wav(wav_path)

            progress: list[tuple[float, str]] = []
            report = optimize_wav_files(meeting_dir, on_progress=lambda percent, detail: progress.append((percent, detail)))

            self.assertEqual(report.warnings, ())
            self.assertEqual({path.name for path in report.converted}, {"meeting_audio.mp3", "microphone_raw.mp3"})
            self.assertTrue(all(not wav_path.exists() for wav_path in wav_paths))
            self.assertTrue(all(path.exists() for path in report.converted))
            self.assertAlmostEqual(read_mp3_duration(meeting_dir / "meeting_audio.mp3"), 1.0, delta=0.5)
            self.assertTrue(progress)
            self.assertEqual(progress[-1][0], 100.0)
            self.assertTrue(
                all(
                    previous <= current
                    for (previous, _), (current, _) in zip(progress, progress[1:], strict=False)
                )
            )

    @staticmethod
    def _write_wav(path: Path) -> None:
        sample_rate = 16_000
        with wave.open(str(path), "wb") as audio_file:
            audio_file.setparams((1, 2, sample_rate, sample_rate, "NONE", "not compressed"))
            audio_file.writeframes(
                b"".join(
                    struct.pack("<h", int(4000 * math.sin(2 * math.pi * 440 * index / sample_rate)))
                    for index in range(sample_rate)
                )
            )


if __name__ == "__main__":
    unittest.main()
