"""Post-recording pipeline for one meeting, independent of any user interface.

The Tkinter window and the daemon that feeds the Electron front end both run
this. It owns no threading and no widgets: it emits serialisable messages
through ``emit`` and takes its collaborators as callables, so the caller
decides how they are built and where they are looked up.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from core.audio_optimizer import AudioOptimizationReport, optimize_wav_files
from core.capture_quality import (
    audio_drop_warning,
    capture_warnings,
    input_overflow_warning,
    loopback_reconnect_warning,
    loopback_stall_warning,
)
from core.meeting_events import (
    CaptureSaved,
    CloudSyncComplete,
    MeetingComplete,
    OperationProgress,
    OperationFailed,
    ProcessingPhase,
    TranscriptionProgress,
)
from core.meeting_meta import load_meeting_meta
from core.meetings import (
    MEETING_TITLE_FILENAME,
    MEETING_TITLE_JSON,
    write_capture_warnings,
    write_suggested_title,
)
from core.supabase_sync import SyncResult, sync_meeting

if TYPE_CHECKING:
    from core.audio_recorder import MeetingAudioRecorder, RecordingResult
    from core.config import AppConfig
    from core.transcriber import TranscriptionResult

logger = logging.getLogger(__name__)

Emit = Callable[[Any], None]


def optimize_meeting_audio(
    output_dir: Path,
    emit: Emit,
    on_progress: Callable[[float, str], None] | None = None,
) -> AudioOptimizationReport:
    """Convert the meeting WAVs to MP3, announcing the phase first.

    Skipped when the folder has no WAV left, so a meeting whose audio was
    already replaced reports nothing instead of a second optimization phase.
    """

    if not any(output_dir.glob("*.wav")):
        return AudioOptimizationReport(converted=(), warnings=())
    emit(
        ProcessingPhase(
            "OPTIMIZANDO AUDIO",
            "Comprimiendo las pistas de audio para reducir el espacio usado...",
            "optimizing",
        )
    )
    return optimize_wav_files(output_dir, on_progress=on_progress)


@dataclass(frozen=True)
class MeetingSessionOptions:
    """What to produce once the capture ends."""

    summary_enabled: bool = True
    cleanup_enabled: bool = True


class MeetingSession:
    """Take one finished recording through transcription, reports and storage.

    ``create_transcriber``, ``summarizer_factory``, ``summary_config_factory``
    and ``optimize`` are looked up by the caller, so patching them where the
    application normally resolves them still takes effect.
    """

    def __init__(
        self,
        *,
        recorder: MeetingAudioRecorder,
        output_dir: Path,
        config: AppConfig,
        options: MeetingSessionOptions,
        emit: Emit,
        create_transcriber: Callable[..., Any],
        summarizer_factory: Callable[..., Any],
        summary_config_factory: Callable[..., Any],
        optimize: Callable[[Path], AudioOptimizationReport],
        log: logging.Logger | None = None,
        cloud_sync: Callable[[Path], SyncResult | None] | None = None,
    ) -> None:
        self._recorder = recorder
        self._output_dir = output_dir
        self._config = config
        self._options = options
        self._emit = emit
        self._create_transcriber = create_transcriber
        self._summarizer_factory = summarizer_factory
        self._summary_config_factory = summary_config_factory
        self._optimize = optimize
        self._log = log or logger
        self._cloud_sync = cloud_sync or (lambda directory: sync_meeting(directory, config))

    def run(self) -> None:
        """Run the whole pipeline and report the outcome; never raises."""

        output_dir = self._output_dir
        try:
            recording = self._recorder.stop()
            warnings = self._capture_warnings(recording)
            # Written next to the meeting, not only shown: a toast is gone by the
            # time the meeting is opened, and a recording that captured half the
            # conversation has to say so for as long as it exists.
            write_capture_warnings(output_dir, warnings)
            self._emit(CaptureSaved(recording.mixed_wav, warnings))
            transcriber = self._create_transcriber(diarize=self._config.enable_diarization)
            transcriber.on_progress = lambda processed, total: self._emit(
                TranscriptionProgress(processed, total)
            )
            self._emit(
                ProcessingPhase(
                    "TRANSCRIBIENDO",
                    "Transcripcion local con diarizacion de participantes...",
                    "transcribing",
                )
            )
            transcript = transcriber.transcribe_tracks(
                [("Yo", recording.microphone_raw_wav), ("Participantes", recording.system_raw_wav)],
                output_dir,
                fallback_audio=recording.mixed_wav,
            )
            report_path, analysis_path, summarizer = self._write_reports(transcript)
            self._suggest_title(transcript, report_path, summarizer)
        except Exception as exc:
            self._log.exception("Meeting recording or post-processing failed")
            optimization = self._optimize(output_dir)
            self._emit(OperationFailed(str(exc), optimization))
            return

        optimization = self._optimize(output_dir)
        self._upload_to_cloud()
        self._emit(
            MeetingComplete(
                output_dir,
                transcript.markdown_path,
                report_path,
                analysis_path,
                optimization,
            )
        )

    def _suggest_title(
        self,
        transcript: TranscriptionResult,
        report_path: Path | None,
        summarizer: Any | None,
    ) -> None:
        """Ask the provider for a name for the meeting.

        Reuses the summarizer the reports already built: one provider per meeting.
        Only runs when the summary was requested — without it the user has said
        the transcript must not leave the machine, and a title is still a call. A
        name written by hand always wins, and a failure is silent: the meeting is
        already saved and a title is cosmetic.
        """

        output_dir = self._output_dir
        if not self._options.summary_enabled or summarizer is None:
            return
        if (output_dir / MEETING_TITLE_FILENAME).is_file():
            return
        # Only a suggestion that exists is worth keeping: re-titling on every
        # retry would cost a provider call each time the pipeline is re-run.
        if (output_dir / MEETING_TITLE_JSON).is_file():
            return
        # The calendar already named it, and its name beats the model's.
        event = load_meeting_meta(output_dir).calendar_event
        if event is not None and event.title:
            return

        text = ""
        if report_path is not None:
            try:
                text = report_path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError):
                text = ""
        if not text.strip():
            text = transcript.text

        try:
            title = summarizer.suggest_title(text, tags=load_meeting_meta(output_dir).tags)
            if isinstance(title, str) and title.strip():
                write_suggested_title(output_dir, title)
        except Exception as exc:
            self._log.warning("Could not suggest a title for %s: %s", output_dir, exc)

    def _upload_to_cloud(self) -> None:
        """Copy the finished meeting into the client's registry, when configured.

        The meeting is already on disk by now, so an upload that fails is
        reported and never turned into a failed meeting.
        """

        try:
            result = self._cloud_sync(self._output_dir)
        except Exception as exc:
            self._log.warning("Could not upload %s to Supabase: %s", self._output_dir, exc)
            self._emit(CloudSyncComplete(self._output_dir, False, str(exc)))
            return
        if result is None:
            return
        action = "insertada" if result.created else "actualizada"
        self._emit(
            CloudSyncComplete(
                self._output_dir,
                True,
                f"Reunión {action} en Supabase para {result.cliente}.",
                result.row_id,
            )
        )

    def _capture_warnings(self, recording: RecordingResult) -> list[str]:
        """Report every way the capture can come back incomplete."""

        warnings = capture_warnings(self._recorder.session_peaks())
        stall_warning = loopback_stall_warning(
            recording.system_stalled_seconds,
            recording.duration_seconds,
            self._config.loopback_stall_seconds,
        )
        if stall_warning:
            warnings.append(stall_warning)
        reconnect_warning = loopback_reconnect_warning(recording.system_reconnects)
        if reconnect_warning:
            warnings.append(reconnect_warning)
        drop_warning = audio_drop_warning(recording.dropped_blocks)
        if drop_warning:
            warnings.append(drop_warning)
        overflow_warning = input_overflow_warning(recording.input_overflows)
        if overflow_warning:
            warnings.append(overflow_warning)
        if recording.close_warning:
            # The capture closed badly, but the mixed track was written anyway;
            # the user should know the tail of the audio may be cut.
            warnings.append(
                "La captura no se cerro limpiamente; el audio guardado puede estar incompleto. "
                f"Detalle: {recording.close_warning}"
            )
        return warnings

    def _write_reports(
        self, transcript: TranscriptionResult
    ) -> tuple[Path | None, Path | None, Any | None]:
        """Clean up the transcript and write the report and analysis, if asked.

        Returns the summarizer it built so the caller can ask for a title with the
        same provider instead of constructing a second one.
        """

        summary_enabled = self._options.summary_enabled
        cleanup_enabled = self._options.cleanup_enabled
        if not (summary_enabled or cleanup_enabled):
            return None, None, None

        output_dir = self._output_dir
        self._emit(
            ProcessingPhase(
                "GENERANDO INFORMES",
                "Mejorando la transcripcion y creando resumen y analisis de la reunion..."
                if summary_enabled
                else "Generando la transcripcion mejorada...",
                "summarizing",
            )
        )
        summarizer = self._summarizer_factory(
            self._summary_config_factory(
                provider=self._config.summary_provider,
                anthropic_model=self._config.anthropic_model,
                google_model=self._config.google_model,
                openrouter_model=self._config.openrouter_model,
                cleanup_pass=cleanup_enabled,
            )
        )

        working_text = transcript.text
        step_count = int(cleanup_enabled) + 2
        completed_steps = 0

        def report_progress(detail: str, complete: bool = False) -> None:
            nonlocal completed_steps
            if complete:
                completed_steps += 1
            self._emit(
                OperationProgress(
                    detail=detail,
                    percent=(completed_steps / step_count) * 100,
                )
            )

        if cleanup_enabled:
            report_progress("Mejorando la transcripción…")
            try:
                improved_path = summarizer.save_cleaned_transcript(transcript.text, output_dir)
            except Exception:
                # A failed cleanup must not discard the raw transcript or the report.
                self._log.exception("Could not save the improved transcript in %s", output_dir)
            else:
                if improved_path is not None:
                    working_text = improved_path.read_text(encoding="utf-8-sig").strip()
            report_progress("Transcripción mejorada.", complete=True)

        if not summary_enabled:
            return None, None, summarizer

        report_progress("Generando el informe…")
        report_path = summarizer.summarize_to_file(working_text, output_dir)
        report_progress("Informe generado.", complete=True)
        analysis_path = output_dir / "meeting_analysis.md"
        report_progress("Generando el análisis…")
        analysis_path.write_text(
            summarizer.build_meeting_analysis(working_text).strip() + "\n",
            encoding="utf-8-sig",
        )
        report_progress("Análisis generado.", complete=True)
        return report_path, analysis_path, summarizer
