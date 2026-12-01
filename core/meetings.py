"""Meeting library, independent of any user interface.

Reads the meeting folders under the output root and derives the titles and
durations the library shows. No Tk, no message queue: the desktop UI and the
daemon both consume these helpers.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import soundfile as sf

from core.audio_optimizer import AudioOptimizationError, read_mp3_duration
from core.audio_recorder import mix_tracks_to_wav
from core.calendar_events import CalendarEvent
from core.meeting_meta import load_meeting_meta
from core.summarizer import CLEANED_TRANSCRIPT_FILENAME

logger = logging.getLogger(__name__)

MEETING_TITLE_FILENAME = "meeting_title.txt"
MEETING_TITLE_JSON = "meeting_title.json"
CAPTURE_WARNINGS_FILENAME = "capture_warnings.txt"


def read_suggested_title(output_dir: Path) -> str | None:
    """The title the model proposed, if there is one and it is usable."""

    target = output_dir / MEETING_TITLE_JSON
    if not target.is_file():
        return None
    try:
        raw = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        logger.warning("Could not read the suggested title of %s: %s", output_dir, exc)
        return None
    title = raw.get("title") if isinstance(raw, dict) else None
    if not isinstance(title, str) or not title.strip():
        return None
    return " ".join(title.split())


def write_suggested_title(output_dir: Path, title: str) -> Path:
    """Store a proposed title apart from the manual one, which always wins."""

    cleaned = " ".join(title.split())
    if not cleaned:
        raise ValueError("El titulo propuesto esta vacio.")
    target = output_dir / MEETING_TITLE_JSON
    output_dir.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(
            {"title": cleaned, "source": "llm", "at": datetime.now().isoformat(timespec="seconds")},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return target


def write_capture_warnings(output_dir: Path, warnings: list[str]) -> Path | None:
    """Keep the capture warnings next to the meeting, where they stay visible.

    A toast disappears; a meeting that recorded the system channel silent for an
    hour has to explain itself when it is opened weeks later.
    """

    if not warnings:
        (output_dir / CAPTURE_WARNINGS_FILENAME).unlink(missing_ok=True)
        return None
    target = output_dir / CAPTURE_WARNINGS_FILENAME
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(warnings).rstrip("\n") + "\n", encoding="utf-8")
    except OSError as exc:
        logger.warning("Could not save the capture warnings of %s: %s", output_dir, exc)
        return None
    return target


def read_capture_warnings(output_dir: Path) -> list[str]:
    target = output_dir / CAPTURE_WARNINGS_FILENAME
    if not target.is_file():
        return []
    try:
        text = target.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        logger.warning("Could not read the capture warnings of %s: %s", output_dir, exc)
        return []
    return [line.strip() for line in text.splitlines() if line.strip()]


@dataclass(frozen=True)
class MeetingEntry:
    """One meeting folder as the library shows it."""

    title: str
    meeting_date: datetime
    duration_seconds: float | None
    transcript_path: Path
    summary_path: Path | None
    improved_path: Path | None = None
    #: What the capture itself reported: a silent channel, a bad shutdown.
    warnings: tuple[str, ...] = ()
    #: The tags the user put on it, from `meeting.json`.
    tags: tuple[str, ...] = ()
    #: Whether the user wrote anything about it; the text is read on demand.
    has_notes: bool = False
    #: The names the user gave its voices, in no particular order.
    participants: tuple[str, ...] = ()
    #: The calendar event it belongs to, whose title names it.
    calendar_event: CalendarEvent | None = None


def format_elapsed(seconds: float) -> str:
    """Format elapsed time as an hours-aware meeting timer."""

    total_seconds = max(0, int(seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds_part = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds_part:02d}"


def format_meeting_duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    return format_elapsed(seconds)


def saved_meeting_audio(output_dir: Path) -> tuple[list[tuple[str, Path | None]], Path | None]:
    """Choose one saved file per source, preferring WAV over its MP3 replacement."""

    def find(*stems: str) -> Path | None:
        for stem in stems:
            for extension in (".wav", ".mp3"):
                path = output_dir / (stem + extension)
                if path.is_file():
                    return path
        return None

    tracks = [
        ("Yo", find("microphone_raw")),
        ("Participantes", find("system_loopback_raw", "system_raw", "system_loopback")),
    ]
    return tracks, find("meeting_audio")


def meeting_audio_duration(output_dir: Path) -> float | None:
    """Longest duration among the audio a meeting still has, or None."""

    tracks, mixed = saved_meeting_audio(output_dir)
    candidates = [mixed] if mixed is not None else [path for _label, path in tracks if path is not None]
    duration_seconds: float | None = None
    for audio_path in candidates:
        try:
            if audio_path.suffix.casefold() == ".wav":
                duration_seconds = max(duration_seconds or 0, sf.info(audio_path).duration)
            else:
                duration_seconds = max(duration_seconds or 0, read_mp3_duration(audio_path))
        except (AudioOptimizationError, OSError, RuntimeError) as exc:
            logger.warning("Could not read meeting audio duration from %s: %s", audio_path, exc)
    return duration_seconds


def remix_meeting_audio(output_dir: Path, target_sample_rate: int = 16_000) -> Path:
    """Rebuild the mixed WAV from the tracks a meeting still has.

    A capture whose streams failed to close lost its mixed file — the library
    plays only that one — while both tracks survived. This repairs the folder
    without recording again.
    """

    tracks, mixed = saved_meeting_audio(output_dir)
    if mixed is not None:
        return mixed

    microphone = dict(tracks).get("Yo")
    participants = dict(tracks).get("Participantes")
    if microphone is None and participants is None:
        raise ValueError(f"La reunion {output_dir.name} no tiene pistas de audio que mezclar.")

    return mix_tracks_to_wav(
        output_dir / "meeting_audio.wav",
        system_path=participants,
        microphone_path=microphone,
        target_sample_rate=target_sample_rate,
    )


def derive_meeting_title(markdown: str, max_length: int = 72) -> str:
    """Create a short local title from the first substantial transcript sentence."""

    transcript = markdown.split("---", maxsplit=1)[-1]
    fallback = "Reunión sin título"
    for line in transcript.splitlines():
        candidate = line.strip()
        if not candidate or candidate.startswith("#") or candidate.startswith("**"):
            continue
        candidate = re.sub(r"[*_`>#]", "", candidate)
        # The speaker label the transcript carries into its first line: the
        # library used to show "[Participante 1] Hola, Ana" as a title.
        candidate = re.sub(r"^\[[^\]]{0,40}\]\s*", "", candidate)
        candidate = re.sub(r"^(?:(?:ya|sí|si|eh|mmm|mm|bueno)[,.\s]+)+", "", candidate, flags=re.IGNORECASE)
        if not candidate:
            continue
        fallback = candidate
        for sentence in re.split(r"(?<=[.!?])\s+", candidate):
            words = re.findall(r"[^\W_]+", sentence, flags=re.UNICODE)
            if len(words) >= 4:
                candidate = sentence.strip(" \t\"'“”")
                break
        else:
            words = candidate.split()
            if len(words) < 4:
                continue
            candidate = " ".join(words[:10]).strip(" \t\"'“”")

        candidate = candidate.rstrip(" .!?")
        if len(candidate) > max_length:
            candidate = candidate[: max_length - 1].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
        return candidate[:1].upper() + candidate[1:]
    return fallback[:max_length]


def list_meetings(output_root: Path) -> list[MeetingEntry]:
    """Find transcripts and saved recordings awaiting transcription."""

    if not output_root.exists():
        return []

    entries: list[MeetingEntry] = []
    for meeting_dir in output_root.iterdir():
        if not meeting_dir.is_dir():
            continue
        transcript_path = meeting_dir / "transcript_raw.md"
        tracks, mixed_audio = saved_meeting_audio(meeting_dir)
        audio_paths = [path for _label, path in tracks if path is not None]
        if not transcript_path.is_file() and not audio_paths and mixed_audio is None:
            continue

        title = meeting_dir.name
        if transcript_path.is_file():
            try:
                title = derive_meeting_title(transcript_path.read_text(encoding="utf-8-sig"))
            except (OSError, UnicodeError) as exc:
                logger.warning("Could not read meeting transcript %s to derive its title: %s", transcript_path, exc)

        # Precedence: a name written by hand beats the calendar event, which beats
        # the model's proposal, which beats the first sentence of the transcript.
        suggested = read_suggested_title(meeting_dir)
        if suggested:
            title = suggested

        meta = load_meeting_meta(meeting_dir)
        if meta.calendar_event is not None and meta.calendar_event.title:
            title = meta.calendar_event.title

        title_path = meeting_dir / MEETING_TITLE_FILENAME
        if title_path.is_file():
            try:
                manual_title = title_path.read_text(encoding="utf-8-sig").strip()
            except (OSError, UnicodeError) as exc:
                logger.warning("Could not read manual meeting title %s: %s", title_path, exc)
            else:
                if manual_title:
                    title = manual_title
                else:
                    logger.warning("Ignoring empty manual meeting title in %s", title_path)

        try:
            meeting_date = datetime.strptime(meeting_dir.name, "%Y%m%d_%H%M%S")
        except ValueError:
            meeting_date = datetime.fromtimestamp(meeting_dir.stat().st_mtime)

        duration_seconds = meeting_audio_duration(meeting_dir)

        summary_path = meeting_dir / "meeting_report.md"
        improved_path = meeting_dir / CLEANED_TRANSCRIPT_FILENAME
        entries.append(
            MeetingEntry(
                title=title,
                meeting_date=meeting_date,
                duration_seconds=duration_seconds,
                transcript_path=transcript_path,
                summary_path=summary_path if summary_path.is_file() else None,
                improved_path=improved_path if improved_path.is_file() else None,
                warnings=tuple(read_capture_warnings(meeting_dir)),
                tags=tuple(meta.tags),
                has_notes=bool(meta.notes.strip()),
                # Two voices can be one person: a name is listed once.
                participants=tuple(dict.fromkeys((meta.participants or {}).values())),
                calendar_event=meta.calendar_event,
            )
        )

    return sorted(entries, key=lambda entry: entry.meeting_date, reverse=True)
