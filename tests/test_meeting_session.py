from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.audio_optimizer import AudioOptimizationReport
from core.meeting_events import (
    CaptureSaved,
    CloudSyncComplete,
    MeetingComplete,
    OperationProgress,
    OperationFailed,
    ProcessingPhase,
    TranscriptionProgress,
)
from core.meeting_session import MeetingSession, MeetingSessionOptions
from core.supabase_sync import SyncResult, SupabaseSyncError


def _config() -> mock.Mock:
    return mock.Mock(
        enable_diarization=False,
        loopback_stall_seconds=15.0,
        summary_provider="openrouter",
        anthropic_model="anthropic-model",
        google_model="google-model",
        openrouter_model="openrouter-model",
    )


class MeetingSessionTests(unittest.TestCase):
    """The UI-independent pipeline the Tkinter window and the daemon both run."""

    def _session(self, output_dir: Path, *, events: list, recorder: mock.Mock, **overrides) -> MeetingSession:
        transcript = mock.Mock(text="Reunion de prueba", markdown_path=output_dir / "transcript_raw.md")
        transcriber = mock.Mock()
        transcriber.transcribe_tracks.return_value = transcript
        summarizer = mock.Mock()
        summarizer.save_cleaned_transcript.return_value = None
        summarizer.summarize_to_file.return_value = output_dir / "meeting_report.md"
        summarizer.build_meeting_analysis.return_value = "# Analisis"
        settings = dict(
            recorder=recorder,
            output_dir=output_dir,
            config=_config(),
            options=MeetingSessionOptions(),
            emit=events.append,
            create_transcriber=mock.Mock(return_value=transcriber),
            summarizer_factory=mock.Mock(return_value=summarizer),
            summary_config_factory=mock.Mock(side_effect=lambda **kwargs: mock.Mock(**kwargs)),
            optimize=mock.Mock(return_value=AudioOptimizationReport(converted=(), warnings=())),
            log=mock.Mock(),
        )
        settings.update(overrides)
        return MeetingSession(**settings)

    def test_a_failed_capture_is_reported_instead_of_raising(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            output_dir = Path(temporary_dir)
            recorder = mock.Mock()
            recorder.stop.side_effect = RuntimeError("device disappeared")
            events: list = []
            report = AudioOptimizationReport(converted=(), warnings=("sin ffmpeg",))
            session = self._session(output_dir, events=events, recorder=recorder)
            session._optimize = mock.Mock(return_value=report)

            session.run()

        failure = events[-1]
        self.assertIsInstance(failure, OperationFailed)
        self.assertIn("device disappeared", failure.message)
        self.assertIs(failure.storage_optimization, report)
        session._optimize.assert_called_once_with(output_dir)

    def test_reports_are_skipped_when_nothing_was_requested(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            output_dir = Path(temporary_dir)
            recorder = mock.Mock()
            recorder.stop.return_value = mock.Mock(
                mixed_wav=output_dir / "meeting_audio.wav",
                system_raw_wav=output_dir / "system.wav",
                microphone_raw_wav=output_dir / "microphone.wav",
                duration_seconds=60.0,
                system_stalled_seconds=0.0,
                system_reconnects=0,
                dropped_blocks=0,
                input_overflows=0,
            )
            recorder.session_peaks.return_value = {"system": 0.1, "microphone": 0.1}
            events: list = []
            summarizer_factory = mock.Mock()
            session = self._session(
                output_dir,
                events=events,
                recorder=recorder,
                options=MeetingSessionOptions(summary_enabled=False, cleanup_enabled=False),
                summarizer_factory=summarizer_factory,
            )

            session.run()

        summarizer_factory.assert_not_called()
        phases = [event.state for event in events if isinstance(event, ProcessingPhase)]
        self.assertEqual(phases, ["transcribing"])
        complete = events[-1]
        self.assertIsInstance(complete, MeetingComplete)
        self.assertIsNone(complete.report)
        self.assertIsNone(complete.analysis)

    def test_a_silent_meeting_channel_is_saved_next_to_the_meeting(self):
        """The toast disappears; the meeting that lost half the audio does not."""
        with tempfile.TemporaryDirectory() as temporary_dir:
            output_dir = Path(temporary_dir)
            recorder = mock.Mock()
            recorder.stop.return_value = mock.Mock(
                mixed_wav=output_dir / "meeting_audio.wav",
                system_raw_wav=None,
                microphone_raw_wav=output_dir / "microphone.wav",
                duration_seconds=3540.0,
                system_stalled_seconds=0.0,
                system_reconnects=0,
                dropped_blocks=0,
                input_overflows=0,
                close_warning=None,
            )
            recorder.session_peaks.return_value = {"system": 0.0, "microphone": 0.2}
            events: list = []
            session = self._session(output_dir, events=events, recorder=recorder)

            session.run()

            saved = (output_dir / "capture_warnings.txt").read_text(encoding="utf-8")

        self.assertIn("no capturo audio", saved)
        self.assertIn("SISTEMA", saved)
        captured = next(event for event in events if isinstance(event, CaptureSaved))
        self.assertEqual(len(captured.warnings), 1)
        self.assertIn(captured.warnings[0], saved)

    def test_a_clean_capture_writes_no_warning_file(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            output_dir = Path(temporary_dir)
            recorder = mock.Mock()
            recorder.stop.return_value = mock.Mock(
                mixed_wav=output_dir / "meeting_audio.wav",
                system_raw_wav=output_dir / "system.wav",
                microphone_raw_wav=output_dir / "microphone.wav",
                duration_seconds=60.0,
                system_stalled_seconds=0.0,
                system_reconnects=0,
                dropped_blocks=0,
                input_overflows=0,
                close_warning=None,
            )
            recorder.session_peaks.return_value = {"system": 0.1, "microphone": 0.1}
            session = self._session(output_dir, events=[], recorder=recorder)

            session.run()

            self.assertFalse((output_dir / "capture_warnings.txt").exists())

    def test_transcription_progress_reaches_the_emitter(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            output_dir = Path(temporary_dir)
            recorder = mock.Mock()
            recorder.stop.return_value = mock.Mock(
                mixed_wav=output_dir / "meeting_audio.wav",
                system_raw_wav=output_dir / "system.wav",
                microphone_raw_wav=output_dir / "microphone.wav",
                duration_seconds=60.0,
                system_stalled_seconds=0.0,
                system_reconnects=0,
                dropped_blocks=0,
                input_overflows=0,
            )
            recorder.session_peaks.return_value = {"system": 0.1, "microphone": 0.1}
            events: list = []
            transcriber = mock.Mock()
            transcriber.transcribe_tracks.return_value = mock.Mock(
                text="Reunion de prueba", markdown_path=output_dir / "transcript_raw.md"
            )

            def transcribe(*_args, **_kwargs):
                transcriber.on_progress(30.0, 60.0)
                return transcriber.transcribe_tracks.return_value

            transcriber.transcribe_tracks.side_effect = transcribe
            session = self._session(
                output_dir,
                events=events,
                recorder=recorder,
                create_transcriber=mock.Mock(return_value=transcriber),
            )

            session.run()

        self.assertIn(TranscriptionProgress(30.0, 60.0), events)

    def test_report_generation_reports_stage_percentages(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            output_dir = Path(temporary_dir)
            recorder = mock.Mock()
            recorder.stop.return_value = mock.Mock(
                mixed_wav=output_dir / "meeting_audio.wav",
                system_raw_wav=output_dir / "system.wav",
                microphone_raw_wav=output_dir / "microphone.wav",
                duration_seconds=60.0,
                system_stalled_seconds=0.0,
                system_reconnects=0,
                dropped_blocks=0,
                input_overflows=0,
            )
            recorder.session_peaks.return_value = {"system": 0.1, "microphone": 0.1}
            events: list = []
            session = self._session(output_dir, events=events, recorder=recorder)

            session.run()

        progress = [event for event in events if isinstance(event, OperationProgress)]
        self.assertEqual(progress[0].percent, 0)
        self.assertTrue(any("Generando el informe" in event.detail for event in progress))
        self.assertEqual(progress[-1].percent, 100)

    def _finished_meeting(self, output_dir: Path) -> mock.Mock:
        recorder = mock.Mock()
        recorder.stop.return_value = mock.Mock(
            mixed_wav=output_dir / "meeting_audio.wav",
            system_raw_wav=output_dir / "system.wav",
            microphone_raw_wav=output_dir / "microphone.wav",
            duration_seconds=60.0,
            system_stalled_seconds=0.0,
            system_reconnects=0,
            dropped_blocks=0,
            input_overflows=0,
        )
        recorder.session_peaks.return_value = {"system": 0.1, "microphone": 0.1}
        return recorder

    def test_the_finished_meeting_is_uploaded_before_it_is_reported_complete(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            output_dir = Path(temporary_dir)
            events: list = []
            result = SyncResult(
                row_id="row-1",
                created=True,
                cliente="Acme Group",
                hash_transcripcion="abc",
                characters=120,
                duration_seconds=60.0,
            )
            cloud_sync = mock.Mock(return_value=result)
            session = self._session(
                output_dir,
                events=events,
                recorder=self._finished_meeting(output_dir),
                cloud_sync=cloud_sync,
            )

            session.run()

        cloud_sync.assert_called_once_with(output_dir)
        synced = next(event for event in events if isinstance(event, CloudSyncComplete))
        self.assertTrue(synced.ok)
        self.assertEqual(synced.row_id, "row-1")
        self.assertIn("insertada", synced.detail)
        self.assertIsInstance(events[-1], MeetingComplete)

    def test_a_failed_upload_does_not_fail_the_meeting(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            output_dir = Path(temporary_dir)
            events: list = []
            cloud_sync = mock.Mock(side_effect=SupabaseSyncError("Supabase respondio 400: sin conexion"))
            session = self._session(
                output_dir,
                events=events,
                recorder=self._finished_meeting(output_dir),
                cloud_sync=cloud_sync,
            )

            session.run()

        failed = next(event for event in events if isinstance(event, CloudSyncComplete))
        self.assertFalse(failed.ok)
        self.assertIn("400", failed.detail)
        self.assertIsInstance(events[-1], MeetingComplete)
        self.assertFalse(any(isinstance(event, OperationFailed) for event in events))

    def test_an_unconfigured_registry_reports_nothing(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            output_dir = Path(temporary_dir)
            events: list = []
            session = self._session(
                output_dir,
                events=events,
                recorder=self._finished_meeting(output_dir),
                cloud_sync=mock.Mock(return_value=None),
            )

            session.run()

        self.assertFalse(any(isinstance(event, CloudSyncComplete) for event in events))
        self.assertIsInstance(events[-1], MeetingComplete)


if __name__ == "__main__":
    unittest.main()
