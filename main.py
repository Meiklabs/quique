"""Interactive CLI for the Meik Labs local meeting assistant."""

from __future__ import annotations

import argparse
import math
import os
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from core.audio_recorder import AudioDeviceSelection, AudioRecorderError, MeetingAudioRecorder
from core.capture_quality import (
    LOOPBACK_STALL_SECONDS,
    audio_drop_warning,
    capture_warnings,
    input_overflow_warning,
    loopback_reconnect_warning,
    loopback_stall_warning,
)
from core.config import AppConfig, load_config
from core.logging_setup import configure_logging
from core.single_instance import acquire_single_instance
from core.summarizer import MeetingSummarizer, SummaryConfig, SummaryError
from core.supabase_sync import SupabaseConfigError, SupabaseSyncError, sync_meeting
from core.transcriber import FasterWhisperTranscriber, TranscriptionConfig, TranscriptionError

SPINNER = "|/-\\"

def _db(level: float) -> str:
    """Return a short dBFS label for a linear amplitude."""

    if level <= 0:
        return "  -inf"
    return f"{20 * math.log10(level):6.1f}"


def _db_label(level: float) -> str:
    """Return a dBFS label including the unit, for post-recording summaries."""

    if level <= 0:
        return "-inf dBFS"
    return f"{20 * math.log10(level):.1f} dBFS"


def _run_recording_status(
    recorder: MeetingAudioRecorder,
    stop_event: threading.Event,
    max_seconds: float = 0.0,
    silence_stop_seconds: float = 0.0,
    stall_seconds: float = LOOPBACK_STALL_SECONDS,
    system_voice_notice_seconds: float = 90.0,
) -> None:
    """Show a live recording indicator until the user stops the capture.

    The indicator makes it obvious that recording is in progress and whether each
    source is actually receiving signal, which is the fastest way to notice a
    muted endpoint or a wrong capture device. It also stops the capture once the
    silence limit is reached, so a forgotten recording does not grow for hours
    after the meeting ended.
    """

    frame = 0
    stopped_for_silence = False
    try:
        while not stop_event.is_set():
            time.sleep(0.25)
            elapsed = recorder.elapsed_seconds()
            levels = recorder.levels()
            stamp = f"{int(elapsed) // 60:02d}:{int(elapsed) % 60:02d}"
            remaining = f" / {max_seconds:.0f}s" if max_seconds else ""
            silence = recorder.silence_seconds() if silence_stop_seconds > 0 else 0.0
            silence_note = f"sin audio {int(silence) // 60:02d}:{int(silence) % 60:02d}  " if silence >= 60 else ""
            stalled = recorder.system_stalled_seconds()
            stall_note = (
                f"SIN DATOS DE SISTEMA hace {int(stalled) // 60:02d}:{int(stalled) % 60:02d}  "
                if stalled >= stall_seconds
                else ""
            )
            system_voice = recorder.system_voice_silence_seconds()
            voice_note = (
                f"SIN VOZ DE REUNION hace {int(system_voice) // 60:02d}:{int(system_voice) % 60:02d}  "
                if system_voice_notice_seconds > 0
                and system_voice >= system_voice_notice_seconds
                and recorder.has_voice_activity()
                and stalled < stall_seconds
                else ""
            )
            sys.stdout.write(
                f"\r REC {SPINNER[frame % 4]} {stamp}{remaining}  "
                f"sistema {_db(levels.get('system', 0.0))} dBFS  "
                f"microfono {_db(levels.get('microphone', 0.0))} dBFS  "
                f"{stall_note}{voice_note}{silence_note}[Enter para detener]   "
            )
            sys.stdout.flush()
            frame += 1
            if max_seconds and elapsed >= max_seconds:
                break
            if silence_stop_seconds > 0 and recorder.silence_autostop_due(silence_stop_seconds):
                stopped_for_silence = True
                break
    except KeyboardInterrupt:
        pass
    sys.stdout.write("\r" + " " * 150 + "\r")
    sys.stdout.flush()
    if stopped_for_silence:
        print(
            f"Sin audio durante {silence_stop_seconds / 60:.0f} min: "
            "se detiene la grabacion automaticamente."
        )


