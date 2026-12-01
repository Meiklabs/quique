"""The calendar event of a meeting: `core.calendar_events` and its title."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from core.calendar_events import best_event, parse_event
from core.meeting_meta import load_meeting_meta, set_meeting_calendar_event
from core.meetings import list_meetings, write_suggested_title


def event(event_id: str, title: str, start: str, end: str) -> dict:
    return {"id": event_id, "title": title, "start": start, "end": end, "link": "https://meet.google.com/abc-defg-hij"}


class CalendarEventTests(unittest.TestCase):
    def test_an_event_with_an_offset_is_kept_in_local_time(self):
        parsed = parse_event(event("a", "Comité", "2026-12-01T12:00:00Z", "2026-12-01T13:00:00Z"))

        expected = datetime.fromisoformat("2026-12-01T12:00:00+00:00").astimezone().replace(tzinfo=None)
        self.assertEqual(parsed.start, expected)
        self.assertIsNone(parsed.start.tzinfo)

    def test_refuses_an_event_without_id_or_that_ends_before_it_starts(self):
        with self.assertRaises(ValueError):
            parse_event({"title": "x", "start": "2026-12-01T10:00:00", "end": "2026-12-01T11:00:00"})
        with self.assertRaises(ValueError):
            parse_event(event("a", "x", "2026-12-01T11:00:00", "2026-12-01T10:00:00"))

    def test_only_https_links_are_kept(self):
        raw = event("a", "x", "2026-12-01T10:00:00", "2026-12-01T11:00:00")
        raw["link"] = "javascript:alert(1)"
        self.assertIsNone(parse_event(raw).link)

    def test_the_closest_event_wins_over_a_long_block_that_contains_it(self):
        block = parse_event(event("block", "Bloque de trabajo", "2026-12-01T09:00:00", "2026-12-01T12:00:00"))
        call = parse_event(event("call", "Comité Andesur", "2026-12-01T10:00:00", "2026-12-01T11:00:00"))

        self.assertEqual(best_event(datetime(2026, 12, 1, 9, 52), [block, call]), call)
        self.assertEqual(best_event(datetime(2026, 12, 1, 9, 5), [block, call]), block)
        self.assertIsNone(best_event(datetime(2026, 12, 1, 12, 30), [block, call]))


class CalendarTitleTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        self.directory = self.root / "20261201_095200"
        self.directory.mkdir()
        (self.directory / "transcript_raw.md").write_text("# Raw\n\n---\n\n[Yo] Hola a todos.\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._temporary.cleanup()

    def title(self) -> str:
        return list_meetings(self.root)[0].title

    def test_the_event_names_the_meeting_above_the_model_and_below_the_hand(self):
        write_suggested_title(self.directory, "Nombre del modelo")
        set_meeting_calendar_event(self.directory, event("a", "Comité Andesur", "2026-12-01T10:00:00", "2026-12-01T11:00:00"))
        self.assertEqual(self.title(), "Comité Andesur")

        (self.directory / "meeting_title.txt").write_text("Puesto a mano\n", encoding="utf-8")
        self.assertEqual(self.title(), "Puesto a mano")

    def test_unlinking_gives_the_model_its_name_back(self):
        write_suggested_title(self.directory, "Nombre del modelo")
        set_meeting_calendar_event(self.directory, event("a", "Comité", "2026-12-01T10:00:00", "2026-12-01T11:00:00"))

        set_meeting_calendar_event(self.directory, None)

        self.assertEqual(self.title(), "Nombre del modelo")
        self.assertIsNone(load_meeting_meta(self.directory).calendar_event)


if __name__ == "__main__":
    unittest.main()
