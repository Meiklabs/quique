from __future__ import annotations

import os
import queue
import tempfile
import unittest
import wave
from datetime import datetime
from pathlib import Path
from unittest import mock

import main
import meeting_gui
from core.capture_quality import capture_warnings
from core.audio_optimizer import AudioOptimizationReport
from core.config import AppConfig, GlossaryEntry
from meeting_gui import (
    AudioOptimizationComplete,
    MeetingControlApp,
    MeetingEntry,
    OperationFailed,
    derive_meeting_title,
    format_elapsed,
    format_meeting_duration,
    list_meetings,
)
from core.meeting_meta import set_meeting_tags
from core.meetings import write_suggested_title


class MeetingGuiTests(unittest.TestCase):
    def test_start_passes_selected_loopback_name_and_index_after_refresh(self):
        from core.wasapi_loopback import LoopbackDevice

        app = MeetingControlApp.__new__(MeetingControlApp)
        app.root = mock.Mock()
        app._state = "ready"
        app.config = mock.Mock(output_root=Path("unused"), sample_rate=16000, channels=1)
        app.message_label = mock.Mock()
        app.timer_label = mock.Mock()
        app.start_button = mock.Mock()
        app.stop_button = mock.Mock()
        app.system_combo = mock.Mock()
        app.microphone_combo = mock.Mock()
        app._set_status = mock.Mock()
        app._reset_meters = mock.Mock()
        selected = LoopbackDevice(14, "AirPods [Loopback]", 2, 48000, True)
        with (
            mock.patch("core.wasapi_loopback.list_loopback_devices", return_value=[selected]),
            mock.patch("meeting_gui.sd.query_devices", return_value=[
                {"name": "Microphone", "max_input_channels": 1}
            ]),
            mock.patch("meeting_gui.MeetingAudioRecorder") as recorder,
            mock.patch("meeting_gui.threading.Thread"),
        ):
            recorder.default_wasapi_input.return_value = 0
            app._refresh_devices()
            app.system_combo.get.return_value = app.system_combo.set.call_args.args[0]
            app.microphone_combo.get.return_value = app.microphone_combo.set.call_args.args[0]
            app._start()

        self.assertEqual(recorder.call_args.kwargs["loopback_device_name"], "AirPods")
        self.assertEqual(recorder.call_args.kwargs["loopback_device_index"], 14)

    def test_audio_optimization_runs_after_transcription_and_optional_reports(self):
        for summary_enabled, fail_summary in ((False, False), (True, False), (True, True)):
            with (
                self.subTest(summary=summary_enabled, failure=fail_summary),
                tempfile.TemporaryDirectory() as temporary_dir,
            ):
                output_dir = Path(temporary_dir)
                app = MeetingControlApp.__new__(MeetingControlApp)
                app.config = mock.Mock(loopback_stall_seconds=15.0)
                app._output_dir = output_dir
                app._session_summary_enabled = summary_enabled
                app._session_cleanup_enabled = False
                app._messages = queue.Queue()
                app._recorder = mock.Mock()
                app._recorder.session_peaks.return_value = {"system": 0.1, "microphone": 0.1}
                app._recorder.stop.return_value.duration_seconds = 600.0
                app._recorder.stop.return_value.system_stalled_seconds = 0.0
                app._recorder.stop.return_value.system_reconnects = 0
                app._recorder.stop.return_value.dropped_blocks = 0
                app._recorder.stop.return_value.input_overflows = 0
                transcript = mock.Mock(text="Synthetic meeting", markdown_path=output_dir / "transcript_raw.md")
                order = []
                transcriber = mock.Mock()
                transcriber.transcribe_tracks.side_effect = lambda *args, **kwargs: (
                    order.append("transcribe") or transcript
                )
                summarizer = mock.Mock()
                summarizer.cleanup_transcript.return_value = "Synthetic meeting"

                def summarize(*args):
                    order.append("summary")
                    if fail_summary:
                        raise RuntimeError("summary failed")
                    return output_dir / "meeting_report.md"

                summarizer.summarize_to_file.side_effect = summarize
                summarizer.build_meeting_analysis.side_effect = lambda text: order.append("analysis") or "# Analysis"
                report = AudioOptimizationReport(converted=(), warnings=())
                with (
                    mock.patch("meeting_gui.TranscriptionConfig"),
                    mock.patch("meeting_gui.SummaryConfig"),
                    mock.patch("meeting_gui.FasterWhisperTranscriber", return_value=transcriber),
                    mock.patch("meeting_gui.MeetingSummarizer", return_value=summarizer),
                    mock.patch.object(
                        app, "_optimize_audio_after_processing",
                        side_effect=lambda directory: order.append("optimize") or report,
                    ),
                    mock.patch("meeting_gui.logger.exception"),
                ):
                    app._process_recording_worker()
                expected = ["transcribe"]
                if summary_enabled:
                    expected.append("summary")
                    if not fail_summary:
                        expected.append("analysis")
                self.assertEqual(order, [*expected, "optimize"])
                messages = list(app._messages.queue)
                self.assertIsInstance(messages[-1], OperationFailed if fail_summary else meeting_gui.MeetingComplete)

    def test_improved_transcript_is_saved_between_raw_transcript_and_report(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            output_dir = Path(temporary_dir)
            app = MeetingControlApp.__new__(MeetingControlApp)
            app.config = mock.Mock(loopback_stall_seconds=15.0, summary_provider="openrouter")
            app._output_dir = output_dir
            app._session_summary_enabled = True
            app._session_cleanup_enabled = True
            app._messages = queue.Queue()
            app._recorder = mock.Mock()
            app._recorder.session_peaks.return_value = {"system": 0.1, "microphone": 0.1}
            app._recorder.stop.return_value.duration_seconds = 60.0
            app._recorder.stop.return_value.system_stalled_seconds = 0.0
            app._recorder.stop.return_value.system_reconnects = 0
            app._recorder.stop.return_value.dropped_blocks = 0
            app._recorder.stop.return_value.input_overflows = 0
            transcript = mock.Mock(text="Crudo con ANDESUL", markdown_path=output_dir / "transcript_raw.md")
            transcriber = mock.Mock()
            transcriber.transcribe_tracks.return_value = transcript
            summary_config = mock.Mock()

            def save_cleaned(text, directory):
                path = directory / "transcript_cleaned.md"
                path.write_text("Mejorado con Andesur\n", encoding="utf-8-sig")
                return path

            summarizer = mock.Mock()
            summarizer.save_cleaned_transcript.side_effect = save_cleaned
            summarizer.summarize_to_file.return_value = output_dir / "meeting_report.md"
            summarizer.build_meeting_analysis.return_value = "# Analysis"

            with (
                mock.patch("meeting_gui.FasterWhisperTranscriber", return_value=transcriber),
                mock.patch("meeting_gui.MeetingSummarizer", return_value=summarizer),
                mock.patch("meeting_gui.SummaryConfig", return_value=summary_config) as config_factory,
                mock.patch.object(
                    app, "_optimize_audio_after_processing",
                    return_value=AudioOptimizationReport(converted=(), warnings=()),
                ),
            ):
                app._process_recording_worker()

            self.assertTrue(config_factory.call_args.kwargs["cleanup_pass"])
            self.assertEqual(
                (output_dir / "transcript_cleaned.md").read_text(encoding="utf-8-sig"),
                "Mejorado con Andesur\n",
            )
            summarizer.save_cleaned_transcript.assert_called_once_with("Crudo con ANDESUL", output_dir)
            summarizer.summarize_to_file.assert_called_once_with("Mejorado con Andesur", output_dir)
            summarizer.build_meeting_analysis.assert_called_once_with("Mejorado con Andesur")
            self.assertIsInstance(list(app._messages.queue)[-1], meeting_gui.MeetingComplete)

    def test_failed_improvement_keeps_the_report_from_the_raw_transcript(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            output_dir = Path(temporary_dir)
            app = MeetingControlApp.__new__(MeetingControlApp)
            app.config = mock.Mock(loopback_stall_seconds=15.0, summary_provider="openrouter")
            app._output_dir = output_dir
            app._session_summary_enabled = True
            app._session_cleanup_enabled = True
            app._messages = queue.Queue()
            app._recorder = mock.Mock()
            app._recorder.session_peaks.return_value = {"system": 0.1, "microphone": 0.1}
            app._recorder.stop.return_value.duration_seconds = 60.0
            app._recorder.stop.return_value.system_stalled_seconds = 0.0
            app._recorder.stop.return_value.system_reconnects = 0
            app._recorder.stop.return_value.dropped_blocks = 0
            app._recorder.stop.return_value.input_overflows = 0
            transcript = mock.Mock(text="Crudo con ANDESUL", markdown_path=output_dir / "transcript_raw.md")
            transcriber = mock.Mock()
            transcriber.transcribe_tracks.return_value = transcript
            summarizer = mock.Mock()
            summarizer.save_cleaned_transcript.side_effect = RuntimeError("OpenRouter request failed: 500")
            summarizer.summarize_to_file.return_value = output_dir / "meeting_report.md"
            summarizer.build_meeting_analysis.return_value = "# Analysis"

            with (
                mock.patch("meeting_gui.FasterWhisperTranscriber", return_value=transcriber),
                mock.patch("meeting_gui.MeetingSummarizer", return_value=summarizer),
                mock.patch("meeting_gui.SummaryConfig"),
                mock.patch("meeting_gui.logger.exception"),
                mock.patch.object(
                    app, "_optimize_audio_after_processing",
                    return_value=AudioOptimizationReport(converted=(), warnings=()),
                ),
            ):
                app._process_recording_worker()

            summarizer.summarize_to_file.assert_called_once_with("Crudo con ANDESUL", output_dir)
            self.assertIsInstance(list(app._messages.queue)[-1], meeting_gui.MeetingComplete)

    def _optimization_app(self, meeting_dir: Path) -> MeetingControlApp:
        app = MeetingControlApp.__new__(MeetingControlApp)
        app.root = mock.Mock()
        app._state = "ready"
        app._messages = queue.Queue()
        app._loopback_devices = {"system": 1}
        app._microphone_devices = {"mic": 2}
        app.meetings_table = mock.Mock()
        app.meetings_table.selection.return_value = ("0",)
        app._meeting_entries = {
            "0": MeetingEntry("Reunión", datetime(2026, 1, 1), 1, meeting_dir / "transcript_raw.md", None)
        }
        app.optimize_audio_button = mock.Mock()
        app.optimization_label = mock.Mock()
        app.start_button = mock.Mock()
        app._set_status = mock.Mock()
        return app

    def test_manual_optimization_starts_a_worker_only_after_confirmation(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir)
            self._write_wav(meeting_dir / "meeting_audio.wav", 1)
            app = self._optimization_app(meeting_dir)
            with (
                mock.patch("meeting_gui.messagebox.askyesno", return_value=True),
                mock.patch("meeting_gui.threading.Thread") as thread,
            ):
                app._optimize_selected_audio()
            thread.assert_called_once_with(
                target=app._optimize_selected_audio_worker, args=(meeting_dir,), daemon=True
            )
            thread.return_value.start.assert_called_once()
            app.start_button.configure.assert_called_once_with(state="disabled")

    def test_manual_optimization_cancellation_does_not_start_worker(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir)
            self._write_wav(meeting_dir / "meeting_audio.wav", 1)
            app = self._optimization_app(meeting_dir)
            with (
                mock.patch("meeting_gui.messagebox.askyesno", return_value=False),
                mock.patch("meeting_gui.threading.Thread") as thread,
            ):
                app._optimize_selected_audio()
            thread.assert_not_called()
            app.start_button.configure.assert_not_called()

    def test_manual_optimization_is_blocked_during_capture_and_processing(self):
        for state in ("starting", "recording", "stopping", "transcribing", "summarizing", "optimizing"):
            with self.subTest(state=state):
                app = self._optimization_app(Path("unused"))
                app._state = state
                with (
                    mock.patch("meeting_gui.messagebox.showwarning") as warning,
                    mock.patch("meeting_gui.threading.Thread") as thread,
                ):
                    app._optimize_selected_audio()
                    app._start()
                    app._refresh_devices()
                self.assertEqual(warning.call_count, 2)
                thread.assert_not_called()

    def test_optimize_button_requires_selection_wav_and_idle_state(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir)
            app = self._optimization_app(meeting_dir)
            app._update_optimize_button()
            app.optimize_audio_button.configure.assert_called_with(state="disabled")
            self._write_wav(meeting_dir / "meeting_audio.wav", 1)
            app._update_optimize_button()
            app.optimize_audio_button.configure.assert_called_with(state="normal")
            app._state = "recording"
            app._update_optimize_button()
            app.optimize_audio_button.configure.assert_called_with(state="disabled")
            app._state = "ready"
            app.meetings_table.selection.return_value = ()
            app._update_optimize_button()
            app.optimize_audio_button.configure.assert_called_with(state="disabled")

    def test_manual_worker_only_optimizes_audio_and_posts_result(self):
        app = self._optimization_app(Path("unused"))
        report = AudioOptimizationReport(converted=(), warnings=("FFmpeg no disponible",))
        with mock.patch("meeting_gui.optimize_wav_files", return_value=report) as optimize:
            app._optimize_selected_audio_worker(Path("unused"))
        optimize.assert_called_once_with(Path("unused"))
        self.assertEqual(app._messages.get_nowait(), AudioOptimizationComplete(Path("unused"), report))
        app.root.assert_not_called()
        app.optimization_label.configure.assert_not_called()

    def test_manual_worker_exception_is_reported_instead_of_staying_busy(self):
        app = self._optimization_app(Path("unused"))
        with (
            mock.patch("meeting_gui.optimize_wav_files", side_effect=OSError("access denied")),
            self.assertLogs("meeting_gui", level="ERROR"),
        ):
            app._optimize_selected_audio_worker(Path("unused"))
        result = app._messages.get_nowait()
        self.assertIsInstance(result, AudioOptimizationComplete)
        self.assertIn("access denied", result.report.warnings[0])

    def test_manual_optimization_completion_restores_controls_and_reports_warnings(self):
        for warnings in ((), ("Se conserva el WAV",)):
            with self.subTest(warnings=warnings):
                app = self._optimization_app(Path("unused"))
                app._messages.put(AudioOptimizationComplete(
                    Path("unused"), AudioOptimizationReport(converted=(), warnings=warnings)
                ))
                app._refresh_meetings = mock.Mock()
                with mock.patch("meeting_gui.messagebox.showwarning") as warning:
                    app._poll_messages()
                app._refresh_meetings.assert_called_once()
                app.start_button.configure.assert_called_once_with(state="normal")
                self.assertEqual(warning.call_count, bool(warnings))
                self.assertEqual(app._set_status.call_args.args[2], "error" if warnings else "complete")

    def test_windows_identity_is_set_before_creating_tk(self):
        calls = mock.Mock()
        config = mock.Mock()
        with (
            mock.patch("meeting_gui._configure_windows_app_identity", calls.identity),
            mock.patch("meeting_gui.tk.Tk", calls.create_root),
            mock.patch("meeting_gui.MeetingControlApp", calls.create_app),
        ):
            self.assertEqual(meeting_gui.run_gui(config), 0)

        self.assertEqual(calls.mock_calls, [
            mock.call.identity(),
            mock.call.create_root(),
            mock.call.create_app(calls.create_root.return_value, config),
            mock.call.create_root().mainloop(),
        ])

    def test_windows_identity_uses_explicit_app_id(self):
        with (
            mock.patch("meeting_gui.os.name", "nt"),
            mock.patch("meeting_gui.ctypes.WinDLL", create=True) as load_library,
        ):
            set_app_id = load_library.return_value.SetCurrentProcessExplicitAppUserModelID
            set_app_id.return_value = 0
            meeting_gui._configure_windows_app_identity()

        load_library.assert_called_once_with("shell32")
        set_app_id.assert_called_once_with("MeikLabs.Transcriptor")

    def test_windows_identity_failure_is_explicit(self):
        with (
            mock.patch("meeting_gui.os.name", "nt"),
            mock.patch("meeting_gui.ctypes.WinDLL", create=True) as load_library,
        ):
            load_library.return_value.SetCurrentProcessExplicitAppUserModelID.return_value = -1
            with self.assertRaisesRegex(OSError, "Windows application identity"):
                meeting_gui._configure_windows_app_identity()

    def test_non_windows_startup_skips_windows_identity(self):
        with (
            mock.patch("meeting_gui.os.name", "posix"),
            mock.patch("meeting_gui.ctypes.WinDLL", create=True) as load_library,
        ):
            meeting_gui._configure_windows_app_identity()

        load_library.assert_not_called()

    def test_formats_elapsed_time_with_hours(self):
        self.assertEqual(format_elapsed(0), "00:00:00")
        self.assertEqual(format_elapsed(65), "00:01:05")
        self.assertEqual(format_elapsed(3661), "01:01:01")

    def test_gui_flag_is_available_without_changing_cli_default(self):
        with mock.patch("sys.argv", ["main.py"]):
            self.assertFalse(main.parse_args().gui)
        with mock.patch("sys.argv", ["main.py", "--gui"]):
            self.assertTrue(main.parse_args().gui)

    def test_gui_styles_use_a_light_palette_and_segoe_ui(self):
        app = MeetingControlApp.__new__(MeetingControlApp)
        app.root = mock.Mock()
        style = mock.Mock()

        with mock.patch("meeting_gui.ttk.Style", return_value=style):
            app._configure_styles()

        style.theme_use.assert_called_once_with("clam")
        style.configure.assert_any_call("App.TFrame", background="#f4f6f8")
        style.configure.assert_any_call("Card.TFrame", background="#ffffff")
        style.configure.assert_any_call(
            "Treeview",
            background="#ffffff",
            fieldbackground="#ffffff",
            foreground="#344054",
            rowheight=28,
            borderwidth=0,
            font=("Segoe UI", 10),
        )
        style.configure.assert_any_call(
            "TNotebook.Tab",
            background="#e4e7ec",
            foreground="#344054",
            padding=(14, 8),
            font=("Segoe UI", 10, "bold"),
        )

    def test_processing_error_is_shown_in_a_dialog(self):
        app = MeetingControlApp.__new__(MeetingControlApp)
        app.root = mock.Mock()
        app._messages = queue.Queue()
        app._messages.put(OperationFailed("OpenRouter request failed: 401 - Unauthorized"))
        app.message_label = mock.Mock()
        app.start_button = mock.Mock()
        app.stop_button = mock.Mock()
        app._loopback_devices = {}
        app._microphone_devices = {}
        app._set_status = mock.Mock()
        app._recorder = mock.Mock()
        app._refresh_meetings = mock.Mock()
        app.optimization_label = mock.Mock()

        with mock.patch("meeting_gui.messagebox.showerror") as show_error:
            app._poll_messages()

        show_error.assert_called_once_with(
            "Error de procesamiento",
            "Error: OpenRouter request failed: 401 - Unauthorized",
            parent=app.root,
        )
        app.message_label.configure.assert_called_once_with(
            text="Error: OpenRouter request failed: 401 - Unauthorized"
        )
        self.assertIsNone(app._recorder)

    def test_recording_popup_is_shown_only_while_recording_and_minimized(self):
        app = MeetingControlApp.__new__(MeetingControlApp)
        app.root = mock.Mock()
        app.root.state.return_value = "iconic"
        app._state = "recording"
        app._recording_popup = None

        with (
            mock.patch.object(app, "_show_recording_popup") as show_popup,
            mock.patch.object(app, "_close_recording_popup") as close_popup,
        ):
            app._sync_recording_popup()

        show_popup.assert_called_once_with()
        close_popup.assert_not_called()

    def test_recording_popup_is_closed_after_recording_or_restore(self):
        app = MeetingControlApp.__new__(MeetingControlApp)
        app.root = mock.Mock()
        app.root.state.return_value = "iconic"
        app._state = "transcribing"
        app._recording_popup = None

        with mock.patch.object(app, "_close_recording_popup") as close_popup:
            app._sync_recording_popup()

        close_popup.assert_called_once_with()

        app._close_recording_popup = mock.Mock()
        app._restore_main_window()
        app._close_recording_popup.assert_called_once_with()
        app.root.deiconify.assert_called_once_with()
        app.root.lift.assert_called_once_with()
        app.root.focus_force.assert_called_once_with()

    def test_root_minimize_event_schedules_popup_sync(self):
        app = MeetingControlApp.__new__(MeetingControlApp)
        app.root = mock.Mock()
        event = mock.Mock()
        event.widget = app.root

        app._on_root_unmapped(event)

        app.root.after_idle.assert_called_once_with(app._sync_recording_popup)

    def test_lists_completed_meetings_by_date_with_wav_duration(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            output_root = Path(temporary_dir)
            old_meeting = output_root / "20260101_120000"
            new_meeting = output_root / "20260203_140000"
            incomplete_meeting = output_root / "20260304_150000"
            for meeting_dir in (old_meeting, new_meeting, incomplete_meeting):
                meeting_dir.mkdir()
                (meeting_dir / "transcript_raw.md").write_text("Transcripción", encoding="utf-8")

            self._write_wav(old_meeting / "meeting_audio.wav", seconds=65)
            self._write_wav(new_meeting / "meeting_audio.wav", seconds=3661)

            meetings = list_meetings(output_root)

        self.assertEqual([entry.meeting_date.strftime("%Y%m%d") for entry in meetings], [
            "20260304",
            "20260203",
            "20260101",
        ])
        self.assertEqual([format_meeting_duration(entry.duration_seconds) for entry in meetings], [
            "—",
            "01:01:01",
            "00:01:05",
        ])
        self.assertEqual(meetings[1].transcript_path.name, "transcript_raw.md")

    def test_lists_saved_recordings_without_a_transcript(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir) / "20260101_120000"
            meeting_dir.mkdir()
            self._write_wav(meeting_dir / "meeting_audio.wav", 2)

            meetings = list_meetings(Path(temporary_dir))
            self.assertEqual(len(meetings), 1)
            self.assertEqual(meetings[0].title, "20260101_120000")
            self.assertEqual(meetings[0].duration_seconds, 2)
            self.assertFalse(meetings[0].transcript_path.exists())

    def test_reads_duration_from_mp3_when_wav_is_not_present(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir) / "20260101_120000"
            meeting_dir.mkdir()
            (meeting_dir / "transcript_raw.md").write_text(
                "# Raw Meeting Transcript\n\n---\n\nSe revisaron las ventas del trimestre.",
                encoding="utf-8",
            )
            (meeting_dir / "meeting_audio.mp3").touch()

            with mock.patch("core.meetings.read_mp3_duration", return_value=125.0) as read_duration:
                meetings = list_meetings(Path(temporary_dir))

        read_duration.assert_called_once_with(meeting_dir / "meeting_audio.mp3")
        self.assertEqual(meetings[0].duration_seconds, 125.0)

    def test_derives_a_short_title_locally_from_transcript_markdown(self):
        transcript = (
            "# Raw Meeting Transcript\n\n"
            "**Audio:** `meeting_audio.wav`\n"
            "**Detected language:** `es`\n\n"
            "---\n\n"
            "Ya. ¿Me escuchas?\n"
            "Sí.\n"
            "Todo excepto la Cato.\n"
        )

        self.assertEqual(derive_meeting_title(transcript), "Todo excepto la Cato")

    def test_a_derived_title_never_keeps_the_speaker_label(self):
        """The library used to show "[Participante 1] Hola, Ana"."""
        transcript = (
            "# Raw\n\n---\n\n"
            "[Participante 1] Se revisó el cierre del trimestre con DELTA\n"
            "[Yo] Buenas.\n"
        )

        self.assertEqual(derive_meeting_title(transcript), "Se revisó el cierre del trimestre con DELTA")

    def test_a_short_first_line_does_not_leak_a_bracket_into_the_title(self):
        transcript = "# Raw\n\n---\n\n[Participante 1] Hola, Ana\n"

        self.assertNotIn("[", derive_meeting_title(transcript))

    def test_a_suggested_title_wins_over_the_derived_one(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir) / "20260101_120000"
            meeting_dir.mkdir()
            (meeting_dir / "transcript_raw.md").write_text(
                "# Raw\n\n---\n\nEstoy aquí en un co-work\n", encoding="utf-8"
            )
            write_suggested_title(meeting_dir, "Revisión de marca con Andesur")

            self.assertEqual(list_meetings(Path(temporary_dir))[0].title, "Revisión de marca con Andesur")

    def test_a_manual_title_wins_over_the_suggested_one(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir) / "20260101_120000"
            meeting_dir.mkdir()
            (meeting_dir / "transcript_raw.md").write_text("# Raw\n\n---\n\nUn texto\n", encoding="utf-8")
            write_suggested_title(meeting_dir, "Propuesta del modelo")
            (meeting_dir / "meeting_title.txt").write_text("El nombre que puse yo\n", encoding="utf-8")

            self.assertEqual(list_meetings(Path(temporary_dir))[0].title, "El nombre que puse yo")

    def test_a_broken_suggested_title_falls_back_to_the_derived_one(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir) / "20260101_120000"
            meeting_dir.mkdir()
            (meeting_dir / "transcript_raw.md").write_text(
                "# Raw\n\n---\n\nSe revisaron las ventas del trimestre\n", encoding="utf-8"
            )
            (meeting_dir / "meeting_title.json").write_text("{ esto no es json", encoding="utf-8")

            self.assertEqual(list_meetings(Path(temporary_dir))[0].title, "Se revisaron las ventas del trimestre")

    def test_a_meeting_listed_from_disk_carries_its_tags(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir) / "20260101_120000"
            meeting_dir.mkdir()
            (meeting_dir / "transcript_raw.md").write_text("# Raw\n\n---\n\nUn texto\n", encoding="utf-8")
            set_meeting_tags(meeting_dir, ["Andesur", "Minería"])

            self.assertEqual(list_meetings(Path(temporary_dir))[0].tags, ("Andesur", "Minería"))

    def test_a_meeting_without_tags_lists_an_empty_tuple(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir) / "20260101_120000"
            meeting_dir.mkdir()
            (meeting_dir / "transcript_raw.md").write_text("# Raw\n\n---\n\nUn texto\n", encoding="utf-8")

            self.assertEqual(list_meetings(Path(temporary_dir))[0].tags, ())

    def test_meeting_entry_exposes_the_improved_transcript_when_it_exists(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir) / "20260101_120000"
            meeting_dir.mkdir()
            (meeting_dir / "transcript_raw.md").write_text("# Raw\n\nSe revisaron ventas.", encoding="utf-8")
            (meeting_dir / "transcript_cleaned.md").write_text("# Raw\n\nSe revisaron ventas.\n", encoding="utf-8")

            meetings = list_meetings(Path(temporary_dir))

        self.assertEqual(meetings[0].improved_path, meeting_dir / "transcript_cleaned.md")

    def test_meeting_entry_has_no_improved_transcript_by_default(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir) / "20260101_120000"
            meeting_dir.mkdir()
            (meeting_dir / "transcript_raw.md").write_text("# Raw\n\nSe revisaron ventas.", encoding="utf-8")

            meetings = list_meetings(Path(temporary_dir))

        self.assertIsNone(meetings[0].improved_path)

    def test_meeting_entry_includes_summary_only_when_report_exists(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir) / "20260101_120000"
            meeting_dir.mkdir()
            (meeting_dir / "transcript_raw.md").write_text(
                "# Raw Meeting Transcript\n\n---\n\nSe revisaron las ventas del trimestre.",
                encoding="utf-8",
            )
            (meeting_dir / "meeting_report.md").write_text("# Resumen", encoding="utf-8")

            meetings = list_meetings(Path(temporary_dir))

        self.assertEqual(meetings[0].title, "Se revisaron las ventas del trimestre")
        self.assertEqual(meetings[0].summary_path.name, "meeting_report.md")

    def test_manual_meeting_title_overrides_transcript_derived_title(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir) / "20260101_120000"
            meeting_dir.mkdir()
            (meeting_dir / "transcript_raw.md").write_text(
                "# Raw Meeting Transcript\n\n---\n\nSe revisaron las ventas del trimestre.",
                encoding="utf-8",
            )
            (meeting_dir / "meeting_title.txt").write_text("Planificación Q4\n", encoding="utf-8")

            meetings = list_meetings(Path(temporary_dir))

        self.assertEqual(meetings[0].title, "Planificación Q4")

    def test_rename_selected_meeting_saves_override_and_updates_library(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting_dir = Path(temporary_dir) / "20260101_120000"
            meeting_dir.mkdir()
            transcript_path = meeting_dir / "transcript_raw.md"
            transcript_path.write_text(
                "# Raw Meeting Transcript\n\n---\n\nSe revisaron las ventas del trimestre.",
                encoding="utf-8",
            )
            entry = MeetingEntry(
                title="Se revisaron las ventas del trimestre",
                meeting_date=datetime(2026, 1, 1, 12, 0),
                duration_seconds=60,
                transcript_path=transcript_path,
                summary_path=None,
            )
            app = MeetingControlApp.__new__(MeetingControlApp)
            app.root = mock.Mock()
            app.meetings_table = mock.Mock()
            app.meetings_table.selection.return_value = ("0",)
            app.meetings_table.item.return_value = (
                entry.title,
                "01/01/2026 12:00",
                "00:01:00",
                "Ver",
                "—",
            )
            app._meeting_entries = {"0": entry}
            app.preview_title_label = mock.Mock()

            with mock.patch("meeting_gui.simpledialog.askstring", return_value="  Planificación Q4  "):
                app._rename_selected_meeting()

            self.assertEqual(
                (meeting_dir / "meeting_title.txt").read_text(encoding="utf-8").strip(),
                "Planificación Q4",
            )
            self.assertEqual(app._meeting_entries["0"].title, "Planificación Q4")
            app.meetings_table.item.assert_called_with(
                "0",
                values=("Planificación Q4", "01/01/2026 12:00", "00:01:00", "Ver", "—"),
            )
            app.preview_title_label.configure.assert_called_once_with(text="Planificación Q4")
            self.assertEqual(list_meetings(Path(temporary_dir))[0].title, "Planificación Q4")

    def test_rename_selected_meeting_rejects_empty_title(self):
        app = MeetingControlApp.__new__(MeetingControlApp)
        app.root = mock.Mock()
        app.meetings_table = mock.Mock()
        app.meetings_table.selection.return_value = ("0",)
        entry = MeetingEntry(
            title="Nombre original",
            meeting_date=datetime(2026, 1, 1, 12, 0),
            duration_seconds=None,
            transcript_path=Path("meeting/transcript_raw.md"),
            summary_path=None,
        )
        app._meeting_entries = {"0": entry}

        with (
            mock.patch("meeting_gui.simpledialog.askstring", return_value="   "),
            mock.patch("meeting_gui.messagebox.showwarning") as show_warning,
        ):
            app._rename_selected_meeting()

        show_warning.assert_called_once()
        self.assertEqual(app._meeting_entries["0"].title, "Nombre original")
        app.meetings_table.item.assert_not_called()

    @staticmethod
    def _write_wav(path: Path, seconds: int) -> None:
        with wave.open(str(path), "wb") as audio_file:
            audio_file.setparams((1, 2, 16_000, seconds * 16_000, "NONE", "not compressed"))
            audio_file.writeframes(b"\x00\x00" * seconds * 16_000)


class GlossaryEditorTests(unittest.TestCase):
    """The Glosario tab must persist edits and refresh the next Whisper prompt."""

    @staticmethod
    def _app(config: AppConfig) -> MeetingControlApp:
        app = MeetingControlApp.__new__(MeetingControlApp)
        app.root = mock.Mock()
        app.config = config
        app._glossary_entries = []
        app._glossary_dirty = True
        app.glossary_table = mock.Mock()
        app.glossary_table.get_children.return_value = ()
        app.glossary_table.selection.return_value = ()
        app.glossary_status_label = mock.Mock()
        app.glossary_edit_button = mock.Mock()
        app.glossary_delete_button = mock.Mock()
        return app

    def test_saving_updates_the_file_and_the_next_transcription_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "whisper_glossary.txt"
            path.write_text("# Header\nReunión técnica\n", encoding="utf-8")
            app = self._app(AppConfig(initial_prompt="Reunión técnica."))
            app._glossary_entries = [
                GlossaryEntry("Reunión técnica"),
                GlossaryEntry("Andesur", ("ANDESUL",)),
                GlossaryEntry("Ignacio", ("Inacio",)),
            ]

            with mock.patch.dict(os.environ, {"WHISPER_GLOSSARY_PATH": str(path)}, clear=True):
                self.assertTrue(app._save_glossary())

            self.assertIn("Ignacio | Inacio", path.read_text(encoding="utf-8"))
            self.assertEqual(app.config.initial_prompt, "Reunión técnica, Andesur, Ignacio.")
            self.assertFalse(app._glossary_dirty)

    def test_save_failure_keeps_the_edits_and_reports_the_error(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "whisper_glossary.txt"
            app = self._app(AppConfig())
            app._glossary_entries = [
                GlossaryEntry("One", ("variant",)),
                GlossaryEntry("Two", ("VARIANT",)),
            ]

            with (
                mock.patch.dict(os.environ, {"WHISPER_GLOSSARY_PATH": str(path)}, clear=True),
                mock.patch("meeting_gui.messagebox.showerror") as show_error,
            ):
                self.assertFalse(app._save_glossary())

            show_error.assert_called_once()
            self.assertTrue(app._glossary_dirty)
            self.assertFalse(path.exists())


class GuiLoopResilienceTests(unittest.TestCase):
    """A transient UI error must not silently stop the recording watch."""

    def test_live_status_reschedules_after_an_error(self):
        app = MeetingControlApp.__new__(MeetingControlApp)
        app.root = mock.Mock()
        app._refresh_live_status = mock.Mock(side_effect=RuntimeError("boom"))

        with mock.patch("meeting_gui.logger.exception") as log:
            app._update_live_status()

        log.assert_called_once()
        app.root.after.assert_called_once_with(250, app._update_live_status)

    def test_message_pump_reschedules_after_an_error(self):
        app = MeetingControlApp.__new__(MeetingControlApp)
        app.root = mock.Mock()
        app._drain_messages = mock.Mock(side_effect=RuntimeError("boom"))

        with mock.patch("meeting_gui.logger.exception") as log:
            app._poll_messages()

        log.assert_called_once()
        app.root.after.assert_called_once_with(120, app._poll_messages)


class CaptureWarningTests(unittest.TestCase):
    def test_warns_when_both_channels_are_silent(self):
        warnings = capture_warnings({"system": 0.0, "microphone": 0.0})
        self.assertEqual(len(warnings), 2)
        self.assertIn("SISTEMA no capturo audio", warnings[0])
        self.assertIn("MICROFONO no capturo audio", warnings[1])

    def test_system_only_mode_does_not_warn_about_microphone(self):
        warnings = capture_warnings({"system": 0.005, "microphone": 0.0}, system_only=True)
        self.assertEqual(warnings, ["El canal de SISTEMA capturo muy bajo. Revisa el volumen de salida."])

    def test_does_not_warn_when_both_channels_have_healthy_levels(self):
        self.assertEqual(capture_warnings({"system": 0.3, "microphone": 0.25}), [])


if __name__ == "__main__":
    unittest.main()
