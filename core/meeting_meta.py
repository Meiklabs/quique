"""What the user says about a meeting, kept next to it.

`meeting.json` is the source of truth for the things only a person can decide:
the tags a meeting belongs to, the notes and the names of the people in it. It
lives inside the meeting folder on purpose — copying the folder carries it and
deleting the folder takes it away.

`user_id` is here from the first version even though the local edition has a
single user: adding it later, with folders already written, is the migration that
hurts.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from core.calendar_events import CalendarEvent, event_from_meta, parse_event

logger = logging.getLogger(__name__)

MEETING_META_FILENAME = "meeting.json"

#: The only user of the local edition. The cloud edition will carry real ids.
LOCAL_USER_ID = "local"

MAX_TAGS = 20
MAX_TAG_LENGTH = 32
#: Rounds of a support ticket fit; a novel does not belong in a meeting folder.
MAX_NOTES_LENGTH = 100_000


@dataclass
class MeetingMeta:
    """The mutable description of one meeting."""

    user_id: str = LOCAL_USER_ID
    tags: list[str] = field(default_factory=list)
    #: Markdown the user wrote about the meeting, saved with it.
    notes: str = ""
    #: Speaker id → the name the user gave it. None until the first rename, so
    #: "never named" and "names taken back" stay distinguishable.
    participants: dict[str, str] | None = None
    #: The calendar event the meeting belongs to; its title names the meeting.
    calendar_event: CalendarEvent | None = None

    def to_payload(self) -> dict[str, object]:
        payload: dict[str, object] = {"user_id": self.user_id, "tags": list(self.tags), "notes": self.notes}
        if self.participants is not None:
            payload["participants"] = dict(self.participants)
        if self.calendar_event is not None:
            payload["calendar_event"] = self.calendar_event.to_payload()
        return payload


def normalize_tags(tags: object) -> list[str]:
    """Clean a tag list: trimmed, deduplicated case-insensitively, capped.

    Returns the values in the order they arrived, which is the order the user
    typed them, so a chip does not jump around after saving.
    """

    if not isinstance(tags, (list, tuple)):
        return []
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in tags:
        if not isinstance(raw, str):
            continue
        # Collapse inner whitespace: "minería  norte" and "minería norte" are one tag.
        tag = re.sub(r"\s+", " ", raw).strip()
        if not tag:
            continue
        if len(tag) > MAX_TAG_LENGTH:
            raise ValueError(f"La etiqueta es demasiado larga (máximo {MAX_TAG_LENGTH}): {tag[:40]}…")
        key = tag.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(tag)
        if len(cleaned) > MAX_TAGS:
            raise ValueError(f"Una reunión no puede tener más de {MAX_TAGS} etiquetas.")
    return cleaned


def meeting_meta_path(output_dir: Path) -> Path:
    return output_dir / MEETING_META_FILENAME


def load_meeting_meta(output_dir: Path) -> MeetingMeta:
    """Read `meeting.json`, tolerating a missing or hand-broken file."""

    target = meeting_meta_path(output_dir)
    if not target.is_file():
        return MeetingMeta()
    try:
        raw = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        logger.warning("Could not read %s: %s", target, exc)
        return MeetingMeta()
    if not isinstance(raw, dict):
        return MeetingMeta()

    user_id = raw.get("user_id")
    try:
        tags = normalize_tags(raw.get("tags", []))
    except ValueError as exc:
        logger.warning("Ignoring the tags of %s: %s", target, exc)
        tags = []
    notes = raw.get("notes")
    if not isinstance(notes, str):
        notes = ""
    participants = raw.get("participants")
    return MeetingMeta(
        user_id=user_id if isinstance(user_id, str) and user_id else LOCAL_USER_ID,
        tags=tags,
        notes=notes[:MAX_NOTES_LENGTH],
        participants=(
            {key: value for key, value in participants.items() if isinstance(key, str) and isinstance(value, str) and value}
            if isinstance(participants, dict)
            else None
        ),
        calendar_event=event_from_meta(raw.get("calendar_event")),
    )


def save_meeting_meta(output_dir: Path, meta: MeetingMeta) -> Path:
    """Write `meeting.json` atomically, so a crash never leaves half a file."""

    target = meeting_meta_path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f"{target.name}.tmp")
    payload = json.dumps(meta.to_payload(), ensure_ascii=False, indent=2) + "\n"
    try:
        temporary.write_text(payload, encoding="utf-8")
        os.replace(temporary, target)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise
    return target


def set_meeting_tags(output_dir: Path, tags: object) -> MeetingMeta:
    """Replace the tags of a meeting and return the stored result."""

    meta = load_meeting_meta(output_dir)
    meta.tags = normalize_tags(tags)
    save_meeting_meta(output_dir, meta)
    return meta


def normalize_notes(text: object) -> str:
    """Keep the notes as typed —they are Markdown— but bound what we will store."""

    if not isinstance(text, str):
        raise ValueError("Las notas tienen que ser texto.")
    # Line endings are the editor's business; normalising them keeps a Windows
    # round trip from looking like a change on every save.
    notes = text.replace("\r\n", "\n").replace("\r", "\n")
    if len(notes) > MAX_NOTES_LENGTH:
        raise ValueError(f"Las notas son demasiado largas (máximo {MAX_NOTES_LENGTH} caracteres).")
    return notes


def set_meeting_notes(output_dir: Path, text: object) -> MeetingMeta:
    """Replace the notes of a meeting and return the stored result."""

    meta = load_meeting_meta(output_dir)
    meta.notes = normalize_notes(text)
    save_meeting_meta(output_dir, meta)
    return meta


def set_meeting_calendar_event(output_dir: Path, event: object) -> MeetingMeta:
    """Link the meeting to a calendar event, or unlink it with ``None``."""

    meta = load_meeting_meta(output_dir)
    meta.calendar_event = None if event is None else parse_event(event)
    save_meeting_meta(output_dir, meta)
    return meta


def known_tags(output_root: Path) -> list[str]:
    """Every tag already used, most used first, so the UI can suggest them."""

    counts: dict[str, tuple[int, str]] = {}
    if not output_root.exists():
        return []
    for meeting_dir in output_root.iterdir():
        if not meeting_dir.is_dir():
            continue
        for tag in load_meeting_meta(meeting_dir).tags:
            key = tag.casefold()
            count, original = counts.get(key, (0, tag))
            counts[key] = (count + 1, original)
    return [tag for _count, tag in sorted(counts.values(), key=lambda item: (-item[0], item[1].casefold()))]
