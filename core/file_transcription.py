"""Transcribe one loose audio or video file, independent of any interface.

The meeting pipeline in :mod:`core.meeting_session` owns two tracks and a whole
folder. This module covers the other use case: a single file the user drags in,
transcribed with the same engine and written as ``txt``, ``srt``, ``vtt`` or
``json``. It reuses the legacy CLI's timestamp formatting so a ``.srt`` from
either path looks the same.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from core.transcriber import (
    FasterWhisperTranscriber,
    TranscriptionConfig,
    TranscriptionError,
    _ffmpeg_executable,
)

VIDEO_FORMATS = frozenset({".mp4", ".mov", ".m4v", ".avi", ".mkv", ".flv", ".wmv", ".webm", ".3gp"})
AUDIO_FORMATS = frozenset({".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".wma", ".aac", ".alac"})
SUPPORTED_FORMATS = VIDEO_FORMATS | AUDIO_FORMATS

OUTPUT_FORMATS = ("txt", "srt", "vtt", "json")

#: The engine resamples to what the model expects; 16 kHz mono is what
#: faster-whisper reads anyway, so nothing is lost by converting up front.
TARGET_SAMPLE_RATE = 16_000


class FileTranscriptionError(RuntimeError):
    """Raised when a single file cannot be transcribed."""


@dataclass(frozen=True)
class FileTranscriptionResult:
    source: Path
    output_path: Path
    output_format: str
    text: str
    segments: tuple[dict[str, Any], ...]


def is_supported(path: Path) -> bool:
    return path.suffix.casefold() in SUPPORTED_FORMATS


def is_video(path: Path) -> bool:
    return path.suffix.casefold() in VIDEO_FORMATS


def format_timestamp(seconds: float, always_include_hours: bool = False, decimal_marker: str = ".") -> str:
    """Convert seconds to a subtitle timestamp, as the legacy CLI writes them."""

    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    milliseconds = int((seconds % 1) * 1000)
    whole_seconds = int(seconds % 60)
    if always_include_hours or hours > 0:
        return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d}{decimal_marker}{milliseconds:03d}"
    return f"{minutes:02d}:{whole_seconds:02d}{decimal_marker}{milliseconds:03d}"


def srt_text(segments: tuple[dict[str, Any], ...]) -> str:
    blocks: list[str] = []
    for number, segment in enumerate(segments, start=1):
        start = format_timestamp(float(segment["start"]), always_include_hours=True, decimal_marker=",")
        end = format_timestamp(float(segment["end"]), always_include_hours=True, decimal_marker=",")
        blocks.append(f"{number}\n{start} --> {end}\n{str(segment['text']).strip()}\n")
    return "\n".join(blocks)


def vtt_text(segments: tuple[dict[str, Any], ...]) -> str:
    blocks = ["WEBVTT\n"]
    for segment in segments:
        start = format_timestamp(float(segment["start"]))
        end = format_timestamp(float(segment["end"]))
        blocks.append(f"{start} --> {end}\n{str(segment['text']).strip()}\n")
    return "\n".join(blocks)


def json_text(source: Path, language: str, text: str, segments: tuple[dict[str, Any], ...]) -> str:
    payload = {
        "source": source.name,
        "language": language,
        "text": text,
        "segments": [
            {
                "start": round(float(segment["start"]), 3),
                "end": round(float(segment["end"]), 3),
                "text": str(segment["text"]).strip(),
            }
            for segment in segments
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def output_path_for(source: Path, output_dir: Path, output_format: str) -> Path:
    """`<stem>_transcription.<ext>`, the same naming the legacy CLI uses."""

    return output_dir / f"{source.stem}_transcription.{output_format}"


def extract_audio(source: Path, target: Path) -> None:
    """Extract a mono 16 kHz WAV from a video file with FFmpeg."""

    executable = _ffmpeg_executable()
    if executable is None:
        raise FileTranscriptionError(
            "Para transcribir video hace falta FFmpeg con libmp3lame. Instálalo y vuelve a intentarlo."
        )
    completed = subprocess.run(
        [
            executable,
            "-y",
            "-i",
            str(source),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(TARGET_SAMPLE_RATE),
            "-c:a",
            "pcm_s16le",
            str(target),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode != 0 or not target.is_file():
        detail = (completed.stderr or "").strip().splitlines()[-1] if completed.stderr else "sin detalle"
        raise FileTranscriptionError(f"No se pudo extraer el audio de {source.name}: {detail}")


def transcribe_file(
    source: Path,
    output_dir: Path | None = None,
    output_format: str = "txt",
    config: TranscriptionConfig | None = None,
    on_progress: Callable[[float, float], None] | None = None,
    transcriber: Any | None = None,
) -> FileTranscriptionResult:
    """Transcribe ``source`` and write one output file.

    The transcriber's own intermediate files go to a temporary directory, so the
    destination only receives the format the caller asked for. ``transcriber``
    exists so tests can avoid loading a model.
    """

    if output_format not in OUTPUT_FORMATS:
        raise FileTranscriptionError(
            f"Formato de salida desconocido: {output_format!r}. Se admiten {', '.join(OUTPUT_FORMATS)}."
        )
    if not source.is_file():
        raise FileTranscriptionError(f"No existe el archivo {source}.")
    if not is_supported(source):
        supported = ", ".join(sorted(SUPPORTED_FORMATS))
        raise FileTranscriptionError(
            f"Formato no compatible: {source.suffix or 'sin extensión'}. Se admiten: {supported}."
        )

    destination = output_dir if output_dir is not None else source.parent
    destination.mkdir(parents=True, exist_ok=True)
    engine = transcriber or FasterWhisperTranscriber(config or TranscriptionConfig())
    engine.on_progress = on_progress

    with tempfile.TemporaryDirectory(prefix="quique-file-") as temporary:
        working = Path(temporary)
        audio_path = source
        if is_video(source):
            audio_path = working / "audio.wav"
            extract_audio(source, audio_path)
        try:
            result = engine.transcribe(audio_path, working / "out")
        except TranscriptionError as exc:
            raise FileTranscriptionError(str(exc)) from exc

    language = (config.language if config is not None else "") or ""
    segments = tuple(result.segments)
    target = output_path_for(source, destination, output_format)
    if output_format == "txt":
        body = result.text.strip() + "\n"
    elif output_format == "srt":
        body = srt_text(segments)
    elif output_format == "vtt":
        body = vtt_text(segments)
    else:
        body = json_text(source, language, result.text, segments)
    target.write_text(body, encoding="utf-8")

    return FileTranscriptionResult(
        source=source,
        output_path=target,
        output_format=output_format,
        text=result.text,
        segments=segments,
    )
