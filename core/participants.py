"""The names of the people in a meeting.

The transcriber labels voices as it hears them: "Yo" for the microphone,
"Participante 1", "Participante 2"… for the voices pyannote separates in the
meeting audio. Only a person knows that "Participante 2" is Camila.

Three pieces make the rename stable:

- ``transcript_segments.json`` keeps every segment with the label it was
  transcribed with (``speaker_id``: the raw pyannote ``SPEAKER_00``, or the track
  label). It is written once and never relabelled, so it is the fixed point every
  rename starts from.
- ``meeting.json`` keeps the map ``speaker_id → name``.
- The transcripts are relabelled **line by line** from the segments, not with a
  search and replace: two voices can share a name and later be told apart again.

A meeting transcribed before the JSON existed gets it on its first rename, derived
from ``transcript_segments.md`` (or the raw transcript): the labels it has at that
moment become its ids.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.meeting_meta import load_meeting_meta, save_meeting_meta

logger = logging.getLogger(__name__)

SEGMENTS_JSON_FILENAME = "transcript_segments.json"
SEGMENTS_MARKDOWN_FILENAME = "transcript_segments.md"
RAW_MARKDOWN_FILENAME = "transcript_raw.md"
RAW_TEXT_FILENAME = "transcript_raw.txt"
CLEANED_FILENAME = "transcript_cleaned.md"
#: Report and analysis: written by a model from the transcript as it was.
SUMMARY_DOCUMENTS = (("report", "meeting_report.md"), ("analysis", "meeting_analysis.md"))

SEGMENTS_JSON_VERSION = 1
#: The index and the registry read labels of up to 60 characters.
MAX_NAME_LENGTH = 60
TRANSCRIPT_ENCODING = "utf-8-sig"

#: `**00:01:02 - 00:01:05** **[Yo]** texto`, as `core.transcriber` writes it.
TIMED_LINE = re.compile(
    r"^\*\*(?P<start>\d{1,2}:\d{2}:\d{2})\s*-\s*(?P<end>\d{1,2}:\d{2}:\d{2})\*\*\s*"
    r"(?:\*\*\[(?P<speaker>[^\]\n]{1,60})\]\*\*)?\s*(?P<text>.*)$"
)
#: `[Yo] texto`, the shape of `transcript_raw.md` and `transcript_raw.txt`.
PLAIN_LINE = re.compile(r"^\[(?P<speaker>[^\]\n]{1,60})\]\s*(?P<text>.*)$")
#: Characters that would break the `[label]` the transcripts are parsed by.
FORBIDDEN_NAME_CHARACTERS = re.compile(r"[\[\]*\n\r`]")


class ParticipantsError(ValueError):
    """Raised when a meeting has no speakers to name, or a name is not usable."""


@dataclass(frozen=True)
class Speaker:
    """One voice of the meeting, with what the user called it."""

    id: str
    #: The label the transcriber gave it: "Participante 1", "Yo".
    label: str
    #: The name the user gave it, or "" while it has none.
    name: str
    segments: int
    #: Speaking time; None when the transcript carries no timing.
    seconds: float | None

    @property
    def display(self) -> str:
        return self.name or self.label

    def to_payload(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "name": self.name,
            "segments": self.segments,
            "seconds": None if self.seconds is None else round(self.seconds, 1),
        }


def _parse_timestamp(value: str) -> float:
    hours, minutes, seconds = (int(part) for part in value.split(":"))
    return float(hours * 3600 + minutes * 60 + seconds)


def write_segments_json(output_dir: Path, segments: Iterable[dict[str, Any]]) -> Path:
    """Store the segments with the label each one was transcribed with."""

    rows: list[dict[str, Any]] = []
    for segment in segments:
        text = str(segment.get("text") or "").strip()
        if not text:
            continue
        speaker = segment.get("speaker") or None
        speaker_id = segment.get("speaker_id") or speaker
        rows.append(
            {
                "start": round(float(segment.get("start") or 0.0), 3),
                "end": round(float(segment.get("end") or 0.0), 3),
                "text": text,
                "speaker": speaker,
                "speaker_id": speaker_id,
            }
        )
    target = output_dir / SEGMENTS_JSON_FILENAME
    _write_atomic(
        target,
        json.dumps({"version": SEGMENTS_JSON_VERSION, "segments": rows}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    return target


def _read_segments_json(output_dir: Path) -> list[dict[str, Any]] | None:
    target = output_dir / SEGMENTS_JSON_FILENAME
    if not target.is_file():
        return None
    try:
        raw = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        logger.warning("Could not read %s: %s", target, exc)
        return None
    rows = raw.get("segments") if isinstance(raw, dict) else None
    if not isinstance(rows, list):
        return None
    segments: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("text"), str):
            continue
        speaker = row.get("speaker") if isinstance(row.get("speaker"), str) else None
        speaker_id = row.get("speaker_id") if isinstance(row.get("speaker_id"), str) else speaker
        segments.append(
            {
                "start": _as_float(row.get("start")),
                "end": _as_float(row.get("end")),
                "text": row["text"],
                "speaker": speaker,
                "speaker_id": speaker_id,
            }
        )
    return segments


def _as_float(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) else None


def _derive_segments(output_dir: Path) -> list[dict[str, Any]] | None:
    """Segments for a meeting transcribed before the JSON existed."""

    timed = output_dir / SEGMENTS_MARKDOWN_FILENAME
    if timed.is_file():
        segments: list[dict[str, Any]] = []
        for line in timed.read_text(encoding=TRANSCRIPT_ENCODING).splitlines():
            match = TIMED_LINE.match(line.strip())
            if not match or not match.group("text").strip():
                continue
            speaker = (match.group("speaker") or "").strip() or None
            segments.append(
                {
                    "start": _parse_timestamp(match.group("start")),
                    "end": _parse_timestamp(match.group("end")),
                    "text": match.group("text").strip(),
                    "speaker": speaker,
                    "speaker_id": speaker,
                }
            )
        if segments:
            return segments

    raw = output_dir / RAW_MARKDOWN_FILENAME
    if raw.is_file():
        segments = []
        for line in raw.read_text(encoding=TRANSCRIPT_ENCODING).splitlines():
            match = PLAIN_LINE.match(line.strip())
            if not match or not match.group("text").strip():
                continue
            speaker = match.group("speaker").strip()
            segments.append(
                {"start": None, "end": None, "text": match.group("text").strip(), "speaker": speaker, "speaker_id": speaker}
            )
        if segments:
            return segments
    return None


def load_segments(output_dir: Path) -> list[dict[str, Any]] | None:
    """The segments of a meeting, from the JSON or derived from its transcripts."""

    return _read_segments_json(output_dir) or _derive_segments(output_dir)


def list_speakers(output_dir: Path, segments: list[dict[str, Any]] | None = None) -> list[Speaker]:
    """Every voice of the meeting, in the order it first spoke."""

    if segments is None:
        segments = load_segments(output_dir) or []
    names = load_meeting_meta(output_dir).participants or {}
    order: list[str] = []
    labels: dict[str, str] = {}
    counts: dict[str, int] = {}
    seconds: dict[str, float | None] = {}
    for segment in segments:
        speaker_id = segment.get("speaker_id")
        if not speaker_id:
            continue
        if speaker_id not in labels:
            order.append(speaker_id)
            labels[speaker_id] = segment.get("speaker") or speaker_id
            counts[speaker_id] = 0
            seconds[speaker_id] = 0.0
        counts[speaker_id] += 1
        start, end = segment.get("start"), segment.get("end")
        current = seconds[speaker_id]
        if current is None or start is None or end is None:
            seconds[speaker_id] = None
        else:
            seconds[speaker_id] = current + max(0.0, end - start)
    return [
        Speaker(
            id=speaker_id,
            label=labels[speaker_id],
            name=names.get(speaker_id, ""),
            segments=counts[speaker_id],
            seconds=seconds[speaker_id],
        )
        for speaker_id in order
    ]


def normalize_name(value: object) -> str:
    """A participant name as it will be written into the transcripts."""

    if not isinstance(value, str):
        raise ParticipantsError("El nombre de un participante tiene que ser texto.")
    name = re.sub(r"\s+", " ", value).strip()
    if FORBIDDEN_NAME_CHARACTERS.search(name):
        raise ParticipantsError(f"El nombre no puede llevar corchetes, asteriscos ni comillas invertidas: {name[:40]}")
    if len(name) > MAX_NAME_LENGTH:
        raise ParticipantsError(f"El nombre es demasiado largo (máximo {MAX_NAME_LENGTH} caracteres): {name[:40]}…")
    return name


def stale_documents(output_dir: Path) -> list[str]:
    """Report and analysis written before the last rename, still with the old names."""

    if load_meeting_meta(output_dir).participants is None:
        return []
    transcript = output_dir / RAW_MARKDOWN_FILENAME
    if not transcript.is_file():
        return []
    renamed_at = transcript.stat().st_mtime
    return [
        kind
        for kind, filename in SUMMARY_DOCUMENTS
        if (output_dir / filename).is_file() and (output_dir / filename).stat().st_mtime < renamed_at
    ]


def rename_speakers(output_dir: Path, names: object) -> list[Speaker]:
    """Give names to the voices of a meeting and rewrite its transcripts with them.

    ``names`` maps a speaker id to a name; an empty name gives the voice its
    transcribed label back. Ids not in the mapping keep the name they had.
    """

    if not isinstance(names, dict):
        raise ParticipantsError("Los nombres tienen que llegar como un mapa de hablante a nombre.")
    from_json = _read_segments_json(output_dir)
    segments = from_json or _derive_segments(output_dir)
    if not segments:
        raise ParticipantsError("La reunión no tiene una transcripción con hablantes que nombrar.")
    speakers = list_speakers(output_dir, segments)
    labels = {speaker.id: speaker.label for speaker in speakers}
    if not labels:
        raise ParticipantsError("La transcripción de esta reunión no distingue hablantes.")

    meta = load_meeting_meta(output_dir)
    previous = dict(meta.participants or {})
    updated = dict(previous)
    for speaker_id, raw_name in names.items():
        if speaker_id not in labels:
            raise ParticipantsError(f"La reunión no tiene el hablante {str(speaker_id)[:40]!r}.")
        name = normalize_name(raw_name)
        if not name or name == labels[speaker_id]:
            updated.pop(speaker_id, None)
        else:
            updated[speaker_id] = name

    def shown(mapping: dict[str, str], speaker_id: str) -> str:
        return mapping.get(speaker_id) or labels[speaker_id]

    if from_json is None:
        # The labels the transcripts carry right now become the fixed ids.
        write_segments_json(output_dir, segments)

    if any(shown(previous, speaker_id) != shown(updated, speaker_id) for speaker_id in labels):
        labelled = [segment["speaker_id"] for segment in segments if segment.get("speaker_id")]
        new_labels = [shown(updated, speaker_id) for speaker_id in labelled]
        by_display = _unambiguous_relabel(labels, previous, updated)
        _relabel_file(output_dir / SEGMENTS_MARKDOWN_FILENAME, TIMED_LINE, new_labels, by_display)
        _relabel_file(output_dir / RAW_MARKDOWN_FILENAME, PLAIN_LINE, new_labels, by_display)
        _relabel_file(output_dir / RAW_TEXT_FILENAME, PLAIN_LINE, new_labels, by_display)
        # A model rewrote this one: its lines need not match the segments.
        _relabel_file(output_dir / CLEANED_FILENAME, PLAIN_LINE, None, by_display)

    meta.participants = updated
    save_meeting_meta(output_dir, meta)
    return list_speakers(output_dir, segments)


def _unambiguous_relabel(
    labels: dict[str, str], previous: dict[str, str], updated: dict[str, str]
) -> dict[str, str]:
    """Old shown label → new one, only where the old label names a single fate.

    Used where the lines cannot be matched to segments: if two voices shared a
    name and now get different ones, there is no way to tell their lines apart.
    """

    fates: dict[str, set[str]] = {}
    for speaker_id, label in labels.items():
        before = previous.get(speaker_id) or label
        after = updated.get(speaker_id) or label
        fates.setdefault(before, set()).add(after)
    return {before: next(iter(after)) for before, after in fates.items() if len(after) == 1 and before not in after}


def _relabel_file(
    path: Path,
    pattern: re.Pattern[str],
    positional: list[str] | None,
    by_display: dict[str, str],
) -> None:
    if not path.is_file():
        return
    with path.open(encoding=TRANSCRIPT_ENCODING, newline="") as handle:
        # Split on "\n" only: a CRLF file keeps its "\r" at the end of each line.
        lines = handle.read().split("\n")
    matches = [(index, pattern.match(line.strip())) for index, line in enumerate(lines)]
    labelled = [(index, match) for index, match in matches if match and match.group("speaker")]

    choose: Callable[[int, str], str | None]
    if positional is not None and len(positional) == len(labelled):
        choose = lambda order, _current: positional[order]  # noqa: E731
    else:
        if positional is not None:
            logger.warning("%s no longer matches its segments; relabelling by name", path.name)
        choose = lambda _order, current: by_display.get(current)  # noqa: E731

    changed = False
    for order, (index, match) in enumerate(labelled):
        current = match.group("speaker")
        new = choose(order, current)
        if new is None or new == current:
            continue
        line = lines[index]
        offset = len(line) - len(line.lstrip())
        start, end = match.span("speaker")
        lines[index] = line[: offset + start] + new + line[offset + end :]
        changed = True
    if changed:
        _write_atomic(path, "\n".join(lines), encoding=TRANSCRIPT_ENCODING)


def _write_atomic(target: Path, text: str, *, encoding: str) -> None:
    temporary = target.with_name(f"{target.name}.tmp")
    try:
        # newline="" keeps the line endings the file already had.
        with temporary.open("w", encoding=encoding, newline="") as handle:
            handle.write(text)
        os.replace(temporary, target)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise
