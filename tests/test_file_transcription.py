"""Single-file transcription: formats, writers and the guarantees around them."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.file_transcription import (
    AUDIO_FORMATS,
    OUTPUT_FORMATS,
    SUPPORTED_FORMATS,
    VIDEO_FORMATS,
    FileTranscriptionError,
    format_timestamp,
    is_supported,
    is_video,
    json_text,
    output_path_for,
    srt_text,
    transcribe_file,
    vtt_text,
)
from core.transcriber import TranscriptionResult

SEGMENTS = (
    {"start": 0.0, "end": 1.5, "text": "Primera frase."},
    {"start": 1.5, "end": 3.25, "text": "Segunda frase."},
)


class FakeTranscriber:
    """Stands in for the model; records what it was asked to transcribe."""

    def __init__(self, text: str = "Primera frase. Segunda frase.") -> None:
        self.text = text
        self.on_progress = None
        self.calls: list[Path] = []

    def transcribe(self, audio_path: Path, output_dir: Path) -> TranscriptionResult:
        self.calls.append(Path(audio_path))
        output_dir.mkdir(parents=True, exist_ok=True)
        if self.on_progress is not None:
            self.on_progress(3.25, 3.25)
        text_path = output_dir / "transcript_raw.txt"
        markdown_path = output_dir / "transcript_raw.md"
        segment_path = output_dir / "transcript_segments.md"
        for path in (text_path, markdown_path, segment_path):
            path.write_text(self.text, encoding="utf-8")
        return TranscriptionResult(
            text_path=text_path,
            markdown_path=markdown_path,
            segment_path=segment_path,
            text=self.text,
            segments=SEGMENTS,
        )


class FormatTests(unittest.TestCase):
    def test_the_format_sets_do_not_overlap_and_cover_the_legacy_cli(self):
        self.assertFalse(VIDEO_FORMATS & AUDIO_FORMATS)
        self.assertEqual(SUPPORTED_FORMATS, VIDEO_FORMATS | AUDIO_FORMATS)
        self.assertIn(".mp4", SUPPORTED_FORMATS)
        self.assertIn(".mp3", SUPPORTED_FORMATS)
        self.assertEqual(OUTPUT_FORMATS, ("txt", "srt", "vtt", "json"))

    def test_detection_ignores_the_case_of_the_extension(self):
        self.assertTrue(is_supported(Path("charla.MP4")))
        self.assertTrue(is_supported(Path("nota.Mp3")))
        self.assertFalse(is_supported(Path("notas.txt")))
        self.assertFalse(is_supported(Path("sin_extension")))
        self.assertTrue(is_video(Path("charla.MOV")))
        self.assertFalse(is_video(Path("charla.mp3")))


class TimestampTests(unittest.TestCase):
    def test_srt_style_timestamps_always_keep_the_hours(self):
        self.assertEqual(format_timestamp(0, always_include_hours=True, decimal_marker=","), "00:00:00,000")
        self.assertEqual(format_timestamp(65.5, always_include_hours=True, decimal_marker=","), "00:01:05,500")
        self.assertEqual(format_timestamp(3725.25, always_include_hours=True, decimal_marker=","), "01:02:05,250")

    def test_vtt_style_drops_the_hours_below_an_hour(self):
        self.assertEqual(format_timestamp(65.5), "01:05.500")
        self.assertEqual(format_timestamp(3725.25), "01:02:05.250")

    def test_rounds_the_milliseconds_without_producing_1000(self):
        # 0.9995 s: the fractional part truncates, never rolls into the next second.
        self.assertEqual(format_timestamp(0.9995, always_include_hours=True, decimal_marker=","), "00:00:00,999")


class WriterTests(unittest.TestCase):
    def test_srt_numbers_the_blocks_and_separates_them_with_a_blank_line(self):
        body = srt_text(SEGMENTS)
        self.assertEqual(
            body,
            "1\n00:00:00,000 --> 00:00:01,500\nPrimera frase.\n"
            "\n"
            "2\n00:00:01,500 --> 00:00:03,250\nSegunda frase.\n",
        )

    def test_vtt_starts_with_the_header_and_has_no_numbering(self):
        body = vtt_text(SEGMENTS)
        self.assertTrue(body.startswith("WEBVTT\n"))
        self.assertIn("00:00.000 --> 00:01.500\nPrimera frase.\n", body)
        self.assertNotIn("\n1\n", body)

    def test_json_carries_the_segments_and_the_language(self):
        payload = json.loads(json_text(Path("charla.mp3"), "es", "Primera frase. Segunda frase.", SEGMENTS))
        self.assertEqual(payload["source"], "charla.mp3")
        self.assertEqual(payload["language"], "es")
        self.assertEqual([segment["text"] for segment in payload["segments"]], ["Primera frase.", "Segunda frase."])
        self.assertEqual(payload["segments"][1]["end"], 3.25)

    def test_the_output_name_matches_the_legacy_cli(self):
        self.assertEqual(
            output_path_for(Path("charla con espacios.mp4"), Path("salida"), "srt"),
            Path("salida") / "charla con espacios_transcription.srt",
        )


class TranscribeFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        self.audio = self.root / "charla.mp3"
        self.audio.write_bytes(b"\x00" * 64)

    def tearDown(self) -> None:
        self._temporary.cleanup()

    def test_writes_one_file_in_the_requested_format_next_to_the_source(self):
        for output_format, expected in (
            ("txt", "Primera frase. Segunda frase.\n"),
            ("srt", "1\n"),
            ("vtt", "WEBVTT\n"),
            ("json", "{"),
        ):
            with self.subTest(output_format=output_format):
                destination = self.root / output_format
                result = transcribe_file(
                    self.audio,
                    output_dir=destination,
                    output_format=output_format,
                    transcriber=FakeTranscriber(),
                )
                self.assertEqual(result.output_format, output_format)
                self.assertEqual(result.output_path.name, f"charla_transcription.{output_format}")
                self.assertEqual(result.output_path.parent, destination)
                self.assertTrue(result.output_path.read_text(encoding="utf-8").startswith(expected))

    def test_defaults_to_the_source_folder(self):
        result = transcribe_file(self.audio, output_format="txt", transcriber=FakeTranscriber())

        self.assertEqual(result.output_path.parent, self.root)
        self.assertEqual(len(result.segments), 2)

    def test_reports_progress_while_the_model_runs(self):
        seen: list[tuple[float, float]] = []
        transcribe_file(
            self.audio,
            output_dir=self.root / "out",
            output_format="txt",
            on_progress=lambda processed, total: seen.append((processed, total)),
            transcriber=FakeTranscriber(),
        )

        self.assertEqual(seen, [(3.25, 3.25)])

    def test_leaves_no_intermediate_files_in_the_destination(self):
        destination = self.root / "limpio"
        transcribe_file(self.audio, output_dir=destination, output_format="srt", transcriber=FakeTranscriber())

        self.assertEqual([path.name for path in destination.iterdir()], ["charla_transcription.srt"])

    def test_refuses_a_missing_file_an_unsupported_one_and_a_bad_format(self):
        with self.assertRaises(FileTranscriptionError) as missing:
            transcribe_file(self.root / "no-existe.mp3", transcriber=FakeTranscriber())
        self.assertIn("No existe", str(missing.exception))

        notes = self.root / "notas.txt"
        notes.write_text("hola", encoding="utf-8")
        with self.assertRaises(FileTranscriptionError) as unsupported:
            transcribe_file(notes, transcriber=FakeTranscriber())
        self.assertIn("Formato no compatible", str(unsupported.exception))

        with self.assertRaises(FileTranscriptionError) as bad_format:
            transcribe_file(self.audio, output_format="docx", transcriber=FakeTranscriber())
        self.assertIn("Formato de salida desconocido", str(bad_format.exception))

    def test_a_video_without_ffmpeg_fails_with_a_clear_message(self):
        video = self.root / "charla.mp4"
        video.write_bytes(b"\x00" * 64)

        from unittest import mock

        with mock.patch("core.file_transcription._ffmpeg_executable", return_value=None):
            with self.assertRaises(FileTranscriptionError) as error:
                transcribe_file(video, output_dir=self.root / "out", transcriber=FakeTranscriber())

        self.assertIn("FFmpeg", str(error.exception))
        self.assertFalse((self.root / "out" / "charla_transcription.txt").exists())


if __name__ == "__main__":
    unittest.main()