def report_capture_quality(
    recorder: MeetingAudioRecorder,
    system_only: bool,
    duration_seconds: float = 0.0,
    stall_seconds: float = LOOPBACK_STALL_SECONDS,
    reconnects: int = 0,
    dropped_blocks: int = 0,
    overflows: int = 0,
) -> None:
    """Report the recorded signal level and warn when a channel captured nothing.

    A silent channel is otherwise invisible: the WAV is still produced and the
    transcript simply comes back empty, so the problem is only noticed after the
    meeting is over. Surfacing it here keeps that failure mode visible.
    """

    peaks = recorder.session_peaks()
    system_peak = peaks.get("system", 0.0)
    microphone_peak = peaks.get("microphone", 0.0)

    warnings = capture_warnings(peaks, system_only)
    stall_warning = loopback_stall_warning(
        recorder.system_stalled_seconds(),
        duration_seconds or recorder.elapsed_seconds(),
        stall_seconds,
    )
    if stall_warning:
        warnings.append(stall_warning)
    reconnect_warning = loopback_reconnect_warning(reconnects or recorder.system_reconnects())
    if reconnect_warning:
        warnings.append(reconnect_warning)
    drop_warning = audio_drop_warning(dropped_blocks)
    if drop_warning:
        warnings.append(drop_warning)
    overflow_warning = input_overflow_warning(overflows)
    if overflow_warning:
        warnings.append(overflow_warning)

    print(f"Niveles grabados: sistema {_db_label(system_peak)} | microfono {_db_label(microphone_peak)}")
    if not warnings:
        return

    print("")
    print("=" * 68)
    print(" AVISO: la grabacion puede estar incompleta")
    print("=" * 68)
    for warning in warnings:
        print(f" - {warning}")
    print("")
    print(" Diagnostico: python check_capture.py test")
    print("=" * 68)
    print("")


def _start_stop_watcher(stop_event: threading.Event) -> None:
    """Set ``stop_event`` once the user presses Enter."""

    def _wait() -> None:
        try:
            input()
        except (EOFError, KeyboardInterrupt):
            pass
        finally:
            stop_event.set()

    threading.Thread(target=_wait, daemon=True).start()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Record, transcribe, and summarize Teams meetings locally.")
    parser.add_argument("--list-devices", action="store_true", help="Print audio devices and exit.")
    parser.add_argument("--check-devices", action="store_true", help="Validate selected audio devices and exit.")
    parser.add_argument("--system-device", type=int, help="System-audio capture device index, e.g. Stereo Mix.")
    parser.add_argument("--mic-device", type=int, help="Microphone input device index.")
    parser.add_argument(
        "--backend",
        choices=["wasapi-loopback", "stereo-mix"],
        default="wasapi-loopback",
        help="System-audio capture backend. wasapi-loopback captures any output, including Bluetooth/AirPods.",
    )
    parser.add_argument("--loopback-device", help="Loopback endpoint name substring, e.g. 'AirPods'.")
    parser.add_argument(
        "--mic-name",
        help="Microphone name substring. Defaults to the microphone of the captured headset.",
    )
    parser.add_argument("--no-summary", action="store_true", help="Skip external AI summarization.")
    parser.add_argument("--provider", choices=["openrouter", "anthropic", "google", "lmstudio"], help="Summary provider.")
    parser.add_argument("--model", help="faster-whisper model size, e.g. large-v3, medium, small.")
    parser.add_argument("--prompt", help="Optional technical glossary/context to bias Whisper transcription.")
    parser.add_argument("--whisperx", action="store_true", help="Use WhisperX and optional diarization for multi-speaker meetings.")
    parser.add_argument("--diarize", action="store_true", help="Enable speaker diarization when using WhisperX.")
    parser.add_argument("--cleanup", action="store_true", help="Run a conservative transcription cleanup pass with the selected LLM.")
    parser.add_argument("--meeting-type", choices=["technical", "business", "general"], default="technical", help="Meeting type for analysis prompts.")
    parser.add_argument("--analysis-only", action="store_true", help="Generate meeting analysis without standard summary.")
    parser.add_argument("--lmstudio-url", default="http://localhost:1234/v1", help="LM Studio OpenAI-compatible base URL.")
    parser.add_argument("--lmstudio-model", default="local-model", help="LM Studio model name.")
    parser.add_argument(
        "--system-only",
        action="store_true",
        help="Record only the system audio (what others say) and skip the microphone.",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=0.0,
        help="Auto-start and stop recording after N seconds (0 = manual Enter control).",
    )
    parser.add_argument(
        "--silence-stop-minutes",
        type=float,
        default=None,
        help=(
            "Stop recording after N minutes without audio (0 disables it). "
            "Defaults to MEIK_SILENCE_AUTOSTOP_MINUTES, or 10 minutes."
        ),
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Abre la interfaz de escritorio (Quique, Electron).",
    )
    parser.add_argument(
        "--legacy-gui",
        action="store_true",
        help="Abre la ventana de Tkinter, que se conserva como referencia.",
    )
    parser.add_argument(
        "--upload-meeting",
        metavar="CARPETA",
        help=(
            "Sube a Supabase una reunion ya transcrita (por ejemplo "
            "outputs/20261126_091017) y termina, sin grabar nada."
        ),
    )
    return parser.parse_args()


