from __future__ import annotations

import queue
import tempfile
import unittest
import wave
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest import mock

import soundfile as sf

from core.config import AppConfig
from core.transcriber import TranscriptionResult
from meeting_gui import (
    MeetingControlApp,
    MeetingEntry,
    OperationFailed,
    TranscriptionComplete,
    list_meetings,
    saved_meeting_audio,
)


def write_wav(path: Path, seconds: int = 1) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\x00\x00" * 16000 * seconds)


class ManualTranscriptionTests(unittest.TestCase):
    def app(self, output_dir: Path) -> MeetingControlApp:
        app = MeetingControlApp.__new__(MeetingControlApp)
        app.root = mock.Mock()
        app.config = AppConfig(output_root=output_dir)
        app._state = "ready"
        app._messages = queue.Queue()
        app._loopback_devices = {}
        app._microphone_devices = {}
        app._recorder = None
        app._meeting_entries = {
            "0": MeetingEntry("Grabación", datetime(2026, 1, 1), None, output_dir / "transcript_raw.md", None)
        }
        for widget in (
            "meetings_table", "transcribe_audio_button", "optimize_audio_button", "optimization_label",
            "message_label", "start_button", "stop_button", "open_folder_button", "open_transcript_button",
            "open_summary_button", "copy_transcript_button", "rename_meeting_button", "preview_title_label",
            "meetings_count_label", "improved_toggle_button",
        ):
            setattr(app, widget, mock.Mock())
        app.meetings_table.selection.return_value = ("0",)
        app.meetings_table.get_children.return_value = ()
        app._set_transcript_preview = mock.Mock()
        app._set_status = mock.Mock()
        return app

    def test_raw_only_meeting_is_listed_with_longest_track_duration_and_manual_title(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "20261023_084024"
            output.mkdir()
            write_wav(output / "microphone_raw.wav", 3)
            write_wav(output / "system_loopback_raw.wav", 1)
            (output / "meeting_title.txt").write_text("Proyecto", encoding="utf-8")
            entries = list_meetings(Path(directory))
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0].duration_seconds, 3)
            self.assertEqual(entries[0].title, "Proyecto")
            self.assertFalse(entries[0].transcript_path.exists())

    def test_empty_and_unrelated_folders_are_not_listed(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "20261023_084024"
            output.mkdir()
            (output / "unrelated.wav").touch()
            self.assertEqual(list_meetings(Path(directory)), [])

    def test_pending_wav_with_unfinalized_riff_size_has_readable_duration(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "20261023_084024"
            output.mkdir()
            path = output / "microphone_raw.wav"
            write_wav(path, 2)
            with path.open("r+b") as audio:
                audio.seek(4)
                audio.write(b"\x00\x00\x00\x00")
            self.assertEqual(sf.info(path).duration, 2)
            entry = list_meetings(Path(directory))[0]
            self.assertEqual(entry.duration_seconds, 2)
            with path.open("rb") as audio:
                audio.seek(4)
                self.assertEqual(audio.read(4), b"\x00\x00\x00\x00")

    def test_saved_sources_prefer_original_tracks_and_do_not_duplicate_system_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            for name in (
                "microphone_raw.wav", "microphone_raw.mp3", "system_loopback_raw.mp3",
                "system_loopback.wav", "system_raw.wav", "meeting_audio.mp3",
            ):
                (output / name).touch()
            tracks, mixed = saved_meeting_audio(output)
            self.assertEqual(tracks, [
                ("Yo", output / "microphone_raw.wav"),
                ("Participantes", output / "system_loopback_raw.mp3"),
            ])
            self.assertEqual(mixed, output / "meeting_audio.mp3")

    def test_pending_selection_disables_copy_open_and_enables_transcription(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            write_wav(output / "microphone_raw.wav")
            app = self.app(output)
            app._on_meeting_selected(mock.Mock())
            self.assertEqual(app._selected_transcript_text, "")
            app.open_transcript_button.configure.assert_called_with(state="disabled")
            app.copy_transcript_button.configure.assert_called_with(state="disabled")
            app.transcribe_audio_button.configure.assert_called_with(state="normal")
            self.assertIn("pendiente", app._set_transcript_preview.call_args.args[0])

    def test_button_requires_idle_state_selection_audio_and_missing_transcript(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            app = self.app(output)
            app._update_transcribe_button()
            app.transcribe_audio_button.configure.assert_called_with(state="disabled")
            write_wav(output / "system_raw.wav")
            app._update_transcribe_button()
            app.transcribe_audio_button.configure.assert_called_with(state="normal")
            for state in ("starting", "recording", "stopping", "transcribing", "summarizing", "optimizing"):
                app._state = state
                app._update_transcribe_button()
                app.transcribe_audio_button.configure.assert_called_with(state="disabled")
            app._state = "ready"
            (output / "transcript_raw.md").write_text("Existing", encoding="utf-8")
            app._update_transcribe_button()
            app.transcribe_audio_button.configure.assert_called_with(state="disabled")
            app.meetings_table.selection.return_value = ()
            app._update_transcribe_button()
            app.transcribe_audio_button.configure.assert_called_with(state="disabled")

    def test_confirmation_launches_background_worker_without_recording(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            write_wav(output / "system_raw.wav")
            app = self.app(output)
            with (
                mock.patch("meeting_gui.messagebox.askyesno", return_value=True) as confirm,
                mock.patch("meeting_gui.threading.Thread") as thread,
                mock.patch("meeting_gui.MeetingAudioRecorder") as recorder,
            ):
                app._transcribe_selected_audio()
            self.assertIn("system_raw.wav", confirm.call_args.args[1])
            thread.assert_called_once_with(
                target=app._transcribe_selected_audio_worker, args=(output,), daemon=True
            )
            thread.return_value.start.assert_called_once()
            app.start_button.configure.assert_called_with(state="disabled")
            self.assertEqual(app._set_status.call_args.args[2], "transcribing")
            recorder.assert_not_called()

    def test_confirmation_cancellation_does_not_start_processing(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            write_wav(output / "system_raw.wav")
            app = self.app(output)
            with (
                mock.patch("meeting_gui.messagebox.askyesno", return_value=False),
                mock.patch("meeting_gui.threading.Thread") as thread,
            ):
                app._transcribe_selected_audio()
            thread.assert_not_called()
            app._set_status.assert_not_called()

    def test_action_is_blocked_during_other_operations(self):
        app = self.app(Path("unused"))
        for state in ("starting", "recording", "stopping", "transcribing", "summarizing", "optimizing"):
            with self.subTest(state=state):
                app._state = state
                with (
                    mock.patch("meeting_gui.messagebox.showwarning") as warning,
                    mock.patch("meeting_gui.threading.Thread") as thread,
                ):
                    app._transcribe_selected_audio()
                warning.assert_called_once()
                thread.assert_not_called()

    def test_missing_audio_and_existing_transcript_are_reported_before_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            app = self.app(output)
            with (
                mock.patch("meeting_gui.messagebox.showerror") as error,
                mock.patch("meeting_gui.messagebox.showinfo") as info,
                mock.patch("meeting_gui.threading.Thread") as thread,
            ):
                app._transcribe_selected_audio()
                error.assert_called_once()
                (output / "transcript_raw.md").write_text("Existing", encoding="utf-8")
                app._transcribe_selected_audio()
                info.assert_called_once()
                thread.assert_not_called()

    def test_worker_handles_wav_mp3_mixed_and_single_source_without_deleting_audio(self):
        for names in (
            ("microphone_raw.wav", "system_loopback_raw.wav"),
            ("microphone_raw.mp3", "system_raw.mp3"),
            ("meeting_audio.wav",),
            ("meeting_audio.mp3",),
            ("microphone_raw.wav",),
            ("system_loopback_raw.wav",),
        ):
            with self.subTest(names=names), tempfile.TemporaryDirectory() as directory:
                output = Path(directory)
                for name in names:
                    (output / name).write_bytes(b"synthetic audio" * 10)
                app = self.app(output)

                def transcribe(tracks, output_dir, fallback_audio=None):
                    for name in ("transcript_raw.txt", "transcript_raw.md", "transcript_segments.md"):
                        (output_dir / name).write_text("Synthetic transcript", encoding="utf-8")
                    return TranscriptionResult(
                        output / "transcript_raw.txt", output / "transcript_raw.md",
                        output / "transcript_segments.md", "Synthetic transcript",
                    )

                with (
                    mock.patch("meeting_gui.FasterWhisperTranscriber") as transcriber,
                    mock.patch("meeting_gui.MeetingSummarizer") as summarizer,
                    mock.patch("meeting_gui.optimize_wav_files") as optimize,
                ):
                    transcriber.return_value.transcribe_tracks.side_effect = transcribe
                    app._transcribe_selected_audio_worker(output)
                tracks, mixed = saved_meeting_audio(output)
                transcriber.return_value.transcribe_tracks.assert_called_once_with(
                    tracks, output, fallback_audio=mixed
                )
                config = transcriber.call_args.args[0]
                self.assertEqual(config.diarize, names != ("microphone_raw.wav",))
                self.assertEqual(config.use_whisperx, config.diarize)
                self.assertEqual(config.model_size, app.config.whisper_model)
                self.assertEqual(config.language, app.config.language)
                self.assertEqual(config.device, app.config.whisper_device)
                self.assertEqual(config.initial_prompt, app.config.initial_prompt)
                self.assertEqual(config.allow_cpu_fallback, app.config.allow_cpu_fallback)
                self.assertEqual(app._messages.get_nowait(), TranscriptionComplete(output, output / "transcript_raw.md"))
                summarizer.assert_not_called()
                optimize.assert_not_called()
                for name in names:
                    self.assertEqual((output / name).read_bytes(), b"synthetic audio" * 10)
                app.root.assert_not_called()
                app.message_label.configure.assert_not_called()

    def test_worker_does_not_overwrite_existing_transcript(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            transcript = output / "transcript_raw.md"
            transcript.write_text("Existing", encoding="utf-8")
            app = self.app(output)
            with mock.patch("meeting_gui.FasterWhisperTranscriber") as transcriber, self.assertLogs("meeting_gui"):
                app._transcribe_selected_audio_worker(output)
            transcriber.assert_not_called()
            self.assertIsInstance(app._messages.get_nowait(), OperationFailed)
            self.assertEqual(transcript.read_text(encoding="utf-8"), "Existing")

    def test_worker_failure_keeps_audio_and_allows_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            audio = output / "system_raw.wav"
            write_wav(audio)
            app = self.app(output)
            with (
                mock.patch("meeting_gui.FasterWhisperTranscriber") as transcriber,
                self.assertLogs("meeting_gui", level="ERROR"),
            ):
                transcriber.return_value.transcribe_tracks.side_effect = RuntimeError("GPU failed")
                app._transcribe_selected_audio_worker(output)
            failure = app._messages.get_nowait()
            self.assertIsInstance(failure, OperationFailed)
            self.assertIn("GPU failed", failure.message)
            self.assertTrue(audio.is_file())
            self.assertFalse((output / "transcript_raw.md").exists())
            app._messages.put(failure)
            app._refresh_meetings = mock.Mock()
            with mock.patch("meeting_gui.messagebox.showerror") as error:
                app._poll_messages()
            error.assert_called_once()
            self.assertEqual(app._set_status.call_args.args[2], "error")
            app._state = "error"
            app._update_transcribe_button()
            app.transcribe_audio_button.configure.assert_called_with(state="normal")

    def test_worker_reports_missing_audio_without_loading_model(self):
        with tempfile.TemporaryDirectory() as directory:
            app = self.app(Path(directory))
            with mock.patch("meeting_gui.FasterWhisperTranscriber") as transcriber, self.assertLogs("meeting_gui"):
                app._transcribe_selected_audio_worker(Path(directory))
            transcriber.assert_not_called()
            self.assertIsInstance(app._messages.get_nowait(), OperationFailed)

    def test_completion_refreshes_library_selects_meeting_and_restores_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "20261023_084024"
            output.mkdir()
            (output / "transcript_raw.md").write_text("Recovered", encoding="utf-8")
            app = self.app(output)
            app.config = replace(app.config, output_root=Path(directory))
            app._messages.put(TranscriptionComplete(output, output / "transcript_raw.md"))
            app._poll_messages()
            self.assertEqual(app._set_status.call_args.args[2], "complete")
            app.meetings_table.selection_set.assert_called_with("0")
            app.start_button.configure.assert_called_with(state="disabled")
            app.open_transcript_button.configure.assert_called_with(state="normal")
            app.transcribe_audio_button.configure.assert_called_with(state="disabled")
            app.open_folder_button.configure.assert_called_with(state="normal")
            self.assertEqual(app._selected_transcript_text, "Recovered")

    def test_refresh_shows_pending_status_in_table(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "20261023_084024"
            output.mkdir()
            write_wav(output / "microphone_raw.wav")
            app = self.app(output)
            app.config = replace(app.config, output_root=Path(directory))
            app._refresh_meetings()
            self.assertEqual(app.meetings_table.insert.call_args.kwargs["values"][3], "Pendiente")

    def test_pending_transcript_cell_does_not_attempt_to_open_missing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            app = self.app(Path(directory))
            app.meetings_table.identify_row.return_value = "0"
            app.meetings_table.identify_column.return_value = "#4"
            with mock.patch.object(app, "_open_selected_transcript") as open_transcript:
                app._on_meeting_table_click(mock.Mock())
            open_transcript.assert_not_called()
