"""The calendar event a meeting belongs to.

The window talks to Google Calendar (OAuth and the network live in Electron's
main process); the engine only keeps what it was told: one event per meeting, in
``meeting.json``. Its title names the meeting — above the model's proposal, below
a name written by hand.

Matching a folder to an event is done here, with the folder's own timestamp, so
the rule is the same whether the event came with the capture or from a batch.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

MAX_TITLE_LENGTH = 200
MAX_ID_LENGTH = 1024
#: People open the call a few minutes before the event starts.
EARLY_START = timedelta(minutes=15)


@dataclass(frozen=True)
class CalendarEvent:
    id: str
    title: str
    #: Naive local times, like the meeting folders.
    start: datetime
    end: datetime
    #: The Meet or Teams link, when the event has one.
    link: str | None = None

    def to_payload(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "start": self.start.isoformat(timespec="seconds"),
            "end": self.end.isoformat(timespec="seconds"),
            "link": self.link,
        }


def _local_naive(value: object) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("El evento necesita inicio y fin.")
    try:
        moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"Fecha del evento no valida: {value[:40]}") from exc
    # Google answers with an offset; the folders are named in local time.
    return moment.astimezone().replace(tzinfo=None) if moment.tzinfo else moment


def parse_event(raw: object) -> CalendarEvent:
    """Validate an event as the window sends it."""

    if not isinstance(raw, dict):
        raise ValueError("El evento del calendario tiene que ser un objeto.")
    event_id = raw.get("id")
    if not isinstance(event_id, str) or not event_id.strip() or len(event_id) > MAX_ID_LENGTH:
        raise ValueError("El evento del calendario no tiene un id valido.")
    title = raw.get("title")
    title = " ".join(title.split())[:MAX_TITLE_LENGTH] if isinstance(title, str) else ""
    start = _local_naive(raw.get("start"))
    end = _local_naive(raw.get("end"))
    if end < start:
        raise ValueError("El evento termina antes de empezar.")
    link = raw.get("link")
    return CalendarEvent(
        id=event_id.strip(),
        title=title,
        start=start,
        end=end,
        link=link if isinstance(link, str) and link.startswith("https://") else None,
    )


def event_from_meta(raw: object) -> CalendarEvent | None:
    """The event stored in `meeting.json`, or None when it is missing or broken."""

    try:
        return parse_event(raw)
    except ValueError:
        return None


def best_event(meeting_start: datetime, events: list[CalendarEvent]) -> CalendarEvent | None:
    """The event a recording that started at ``meeting_start`` belongs to.

    The recording has to start between a little before the event and its end;
    among those, the event whose start is closest wins — a two-hour block that
    contains a one-hour call should not take the call's name.
    """

    candidates = [
        event for event in events if event.start - EARLY_START <= meeting_start <= event.end and event.title
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda event: abs((event.start - meeting_start).total_seconds()))