def upload_meeting(directory: Path, config: AppConfig) -> int:
    """Push one finished meeting folder to the client's registry."""

    try:
        result = sync_meeting(directory, config)
    except (SupabaseSyncError, SupabaseConfigError, OSError, ValueError) as exc:
        print(f"Error: {exc}")
        return 1
    if result is None:
        print("Supabase no esta configurado: define SUPABASE_URL y SUPABASE_SERVICE_ROLE_KEY en .env.")
        return 1
    action = "insertada" if result.created else "actualizada"
    print(
        f"Reunion {action} en Supabase para {result.cliente} "
        f"({result.characters} caracteres, id {result.row_id})."
    )
    return 0


def upload_meeting_quietly(directory: Path, config: AppConfig) -> None:
    """Upload without turning a failure into a failed transcription run."""

    try:
        result = sync_meeting(directory, config)
    except Exception as exc:
        print(f"No se pudo subir la reunion a Supabase: {exc}")
        return
    if result is None:
        return
    print(f"Reunion {'insertada' if result.created else 'actualizada'} en Supabase (id {result.row_id}).")


def launch_desktop_app() -> int:
    """Open the Electron window, or explain how to build it.

    The desktop app owns its own single-instance lock, so this runs before the
    Python one: asking for the window when it is already open should focus it,
    not fail.
    """

    desktop = Path(__file__).resolve().parent / "desktop"
    candidates: list[tuple[Path, list[str]]] = [
        (desktop / "dist" / "win-unpacked" / "Quique.exe", []),
        (desktop / "dist" / "mac" / "Quique.app" / "Contents" / "MacOS" / "Quique", []),
        (desktop / "node_modules" / "electron" / "dist" / "electron.exe", [str(desktop)]),
        (desktop / "node_modules" / "electron" / "dist" / "electron", [str(desktop)]),
    ]
    for executable, extra in candidates:
        if executable.is_file():
            subprocess.Popen([str(executable), *extra], cwd=str(desktop))
            return 0

    print("La interfaz de escritorio no esta construida todavia.")
    print("")
    print("  pnpm --dir desktop install")
    print("  pnpm --dir desktop build")
    print("")
    print("Para abrir la ventana de Tkinter mientras tanto: python main.py --legacy-gui")
    return 1


