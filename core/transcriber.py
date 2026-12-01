"""Local transcription with faster-whisper and optional WhisperX diarization."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
import difflib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from typing import Any


def _add_nvidia_dll_directories() -> None:
    """Expose pip-installed NVIDIA CUDA libraries (cuBLAS, cuDNN) to ctranslate2 on Windows.

    ctranslate2 delay-loads cublas64_12.dll at first GPU inference and does not
    search the ``nvidia`` pip packages by itself, so without this the first CUDA
    transcription fails with "Library cublas64_12.dll is not found".
    """

    if sys.platform != "win32":
        return
    try:
        purelib = Path(sysconfig.get_paths()["purelib"])
    except (KeyError, OSError):
        return
    for bin_dir in sorted(purelib.glob("nvidia/*/bin")):
        try:
            os.add_dll_directory(str(bin_dir))
        except OSError:
            continue


_add_nvidia_dll_directories()

from faster_whisper import WhisperModel

from core.audio_optimizer import AudioOptimizationError, read_mp3_duration
from core.participants import write_segments_json

# Transcripts are opened on Windows by double-click (Notepad, Word, editors that
# default to the ANSI code page). A UTF-8 BOM makes those apps detect UTF-8 so
# Spanish accents (á, é, ñ, ¿, ¡) are not shown as mojibake like "Ã¡".
OUTPUT_ENCODING = "utf-8-sig"

# Whisper follows the style of its prompt. Without one it sometimes drops
# accents and inverted punctuation in Spanish; a short accented prompt fixes it.
DEFAULT_SPANISH_PROMPT = (
    "Reunión en español. Transcripción con tildes y signos: ¿qué?, ¡sí!, información, también."
)

# Chunk size for long recordings: small enough that the decoder cannot drift into
# repetition loops, large enough to keep the sentence context useful.
CHUNK_MAX_SECONDS = 20 * 60


class TranscriptionError(RuntimeError):
    """Raised when local transcription fails."""


@dataclass(frozen=True)
class TranscriptionConfig:
    model_size: str = "large-v3"
    device: str = "cuda"
    compute_type: str = "float16"
    language: str = "es"
    allow_cpu_fallback: bool = True
    initial_prompt: str | None = None
    use_whisperx: bool = False
    diarize: bool = False
    hf_token: str | None = None
    min_speakers: int | None = None
    max_speakers: int | None = None


@dataclass(frozen=True)
class TranscriptionResult:
    text_path: Path
    markdown_path: Path
    segment_path: Path
    text: str
    # Normalized ``{"start", "end", "text"}`` dicts, so a caller can write
    # subtitles or JSON without re-parsing the Markdown segment file. A segment
    # with a voice also carries ``speaker`` and the ``speaker_id`` it was heard as.
    segments: tuple[dict[str, Any], ...] = ()


class FasterWhisperTranscriber:
    """Transcribe meeting audio locally with faster-whisper and optional WhisperX diarization."""

    def __init__(self, config: TranscriptionConfig) -> None:
        self.config = config
        # Optional callback invoked as on_progress(processed_seconds, total_seconds)
        # while faster-whisper consumes segments, so callers can show progress.
        self.on_progress: Callable[[float, float], None] | None = None

    def transcribe(self, audio_path: Path, output_dir: Path) -> TranscriptionResult:
        """Transcribe a WAV file and save text, Markdown, and timestamped segments."""

        if not audio_path.exists():
            raise TranscriptionError(f"Audio file does not exist: {audio_path}")

        if self.config.use_whisperx or self.config.diarize:
            return self._transcribe_with_whisperx(audio_path, output_dir)
        return self._transcribe_faster(audio_path, output_dir)

    def transcribe_tracks(
        self,
        tracks: list[tuple[str, Path | None]],
        output_dir: Path,
        fallback_audio: Path | None = None,
    ) -> TranscriptionResult:
        """Transcribe each speaker track separately and merge them by time.

        The recorder keeps the microphone (the local user) and the system audio
        (remote participants) as separate WAVs. When diarization is enabled,
        WhisperX identifies speakers in the system track while the microphone
        remains labeled as the local user.
        """

        usable = [(label, path) for label, path in tracks if path is not None and _has_audio(path)]
        if self.config.diarize and usable:
            return self._transcribe_tracks_with_diarization(usable, output_dir, fallback_audio)
        if self.config.use_whisperx or not usable:
            if fallback_audio is None:
                raise TranscriptionError("No audio tracks available to transcribe.")
            return self.transcribe(fallback_audio, output_dir)

        output_dir.mkdir(parents=True, exist_ok=True)
        model = self._load_model()
        merged: list[dict[str, Any]] = []
        language = self.config.language
        for label, path in usable:
            model, segments, info = self._run_model(model, path)
            language = getattr(info, "language", language) or language
            for segment in segments:
                text = _get_segment_text(segment)
                if not text:
                    continue
                merged.append(
                    {
                        "start": float(_get_value(segment, "start", 0.0)),
                        "end": float(_get_value(segment, "end", 0.0)),
                        "text": text,
                        "speaker": label,
                    }
                )

        merged.sort(key=lambda item: (item["start"], item["end"]))
        merged = _drop_echo_segments(merged)
        audio_path = fallback_audio or usable[0][1]
        return self._write_outputs(output_dir, merged, audio_path, language)

    def _transcribe_tracks_with_diarization(
        self,
        tracks: list[tuple[str, Path]],
        output_dir: Path,
        fallback_audio: Path | None,
    ) -> TranscriptionResult:
        participant_track = next(
            ((label, path) for label, path in tracks if label.lower() == "participantes"),
            None,
        )
        if participant_track is None:
            if fallback_audio is None:
                raise TranscriptionError("No participant audio track available for diarization.")
            return self.transcribe(fallback_audio, output_dir)
        if not (self.config.hf_token or os.getenv("HF_TOKEN")):
            raise TranscriptionError(
                "HF_TOKEN is required for WhisperX diarization. Add a Hugging Face token with access "
                "to the pyannote/speaker-diarization-3.1 model to your .env file."
            )

        output_dir.mkdir(parents=True, exist_ok=True)
        model = self._load_model()
        merged: list[dict[str, Any]] = []
        language = self.config.language
        for label, path in tracks:
            if path == participant_track[1]:
                continue
            model, segments, info = self._run_model(model, path)
            language = getattr(info, "language", language) or language
            merged.extend(_label_segments(segments, label))
        del model

        remote_segments, remote_language = self._transcribe_whisperx_segments(participant_track[1])
        language = remote_language or language
        merged.extend(_label_diarized_participants(remote_segments))
        merged.sort(key=lambda item: (item["start"], item["end"]))
        merged = _drop_echo_segments(merged)
        audio_path = fallback_audio or participant_track[1]
        return self._write_outputs(output_dir, merged, audio_path, language)

    def _transcribe_faster(self, audio_path: Path, output_dir: Path) -> TranscriptionResult:
        output_dir.mkdir(parents=True, exist_ok=True)
        model = self._load_model()
        _, segments, info = self._run_model(model, audio_path)
        return self._write_outputs(output_dir, segments, audio_path, info.language)

    def _transcribe_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "language": self.config.language,
            "task": "transcribe",
            "vad_filter": True,
        }
        prompt = self._effective_prompt()
        if prompt:
            kwargs["initial_prompt"] = prompt
        return kwargs

    def _effective_prompt(self) -> str | None:
        if self.config.initial_prompt:
            return self.config.initial_prompt
        if (self.config.language or "").lower().startswith("es"):
            return DEFAULT_SPANISH_PROMPT
        return None

    def _run_model(self, model: WhisperModel, audio_path: Path) -> tuple[WhisperModel, list[Any], Any]:
        """Transcribe one file, splitting long audio into independent chunks.

        Whisper decodes with the previous text as context, and on a two-hour
        track that context can lock the decoder into repetition loops ("No, no,
        no" for a minute). Cutting the audio into chunks resets that state; the
        same stretch transcribed as a short file comes out clean.
        """

        duration = _audio_duration(audio_path, [])
        if duration is None or duration <= CHUNK_MAX_SECONDS or _ffmpeg_executable() is None:
            return self._run_model_once(model, audio_path)
        return self._run_model_in_chunks(model, audio_path, duration)

    def _run_model_once(
        self,
        model: WhisperModel,
        audio_path: Path,
        *,
        progress_offset: float = 0.0,
        progress_total: float | None = None,
    ) -> tuple[WhisperModel, list[Any], Any]:
        transcribe_kwargs = self._transcribe_kwargs()
        try:
            segments, info = model.transcribe(str(audio_path), **transcribe_kwargs)
            return model, self._consume_segments(segments, info, progress_offset, progress_total), info
        except (RuntimeError, ValueError, OSError) as exc:
            # CUDA libraries (for example cublas64_12.dll) can fail lazily on the
            # first real inference rather than when the model is constructed, so
            # the CPU fallback has to be applied here as well.
            if not self.config.allow_cpu_fallback or self.config.device == "cpu":
                raise TranscriptionError(f"Transcription failed: {exc}") from exc
            print(f"CUDA transcription failed: {exc}")
            print("Retrying on CPU with int8 compute.")
            model = WhisperModel(self.config.model_size, device="cpu", compute_type="int8")
            try:
                segments, info = model.transcribe(str(audio_path), **transcribe_kwargs)
                return (
                    model,
                    self._consume_segments(segments, info, progress_offset, progress_total),
                    info,
                )
            except (RuntimeError, ValueError, OSError) as retry_exc:
                raise TranscriptionError(f"Transcription failed on CPU as well: {retry_exc}") from retry_exc

    def _run_model_in_chunks(
        self, model: WhisperModel, audio_path: Path, duration: float
    ) -> tuple[WhisperModel, list[Any], Any]:
        merged: list[dict[str, Any]] = []
        info: Any = None
        with tempfile.TemporaryDirectory(prefix="transcriptor-chunks-") as temporary_dir:
            for start, end in _chunk_ranges(duration, CHUNK_MAX_SECONDS):
                chunk_path = Path(temporary_dir) / f"chunk_{int(start):07d}.wav"
                _extract_wav_chunk(audio_path, chunk_path, start, end)
                model, chunk_segments, info = self._run_model_once(
                    model,
                    chunk_path,
                    progress_offset=start,
                    progress_total=duration,
                )
                for segment in chunk_segments:
                    text = _get_segment_text(segment)
                    if not text:
                        continue
                    merged.append(
                        {
                            "start": float(_get_value(segment, "start", 0.0)) + start,
                            "end": float(_get_value(segment, "end", 0.0)) + start,
                            "text": text,
                        }
                    )
        return model, merged, info

    def _consume_segments(
        self,
        segments: Any,
        info: Any,
        progress_offset: float = 0.0,
        progress_total: float | None = None,
    ) -> list[Any]:
        if self.on_progress is None:
            return list(segments)
        total = float(progress_total if progress_total is not None else getattr(info, "duration", 0.0) or 0.0)
        collected: list[Any] = []
        for segment in segments:
            collected.append(segment)
            if total > 0:
                end = progress_offset + float(getattr(segment, "end", 0.0) or 0.0)
                self.on_progress(min(end, total), total)
        return collected

    def _write_outputs(
        self,
        output_dir: Path,
        segments: list[Any],
        audio_path: Path,
        language: str,
    ) -> TranscriptionResult:
        lines: list[str] = []
        for segment in segments:
            text = _get_segment_text(segment)
            if not text:
                continue
            speaker = _get_segment_speaker(segment)
            lines.append(f"[{speaker}] {text}" if speaker else text)
        text = "\n".join(lines)

        text_path = output_dir / "transcript_raw.txt"
        markdown_path = output_dir / "transcript_raw.md"
        segment_path = output_dir / "transcript_segments.md"

        text_path.write_text(text + "\n", encoding=OUTPUT_ENCODING)
        recorded_at = _recording_start(output_dir, audio_path)
        duration = _audio_duration(audio_path, segments)
        markdown_path.write_text(
            self._format_markdown(text, audio_path, language, recorded_at, duration),
            encoding=OUTPUT_ENCODING,
        )
        segment_path.write_text(self._format_segments(segments), encoding=OUTPUT_ENCODING)

        normalized: list[dict[str, Any]] = []
        for segment in segments:
            text_value = _get_segment_text(segment)
            if not text_value:
                continue
            row: dict[str, Any] = {
                "start": float(_get_value(segment, "start", 0.0) or 0.0),
                "end": float(_get_value(segment, "end", 0.0) or 0.0),
                "text": text_value,
            }
            speaker = _get_segment_speaker(segment)
            if speaker:
                row["speaker"] = speaker
                row["speaker_id"] = str(_get_value(segment, "speaker_id") or speaker)
            normalized.append(row)
        write_segments_json(output_dir, normalized)

        return TranscriptionResult(
            text_path=text_path,
            markdown_path=markdown_path,
            segment_path=segment_path,
            text=text,
            segments=tuple(normalized),
        )

    def _transcribe_with_whisperx(self, audio_path: Path, output_dir: Path) -> TranscriptionResult:
        output_dir.mkdir(parents=True, exist_ok=True)
        segments, language = self._transcribe_whisperx_segments(audio_path)
        return self._write_outputs(output_dir, segments, audio_path, language)

    def _transcribe_whisperx_segments(self, audio_path: Path) -> tuple[list[Any], str]:
        try:
            import whisperx
        except ImportError as exc:  # pragma: no cover - optional dependency path
            raise TranscriptionError(
                "WhisperX is not installed. Install it with `pip install whisperx` and configure HF_TOKEN for diarization."
            ) from exc

        token = self.config.hf_token or os.getenv("HF_TOKEN")
        if self.config.diarize and not token:
            raise TranscriptionError(
                "HF_TOKEN is required for WhisperX diarization. Add a Hugging Face token with access "
                "to the pyannote diarization models to your .env file."
            )
        audio = whisperx.load_audio(str(audio_path))
        try:
            return self._run_whisperx_pipeline(whisperx, audio, token, self.config.device, self.config.compute_type)
        except (RuntimeError, ValueError, OSError, AttributeError) as exc:
            if not (
                self.config.allow_cpu_fallback
                and self.config.device != "cpu"
                and _looks_like_cuda_runtime_error(exc)
            ):
                raise TranscriptionError(f"WhisperX transcription failed: {exc}") from exc
            print(f"WhisperX CUDA transcription failed: {exc}")
            print("Retrying WhisperX on CPU with int8 compute.")
            try:
                return self._run_whisperx_pipeline(whisperx, audio, token, "cpu", "int8")
            except (RuntimeError, ValueError, OSError, AttributeError) as retry_exc:
                raise TranscriptionError(
                    f"WhisperX transcription failed on CPU as well: {retry_exc}"
                ) from retry_exc

    def _run_whisperx_pipeline(
        self,
        whisperx: Any,
        audio: Any,
        token: str | None,
        device: str,
        compute_type: str,
    ) -> tuple[list[Any], str]:
        model = whisperx.load_model(
            self.config.model_size,
            device=device,
            compute_type=compute_type,
        )
        result = model.transcribe(
            audio,
            batch_size=8,
            language=self.config.language,
            task="transcribe",
        )
        segments = result["segments"]

        if self.config.diarize:
            from whisperx.diarize import DiarizationPipeline

            diarize_model = DiarizationPipeline(
                model_name="pyannote/speaker-diarization-3.1",
                token=token,
                device=device,
            )
            diarize_segments = diarize_model(
                audio,
                min_speakers=self.config.min_speakers,
                max_speakers=self.config.max_speakers,
            )
            align_model, align_metadata = whisperx.load_align_model(
                language_code=self.config.language,
                device=device,
            )
            aligned = whisperx.align(
                segments,
                align_model,
                align_metadata,
                audio,
                device=device,
                return_char_alignments=False,
            )
            result = whisperx.assign_word_speakers(diarize_segments, aligned)
            segments = result["segments"]

        return segments, result.get("language", self.config.language)

    def _load_model(self) -> WhisperModel:
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        try:
            return WhisperModel(
                self.config.model_size,
                device=self.config.device,
                compute_type=self.config.compute_type,
            )
        except (RuntimeError, ValueError, OSError) as exc:
            if not self.config.allow_cpu_fallback or self.config.device == "cpu":
                raise TranscriptionError(f"Could not load Whisper model on {self.config.device}: {exc}") from exc
            print(f"Could not load CUDA Whisper model: {exc}")
            print("Falling back to CPU with int8 compute.")
            return WhisperModel(self.config.model_size, device="cpu", compute_type="int8")

    @staticmethod
    def _format_markdown(
        text: str,
        audio_path: Path,
        language: str,
        recorded_at: datetime | None = None,
        duration_seconds: float | None = None,
    ) -> str:
        details = ""
        if recorded_at is not None:
            details += f"**Date:** `{recorded_at:%Y-%m-%d}`  \n**Time:** `{recorded_at:%H:%M:%S}`  \n"
        if duration_seconds is not None:
            details += f"**Duration:** `{_format_timestamp(duration_seconds)}`  \n"
        return f"""# Raw Meeting Transcript

{details}**Audio:** `{audio_path.name}`
**Detected language:** `{language}`

---

{text}
"""

    @staticmethod
    def _format_segments(segments: list[object] | list[dict[str, Any]]) -> str:
        lines = ["# Timestamped Transcript", ""]
        for segment in segments:
            start = float(_get_value(segment, "start", 0.0))
            end = float(_get_value(segment, "end", 0.0))
            text = _get_segment_text(segment)
            speaker = _get_segment_speaker(segment)
            if text:
                label = f" **[{speaker}]**" if speaker else ""
                lines.append(f"**{_format_timestamp(start)} - {_format_timestamp(end)}**{label} {text}")
                lines.append("")
        return "\n".join(lines)


def _get_value(segment: Any, key: str, default: Any = None) -> Any:
    if isinstance(segment, dict):
        return segment.get(key, default)
    return getattr(segment, key, default)


def _get_segment_text(segment: Any) -> str:
    return str(_get_value(segment, "text", "") or "").strip()


def _get_segment_speaker(segment: Any) -> str | None:
    speaker = _get_value(segment, "speaker")
    return str(speaker) if speaker else None


def _label_segments(segments: list[Any], label: str) -> list[dict[str, Any]]:
    labeled = []
    for segment in segments:
        text = _get_segment_text(segment)
        if text:
            labeled.append(
                {
                    "start": float(_get_value(segment, "start", 0.0)),
                    "end": float(_get_value(segment, "end", 0.0)),
                    "text": text,
                    "speaker": label,
                }
            )
    return labeled


def _label_diarized_participants(segments: list[Any]) -> list[dict[str, Any]]:
    speakers: dict[str, str] = {}
    labeled = []
    for segment in sorted(segments, key=lambda item: float(_get_value(item, "start", 0.0))):
        text = _get_segment_text(segment)
        if not text:
            continue
        raw_speaker = _get_segment_speaker(segment)
        speaker = raw_speaker
        if speaker:
            if speaker not in speakers:
                speakers[speaker] = f"Participante {len(speakers) + 1}"
            speaker = speakers[speaker]
        labeled.append(
            {
                "start": float(_get_value(segment, "start", 0.0)),
                "end": float(_get_value(segment, "end", 0.0)),
                "text": text,
                "speaker": speaker or "Participante",
                # pyannote's own label: what a rename is keyed by, see core.participants.
                "speaker_id": raw_speaker or "Participante",
            }
        )
    return labeled


def _has_audio(path: Path) -> bool:
    """Return True when a WAV exists and holds more than its 44-byte header."""

    try:
        return path.exists() and path.stat().st_size > 44
    except OSError:
        return False


def _recording_start(output_dir: Path, audio_path: Path) -> datetime | None:
    """Recording start time from the meeting folder name, else the audio file's timestamp."""

    try:
        return datetime.strptime(output_dir.name, "%Y%m%d_%H%M%S")
    except ValueError:
        pass
    try:
        return datetime.fromtimestamp(audio_path.stat().st_mtime)
    except OSError:
        return None


def _audio_duration(audio_path: Path, segments: list[Any]) -> float | None:
    """Audio length in seconds, falling back to the end of the last transcribed segment."""

    try:
        return read_mp3_duration(audio_path)
    except AudioOptimizationError:
        pass
    ends = [float(_get_value(segment, "end", 0.0) or 0.0) for segment in segments]
    return max(ends) if ends and max(ends) > 0 else None


def _ffmpeg_executable() -> str | None:
    """Return the ffmpeg path, or ``None`` when the tool is not installed."""

    return shutil.which("ffmpeg")


def _chunk_ranges(duration_seconds: float, chunk_seconds: float) -> list[tuple[float, float]]:
    """Split a duration into consecutive ``(start, end)`` windows."""

    if chunk_seconds <= 0 or duration_seconds <= chunk_seconds:
        return [(0.0, max(duration_seconds, 0.0))]
    ranges: list[tuple[float, float]] = []
    start = 0.0
    while start < duration_seconds - 0.5:
        ranges.append((start, min(start + chunk_seconds, duration_seconds)))
        start += chunk_seconds
    return ranges


def _extract_wav_chunk(source: Path, target: Path, start: float, end: float) -> None:
    """Cut ``start``-``end`` seconds out of ``source`` into a PCM WAV."""

    executable = _ffmpeg_executable()
    if executable is None:
        raise TranscriptionError("FFmpeg is required to split long recordings into chunks.")
    command = [
        executable,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-ss",
        f"{start:.3f}",
        "-to",
        f"{end:.3f}",
        "-i",
        str(source),
        "-acodec",
        "pcm_s16le",
        str(target),
    ]
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        raise TranscriptionError(
            f"Could not split {source.name} at {start:.0f}-{end:.0f} s: {str(detail)[:200]}"
        ) from exc


def _looks_like_cuda_runtime_error(exc: BaseException) -> bool:
    text = str(exc).casefold()
    return (
        "torch not compiled with cuda enabled" in text
        or "cuda" in text and "not available" in text
        or "cublas" in text
        or "cudnn" in text
        or "cuda error" in text
    )


def _normalize_for_compare(text: str) -> str:
    return re.sub(r"[^\w\s]", "", text.lower()).strip()


def _drop_echo_segments(segments: list[dict[str, Any]], similarity: float = 0.6) -> list[dict[str, Any]]:
    """Drop microphone segments that are just the speakers' audio leaking in.

    Without headphones the microphone also picks up the remote participants, so
    the same sentence appears twice: once as "Participantes" and once as "Yo".
    A "Yo" segment overlapping a remote one with very similar text is an echo.
    """

    remote = [segment for segment in segments if segment.get("speaker") != "Yo"]
    kept: list[dict[str, Any]] = []
    for segment in segments:
        if segment.get("speaker") == "Yo":
            mine = _normalize_for_compare(segment["text"])
            is_echo = False
            for other in remote:
                overlaps = other["start"] < segment["end"] and segment["start"] < other["end"]
                if not overlaps:
                    continue
                ratio = difflib.SequenceMatcher(None, mine, _normalize_for_compare(other["text"])).ratio()
                if ratio >= similarity:
                    is_echo = True
                    break
            if is_echo:
                continue
        kept.append(segment)
    return kept


def _format_timestamp(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"