def _force_utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def main() -> int:
    _force_utf8_console()
    log_path = configure_logging()
    args = parse_args()
    config = load_config()

    if args.gui:
        return launch_desktop_app()

    if args.upload_meeting:
        return upload_meeting(Path(args.upload_meeting).expanduser(), config)

    if args.list_devices:
        from core.wasapi_loopback import format_loopback_devices, list_loopback_devices, pyaudiowpatch_available
        print("WASAPI loopback devices (recommended for Bluetooth/AirPods):")
        if pyaudiowpatch_available():
            print(format_loopback_devices(list_loopback_devices()))
        else:
            print("  pyaudiowpatch is not installed; run `pip install pyaudiowpatch`.")
        print("")
        print(MeetingAudioRecorder.list_devices())
        return 0

    output_dir = config.output_root / datetime.now().strftime("%Y%m%d_%H%M%S")
    if log_path is not None:
        print(f"Log: {log_path}")

    if not acquire_single_instance():
        message = (
            "Ya hay otra instancia del asistente abierta. Cierra esa ventana antes de "
            "grabar: dos instancias se pelean por el mismo dispositivo de audio."
        )
        if args.legacy_gui:
            from meeting_gui import show_startup_error

            show_startup_error(message)
        else:
            print(f"Error: {message}")
        return 1

    # The microphone defaults to the system input device rather than being paired
    # with the captured headset: on Bluetooth headsets the microphone (HFP) and
    # the loopback-captured output (A2DP) cannot be active at the same time, so
    # pairing them silently breaks one of the two channels.
    mic_name = args.mic_name

    recorder = MeetingAudioRecorder(
        output_dir=output_dir,
        target_sample_rate=config.sample_rate,
        target_channels=config.channels,
        devices=AudioDeviceSelection(
            system_output_device=args.system_device,
            microphone_device=args.mic_device,
        ),
        backend=args.backend,
        loopback_device_name=args.loopback_device,
        loopback_device_index=args.system_device if args.backend == "wasapi-loopback" else None,
        microphone_device_name=mic_name,
        system_only=args.system_only,
        stall_seconds=config.loopback_stall_seconds,
    )

    if args.check_devices:
        try:
            print(recorder.check_devices())
            return 0
        except AudioRecorderError as exc:
            print(f"Error: {exc}")
            return 1

    if args.legacy_gui:
        from meeting_gui import run_gui

        return run_gui(config)

    transcriber_config = TranscriptionConfig(
        model_size=args.model or config.whisper_model,
        device=config.whisper_device,
        compute_type=config.whisper_compute_type,
        language=config.language,
        allow_cpu_fallback=config.allow_cpu_fallback,
        initial_prompt=args.prompt or config.initial_prompt,
        use_whisperx=args.whisperx,
        diarize=args.diarize or config.enable_diarization,
        hf_token=os.getenv("HF_TOKEN"),
    )

    try:
        if args.duration > 0:
            print(f"Auto-start: recording for {args.duration:.0f} seconds...")
        else:
            input("Press Enter to start recording...")
        loopback_device = recorder.start()
        if loopback_device is not None:
            print(f"Recording system audio from loopback: {loopback_device.clean_name}")
        else:
            print("Recording system audio from Stereo Mix / loopback input.")
        if args.duration > 0:
            print(f"Recording {args.duration:.0f}s. Habla ahora.")
        else:
            print("Recording. Press Enter to stop (Ctrl+C also stops and continues).")

        stop_event = threading.Event()
        _start_stop_watcher(stop_event)
        silence_stop_seconds = (
            config.silence_autostop_seconds
            if args.silence_stop_minutes is None
            else max(0.0, args.silence_stop_minutes * 60.0)
        )
        _run_recording_status(
            recorder,
            stop_event,
            args.duration,
            silence_stop_seconds,
            config.loopback_stall_seconds,
            config.system_voice_notice_seconds,
        )

        recording = recorder.stop()
        print(f"Saved mixed audio: {recording.mixed_wav}")
        report_capture_quality(
            recorder,
            args.system_only,
            recording.duration_seconds,
            config.loopback_stall_seconds,
            recording.system_reconnects,
            recording.dropped_blocks,
            recording.input_overflows,
        )

        transcriber = FasterWhisperTranscriber(transcriber_config)
        if transcriber_config.use_whisperx or transcriber_config.diarize:
            print("Transcribing with WhisperX and optional diarization...")
        else:
            print("Transcribing locally with faster-whisper...")
        transcript = transcriber.transcribe_tracks(
            [("Yo", recording.microphone_raw_wav), ("Participantes", recording.system_raw_wav)],
            output_dir,
            fallback_audio=recording.mixed_wav,
        )
        print(f"Saved transcript: {transcript.markdown_path}")

        if not args.no_summary:
            print("Generating AI meeting outputs...")
            summarizer = MeetingSummarizer(
                SummaryConfig(
                    provider=args.provider or config.summary_provider,
                    anthropic_model=config.anthropic_model,
                    google_model=config.google_model,
                    openrouter_model=config.openrouter_model,
                    lmstudio_base_url=args.lmstudio_url,
                    lmstudio_model=args.lmstudio_model,
                    cleanup_pass=args.cleanup,
                    meeting_type=args.meeting_type,
                )
            )

            cleaned_path = summarizer.save_cleaned_transcript(transcript.text, output_dir)
            if cleaned_path is not None:
                print(f"Saved improved transcript: {cleaned_path}")
                cleaned_transcript = cleaned_path.read_text(encoding="utf-8-sig")
            else:
                cleaned_transcript = transcript.text

            if args.analysis_only:
                analysis_path = output_dir / "meeting_analysis.md"
                analysis_path.write_text(summarizer.build_meeting_analysis(cleaned_transcript).strip() + "\n", encoding="utf-8-sig")
                print(f"Saved analysis: {analysis_path}")
            else:
                report_path = summarizer.summarize_to_file(cleaned_transcript, output_dir)
                print(f"Saved report: {report_path}")
                analysis_path = output_dir / "meeting_analysis.md"
                analysis_path.write_text(summarizer.build_meeting_analysis(cleaned_transcript).strip() + "\n", encoding="utf-8-sig")
                print(f"Saved analysis: {analysis_path}")

        print(f"Done. Output folder: {output_dir}")
        upload_meeting_quietly(output_dir, config)
        return 0
    except KeyboardInterrupt:
        print("\nInterrupted. Stopping recorder if needed...")
        try:
            recorder.stop()
        except AudioRecorderError:
            pass
        return 130
    except (AudioRecorderError, TranscriptionError, SummaryError) as exc:
        print(f"Error: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
