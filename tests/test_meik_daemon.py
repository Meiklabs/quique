from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import meik_daemon
from core.config import AppConfig, GlossaryEntry
from core.index import MeetingIndex
from core.supabase_sync import SyncResult
from meik_daemon import MeetingDaemon, meeting_path


class _Collector:
    """Thread-safe event sink that can wait for one specific frame."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.events: list[tuple[str, dict]] = []
        self._arrived: dict[str, threading.Event] = {}

    def send(self, event: str, payload: dict | None) -> None:
        with self._lock:
            self.events.append((event, payload or {}))
            waiter = self._arrived.get(event)
        if waiter is not None:
            waiter.set()

    def wait_for(self, event: str, timeout: float = 10.0) -> dict:
        with self._lock:
            # The event may have arrived before anybody asked for it: the worker
            # runs on its own thread, so checking the log first is what makes this
            # wait deterministic instead of a race.
            for name, payload in reversed(self.events):
                if name == event:
                    return payload
            waiter = self._arrived.setdefault(event, threading.Event())
        if not waiter.wait(timeout):
            raise AssertionError(f"no llego el evento {event}; recibidos: {self.names()}")
        with self._lock:
            for name, payload in reversed(self.events):
                if name == event:
                    return payload
        raise AssertionError("evento perdido")

    def names(self) -> list[str]:
        with self._lock:
            return [name for name, _payload in self.events]

    def payloads(self, event: str) -> list[dict]:
        with self._lock:
            return [payload for name, payload in self.events if name == event]


class DaemonProtocolTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.output_root = Path(self._temporary.name)
        self.collector = _Collector()
        self.daemon = MeetingDaemon(
            config=AppConfig(output_root=self.output_root),
            send=self.collector.send,
            fake=True,
        )

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self._temporary.cleanup()

    def run_command(self, cmd: str, **payload) -> None:
        self.daemon.handle_line(json.dumps({"cmd": cmd, "payload": payload}))

    def test_unknown_command_is_reported_and_the_loop_keeps_going(self):
        self.daemon.handle_line(json.dumps({"cmd": "does.not.exist"}))

        self.assertEqual(self.collector.names(), ["failed"])
        self.assertIn("does.not.exist", self.collector.payloads("failed")[0]["message"])

        self.run_command("hello")
        self.assertEqual(self.collector.names(), ["failed", "ready"])

    def test_unreadable_line_is_reported(self):
        self.daemon.handle_line("{not json")

        self.assertIn("ilegible", self.collector.payloads("failed")[0]["message"])

    def test_a_command_without_cmd_is_rejected(self):
        self.daemon.handle_line(json.dumps({"payload": {}}))

        self.assertIn("Falta 'cmd'", self.collector.payloads("failed")[0]["message"])

    def test_stopping_without_a_capture_is_reported(self):
        self.run_command("capture.stop")

        self.assertEqual(self.collector.names(), ["failed"])
        self.assertIn("No hay una grabacion activa", self.collector.payloads("failed")[0]["message"])

    def test_state_get_reflects_the_last_state(self):
        self.run_command("state.get")
        self.assertEqual(self.collector.payloads("state")[-1]["state"], "idle")

        self.run_command("hello")
        self.assertTrue(self.collector.payloads("ready")[0]["capabilities"]["fake"])


class DaemonFakeMeetingTests(unittest.TestCase):
    """The whole flow, from capture.start to meeting.complete, without devices."""

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.output_root = Path(self._temporary.name)
        self.collector = _Collector()
        self.daemon = MeetingDaemon(
            config=AppConfig(output_root=self.output_root, enable_diarization=False),
            send=self.collector.send,
            fake=True,
        )

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self._temporary.cleanup()

    def run_command(self, cmd: str, **payload) -> None:
        self.daemon.handle_line(json.dumps({"cmd": cmd, "payload": payload}))

    def test_a_fake_meeting_runs_from_start_to_complete(self):
        self.run_command("capture.start", loopbackIndex=0, micIndex=0)
        started = self.collector.wait_for("capture.started")
        self.assertEqual(self.daemon.state, "recording")

        self.run_command("capture.stop")
        complete = self.collector.wait_for("meeting.complete", timeout=20.0)

        output_dir = Path(started["outputDir"])
        self.assertTrue((output_dir / "transcript_raw.md").is_file())
        self.assertTrue((output_dir / "meeting_report.md").is_file())
        self.assertTrue((output_dir / "meeting_analysis.md").is_file())
        self.assertEqual(complete["outputDir"], str(output_dir))
        self.assertEqual(self.daemon.state, "complete")

        states = [payload["state"] for payload in self.collector.payloads("state")]
        self.assertEqual(
            [state for index, state in enumerate(states) if index == 0 or states[index - 1] != state],
            ["starting", "recording", "stopping", "processing", "complete"],
        )

    def test_capture_cannot_start_while_one_is_running(self):
        self.run_command("capture.start", loopbackIndex=0, micIndex=0)
        self.collector.wait_for("capture.started")

        self.run_command("capture.start", loopbackIndex=0, micIndex=0)

        self.assertIn("Ya hay una captura", self.collector.payloads("failed")[-1]["message"])

    def test_meetings_list_reports_the_finished_meeting(self):
        self.run_command("capture.start", loopbackIndex=0, micIndex=0)
        self.collector.wait_for("capture.started")
        self.run_command("capture.stop")
        self.collector.wait_for("meeting.complete", timeout=20.0)

        self.run_command("meetings.list")

        meetings = self.collector.payloads("meetings")[-1]["meetings"]
        self.assertEqual(len(meetings), 1)
        self.assertTrue(meetings[0]["hasTranscript"])
        self.assertTrue(meetings[0]["hasReport"])
        self.assertTrue(meetings[0]["hasAnalysis"])
        self.assertEqual(Path(meetings[0]["path"]), self.output_root / meetings[0]["dir"])
        # The capture asked the provider for a name, so the library shows that
        # instead of the first sentence of the transcript.
        self.assertEqual(meetings[0]["title"], "Ventas del trimestre y plan de lanzamiento")

    def test_a_capture_started_for_a_calendar_event_is_named_after_it(self):
        now = datetime.now().replace(microsecond=0)
        calendar_event = {
            "id": "evt-1",
            "title": "Comité Andesur",
            "start": now.isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
            "link": "https://meet.google.com/abc-defg-hij",
        }
        self.run_command("capture.start", loopbackIndex=0, micIndex=0, calendarEvent=calendar_event)
        started = self.collector.wait_for("capture.started")
        self.run_command("capture.stop")
        self.collector.wait_for("meeting.complete", timeout=20.0)

        self.run_command("meetings.list")

        meeting = self.collector.payloads("meetings")[-1]["meetings"][0]
        self.assertEqual(meeting["title"], "Comité Andesur")
        self.assertEqual(meeting["calendarEvent"]["id"], "evt-1")
        # The calendar already named it: no provider call for a title.
        self.assertFalse((Path(started["outputDir"]) / "meeting_title.json").exists())

    def test_a_malformed_calendar_event_does_not_cost_the_recording(self):
        self.run_command("capture.start", loopbackIndex=0, micIndex=0, calendarEvent={"title": "Sin id"})

        self.collector.wait_for("capture.started")
        self.assertEqual(self.daemon.state, "recording")

    def test_a_fake_capture_never_reaches_a_configured_registry(self):
        # The repository's .env can point at a client's real table; the e2e
        # suite records fake meetings through this same path.
        self.daemon._config = AppConfig(
            output_root=self.output_root,
            enable_diarization=False,
            supabase_url="https://project.supabase.co",
            supabase_service_key="service-role-key",
        )
        with mock.patch("core.meeting_session.sync_meeting") as sync:
            self.run_command("capture.start", loopbackIndex=0, micIndex=0)
            self.collector.wait_for("capture.started")
            self.run_command("capture.stop")
            self.collector.wait_for("meeting.complete", timeout=20.0)

        sync.assert_not_called()
        self.assertEqual(self.collector.payloads("cloud.synced"), [])


class DaemonSettingsTests(unittest.TestCase):
    """``settings.get`` reports the registry integration without its key."""

    def test_the_supabase_registry_is_reported_but_never_its_key(self):
        collector = _Collector()
        with tempfile.TemporaryDirectory() as temporary:
            daemon = MeetingDaemon(
                config=AppConfig(
                    output_root=Path(temporary),
                    supabase_url="https://abc.supabase.co",
                    supabase_service_key="service-role-secret",
                    supabase_cliente="Andesur",
                ),
                send=collector.send,
                fake=True,
            )
            try:
                daemon.handle_line(json.dumps({"cmd": "settings.get", "payload": {}}))
                payload = collector.wait_for("settings")
            finally:
                daemon.shutdown()

        self.assertEqual(payload["supabase"]["configured"], True)
        self.assertEqual(payload["supabase"]["cliente"], "Andesur")
        self.assertNotIn("service-role-secret", json.dumps(payload))


class DaemonCalendarTests(unittest.TestCase):
    """``meetings.matchCalendar`` and ``meetings.setCalendarEvent``."""

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.output_root = Path(self._temporary.name)
        self.collector = _Collector()
        self.daemon = MeetingDaemon(
            config=AppConfig(output_root=self.output_root),
            send=self.collector.send,
            fake=True,
        )
        for name in ("20261201_095200", "20261201_150000"):
            directory = self.output_root / name
            directory.mkdir()
            (directory / "transcript_raw.md").write_text("# Raw\n\n---\n\n[Yo] Hola.\n", encoding="utf-8")
        self.events = [
            {"id": "a", "title": "Comité Andesur", "start": "2026-12-01T10:00:00", "end": "2026-12-01T11:00:00"},
            {"id": "b", "title": "Almuerzo", "start": "2026-12-01T13:00:00", "end": "2026-12-01T14:00:00"},
        ]

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self._temporary.cleanup()

    def run_command(self, cmd: str, **payload) -> None:
        self.daemon.handle_line(json.dumps({"cmd": cmd, "payload": payload}))

    def titles(self) -> dict[str, str]:
        return {meeting["dir"]: meeting["title"] for meeting in self.collector.payloads("meetings")[-1]["meetings"]}

    def test_matching_names_the_meetings_that_happened_during_an_event_and_only_those(self):
        self.run_command("meetings.matchCalendar", events=self.events)

        self.assertEqual(self.collector.wait_for("calendar.matched")["linked"], ["20261201_095200"])
        self.assertEqual(self.titles()["20261201_095200"], "Comité Andesur")
        self.assertEqual(self.titles()["20261201_150000"], "Hola.")

    def test_matching_leaves_a_linked_meeting_alone(self):
        other = {"id": "z", "title": "Otro", "start": "2026-12-01T09:50:00", "end": "2026-12-01T10:30:00"}
        self.run_command("meetings.setCalendarEvent", dir="20261201_095200", event=other)

        self.run_command("meetings.matchCalendar", events=self.events)

        self.assertEqual(self.collector.wait_for("calendar.matched")["linked"], [])
        self.assertEqual(self.titles()["20261201_095200"], "Otro")

    def test_unlinking_and_a_model_title_that_is_refused_while_linked(self):
        self.run_command("meetings.matchCalendar", events=self.events)
        self.collector.wait_for("calendar.matched")

        self.run_command("meetings.suggestTitle", dir="20261201_095200")
        self.assertIn("evento del calendario", self.collector.payloads("failed")[-1]["message"])

        self.run_command("meetings.setCalendarEvent", dir="20261201_095200", event=None)
        self.assertEqual(self.titles()["20261201_095200"], "Hola.")


class DaemonMeetingTagTests(unittest.TestCase):
    """``meetings.setTags``: the tags are written next to the meeting."""

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.output_root = Path(self._temporary.name)
        self.collector = _Collector()
        self.daemon = MeetingDaemon(
            config=AppConfig(output_root=self.output_root),
            send=self.collector.send,
            fake=True,
        )
        self.directory = self.output_root / "20260101_120000"
        self.directory.mkdir()
        (self.directory / "transcript_raw.md").write_text(
            "# Raw\n\nSe revisaron las ventas del trimestre.", encoding="utf-8"
        )

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self._temporary.cleanup()

    def run_command(self, cmd: str, **payload) -> None:
        self.daemon.handle_line(json.dumps({"cmd": cmd, "payload": payload}))

    def test_saves_the_tags_and_publishes_them_with_the_library(self):
        self.run_command("meetings.setTags", dir=self.directory.name, tags=["Andesur", "Minería"])

        self.assertEqual(self.collector.wait_for("tags.updated")["tags"], ["Andesur", "Minería"])
        listed = self.collector.wait_for("meetings")["meetings"][0]
        self.assertEqual(listed["tags"], ["Andesur", "Minería"])

    def test_offers_the_vocabulary_the_editor_suggests(self):
        self.run_command("meetings.setTags", dir=self.directory.name, tags=["Andesur"])

        self.assertEqual(self.collector.wait_for("meetings")["knownTags"], ["Andesur"])

    def test_a_tag_that_is_only_whitespace_disappears(self):
        self.run_command("meetings.setTags", dir=self.directory.name, tags=["  ", "Andesur"])

        self.assertEqual(self.collector.wait_for("tags.updated")["tags"], ["Andesur"])

    def test_clearing_the_list_removes_every_tag(self):
        self.run_command("meetings.setTags", dir=self.directory.name, tags=["Andesur"])
        self.collector.wait_for("tags.updated")

        self.run_command("meetings.setTags", dir=self.directory.name, tags=[])

        self.assertEqual(self.collector.payloads("tags.updated")[-1]["tags"], [])

    def test_refuses_a_meeting_that_is_not_there(self):
        self.run_command("meetings.setTags", dir="20200101_000000", tags=["Andesur"])

        self.assertIn("no existe", self.collector.payloads("failed")[-1]["message"])

    def test_refuses_a_tag_that_is_too_long_and_writes_nothing(self):
        self.run_command("meetings.setTags", dir=self.directory.name, tags=["x" * 40])

        self.assertIn("demasiado larga", self.collector.payloads("failed")[-1]["message"])
        self.assertFalse((self.directory / "meeting.json").exists())

    def test_refuses_tags_that_are_not_a_list(self):
        self.run_command("meetings.setTags", dir=self.directory.name, tags="Andesur")

        self.assertIn("lista", self.collector.payloads("failed")[-1]["message"])


class DaemonSearchTests(unittest.TestCase):
    """``search.query`` reads the index instead of every transcript."""

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.output_root = Path(self._temporary.name)
        self.collector = _Collector()
        self.daemon = MeetingDaemon(
            config=AppConfig(output_root=self.output_root),
            send=self.collector.send,
            fake=True,
        )
        self.commercial = self._meeting(
            "20261120_083348",
            said="[Participante 1] La renovación de Andesur queda para enero.",
            timed="**00:12:30 - 00:12:44** **[Participante 1]** La renovación de Andesur queda para enero.",
            username="Andesur",
        )
        self.technical = self._meeting(
            "20261126_091017",
            said="[Yo] Cerramos el trimestre con tres clientes nuevos.",
            timed="**00:00:05 - 00:00:09** **[Yo]** Cerramos el trimestre con tres clientes nuevos.",
            username="Delta",
        )

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self._temporary.cleanup()

    def run_command(self, cmd: str, **payload) -> None:
        self.daemon.handle_line(json.dumps({"cmd": cmd, "payload": payload}))

    def _meeting(self, name: str, *, said: str, timed: str, username: str = "") -> Path:
        directory = self.output_root / name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "transcript_segments.md").write_text(
            f"# Timestamped Transcript\n\n{timed}\n", encoding="utf-8"
        )
        # The raw copy carries the same conversation: it is what the fallback
        # scan reads when the machine has no FTS5.
        (directory / "transcript_raw.md").write_text(f"# Raw\n\n---\n\n{said}\n", encoding="utf-8")
        if username:
            self.daemon.handle_line(
                json.dumps({"cmd": "meetings.setTags", "payload": {"dir": name, "tags": [username]}})
            )
        return directory

    def test_finds_the_meeting_that_said_the_word(self):
        self.run_command("search.query", query="andesur")

        payload = self.collector.wait_for("search")
        self.assertEqual(payload["source"], "index")
        self.assertEqual([item["dir"] for item in payload["results"]], ["20261120_083348"])

    def test_every_result_says_the_minute_and_who_said_it(self):
        self.run_command("search.query", query="andesur")

        result = self.collector.wait_for("search")["results"][0]
        self.assertEqual(result["startSeconds"], 750.0)
        self.assertEqual(result["speaker"], "Participante 1")
        self.assertIn("«Andesur»", result["snippet"])
        # The title is the meeting's, not the folder's, because the engine joins
        # the hit with the library entry it belongs to.
        self.assertEqual(result["title"], "La renovación de Andesur queda para enero")
        self.assertEqual(result["matches"], 1)

    def test_the_tag_filter_narrows_the_answer_without_touching_the_index(self):
        self.run_command("search.query", query="trimestre", tags=["Andesur"])

        self.assertEqual(self.collector.wait_for("search")["results"], [])

    def test_a_tag_is_not_a_transcript_match(self):
        # Tags belong to the library's own filter and to Ctrl+K's local matches;
        # the engine answers for what was said, and says so.
        self.run_command("search.query", query="delta")

        self.assertEqual(self.collector.wait_for("search")["results"], [])

    def test_the_library_is_indexed_on_the_first_query(self):
        self.run_command("search.query", query="trimestre")

        self.collector.wait_for("search")
        self.assertTrue((self.output_root / ".quique" / "index.db").is_file())

    def test_a_deleted_meeting_stops_appearing(self):
        self.run_command("search.query", query="andesur")
        self.collector.wait_for("search")

        self.run_command("meetings.delete", dir=self.commercial.name)
        self.run_command("search.query", query="andesur")

        self.assertEqual(self.collector.payloads("search")[-1]["results"], [])

    def test_without_fts5_the_engine_still_answers_by_reading_the_transcripts(self):
        with mock.patch.object(
            MeetingIndex, "_create_schema", side_effect=sqlite3.OperationalError("no such module: fts5")
        ):
            self.run_command("search.query", query="Renovación")

        payload = self.collector.wait_for("search")
        self.assertEqual(payload["source"], "scan")
        self.assertEqual([item["dir"] for item in payload["results"]], ["20261120_083348"])
    def test_rebuilding_reports_what_it_indexed(self):
        self.run_command("index.rebuild")

        payload = self.collector.wait_for("index.ready", timeout=20.0)
        self.assertEqual(payload["meetings"], 2)
        self.assertEqual(payload["segments"], 2)
        self.assertIn("buscador", self.collector.payloads("state")[-1]["detail"].lower())

    def test_rebuilding_is_refused_while_the_engine_is_busy(self):
        self.daemon.set_state("processing", "TRANSCRIBIENDO", "Transcribiendo...", "transcribing")

        self.run_command("index.rebuild")

        self.assertIn("Espera a que termine", self.collector.payloads("failed")[-1]["message"])


class DaemonNotesTests(unittest.TestCase):
    """``meetings.notes`` and ``meetings.saveNotes``: a Markdown note per meeting."""

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.output_root = Path(self._temporary.name)
        self.collector = _Collector()
        self.daemon = MeetingDaemon(
            config=AppConfig(output_root=self.output_root),
            send=self.collector.send,
            fake=True,
        )
        self.directory = self.output_root / "20260101_120000"
        self.directory.mkdir()
        (self.directory / "transcript_raw.md").write_text(
            "# Raw\n\n---\n\n[Yo] Cerramos el trimestre.\n", encoding="utf-8"
        )
        (self.directory / "transcript_segments.md").write_text(
            "# Timestamped Transcript\n\n**00:00:01 - 00:00:04** **[Yo]** Cerramos el trimestre.\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self._temporary.cleanup()

    def run_command(self, cmd: str, **payload) -> None:
        self.daemon.handle_line(json.dumps({"cmd": cmd, "payload": payload}))

    def test_a_meeting_without_notes_answers_with_an_empty_text(self):
        self.run_command("meetings.notes", dir=self.directory.name)

        self.assertEqual(self.collector.wait_for("notes"), {"dir": self.directory.name, "text": ""})

    def test_notes_are_saved_and_read_back(self):
        text = "## Pendientes\n\n- Llamar a Camila\n"

        self.run_command("meetings.saveNotes", dir=self.directory.name, text=text)

        self.assertEqual(self.collector.wait_for("notes.saved")["chars"], len(text))
        self.run_command("meetings.notes", dir=self.directory.name)
        self.assertEqual(self.collector.payloads("notes")[-1]["text"], text)

    def test_saving_notes_publishes_the_library_with_the_flag(self):
        self.run_command("meetings.list")
        self.assertFalse(self.collector.wait_for("meetings")["meetings"][0]["hasNotes"])

        self.run_command("meetings.saveNotes", dir=self.directory.name, text="Una nota")

        self.assertTrue(self.collector.payloads("meetings")[-1]["meetings"][0]["hasNotes"])

    def test_the_search_finds_a_word_that_is_only_in_the_notes(self):
        self.run_command("meetings.saveNotes", dir=self.directory.name, text="Pendiente el presupuesto.")

        self.run_command("search.query", query="presupuesto")

        result = self.collector.wait_for("search")["results"][0]
        self.assertEqual(result["dir"], self.directory.name)
        self.assertEqual(result["kind"], "notes")
        self.assertIsNone(result["startSeconds"])

    def test_notes_that_are_too_long_are_refused_and_nothing_is_written(self):
        self.run_command("meetings.saveNotes", dir=self.directory.name, text="x" * 100_001)

        self.assertIn("demasiado largas", self.collector.payloads("failed")[-1]["message"])
        self.assertFalse((self.directory / "meeting.json").exists())

    def test_refuses_a_meeting_that_is_not_there(self):
        self.run_command("meetings.saveNotes", dir="20200101_000000", text="Una nota")

        self.assertIn("no existe", self.collector.payloads("failed")[-1]["message"])


class DaemonParticipantsTests(unittest.TestCase):
    """``meetings.participants`` and ``meetings.saveParticipants``: naming the voices."""

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.output_root = Path(self._temporary.name)
        self.collector = _Collector()
        self.daemon = MeetingDaemon(
            config=AppConfig(output_root=self.output_root),
            send=self.collector.send,
            fake=True,
        )
        self.directory = self.output_root / "20260101_120000"
        self.directory.mkdir()
        (self.directory / "transcript_raw.md").write_text(
            "# Raw\n\n---\n\n[Yo] Cerramos el trimestre.\n[Participante 1] Renovamos en enero.\n",
            encoding="utf-8",
        )
        (self.directory / "transcript_segments.md").write_text(
            "# Timestamped Transcript\n\n"
            "**00:00:01 - 00:00:04** **[Yo]** Cerramos el trimestre.\n\n"
            "**00:00:05 - 00:00:09** **[Participante 1]** Renovamos en enero.\n",
            encoding="utf-8",
        )
        (self.directory / "meeting_report.md").write_text("# Informe\n\nParticipante 1 renueva.\n", encoding="utf-8")
        (self.directory / "meeting_analysis.md").write_text("# Análisis\n", encoding="utf-8")
        for name in ("meeting_report.md", "meeting_analysis.md"):
            os.utime(self.directory / name, (1, 1))

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self._temporary.cleanup()

    def run_command(self, cmd: str, **payload) -> None:
        self.daemon.handle_line(json.dumps({"cmd": cmd, "payload": payload}))

    def test_lists_the_voices_of_the_meeting(self):
        self.run_command("meetings.participants", dir=self.directory.name)

        payload = self.collector.wait_for("participants")
        self.assertEqual([speaker["id"] for speaker in payload["speakers"]], ["Yo", "Participante 1"])
        self.assertEqual(payload["staleDocuments"], [])

    def test_naming_a_voice_rewrites_the_transcript_and_the_library_and_the_search_see_it(self):
        self.run_command("meetings.saveParticipants", dir=self.directory.name, names={"Participante 1": "Camila"})

        saved = self.collector.wait_for("participants.saved")
        self.assertEqual(saved["speakers"][1]["name"], "Camila")
        self.assertEqual(saved["staleDocuments"], ["report", "analysis"])
        self.assertIn("[Camila] Renovamos", (self.directory / "transcript_raw.md").read_text(encoding="utf-8-sig"))
        self.assertEqual(self.collector.payloads("meetings")[-1]["meetings"][0]["participants"], ["Camila"])

        self.run_command("search.query", query="renovamos")
        self.assertEqual(self.collector.wait_for("search")["results"][0]["speaker"], "Camila")

    def test_a_bad_name_is_refused(self):
        self.run_command("meetings.saveParticipants", dir=self.directory.name, names={"Yo": "[x]"})

        self.assertIn("corchetes", self.collector.payloads("failed")[-1]["message"])

    def test_regenerating_rewrites_the_report_and_keeps_the_previous_one(self):
        self.run_command("meetings.summarize", dir=self.directory.name, regenerate=True)

        self.collector.wait_for("summarize.complete")
        self.assertEqual(
            (self.directory / "meeting_report.anterior.md").read_text(encoding="utf-8"),
            "# Informe\n\nParticipante 1 renueva.\n",
        )
        self.assertTrue((self.directory / "meeting_report.md").is_file())
        self.assertTrue((self.directory / "meeting_analysis.md").is_file())


class DaemonClientGlossaryTests(unittest.TestCase):
    """Glossaries per client, inherited through the meeting's tags."""

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        self.output_root = self.root / "outputs"
        self.output_root.mkdir()
        self.collector = _Collector()
        self.daemon = MeetingDaemon(
            config=AppConfig(output_root=self.output_root),
            send=self.collector.send,
            fake=True,
        )
        # The book lives next to the general glossary, wherever that one is.
        self._env = mock.patch.dict(
            os.environ, {"WHISPER_GLOSSARY_PATH": str(self.root / "whisper_glossary.txt")}
        )
        self._env.start()
        self.directory = self.output_root / "20260101_120000"
        self.directory.mkdir()
        (self.directory / "transcript_raw.md").write_text(
            "# Raw\n\n---\n\n[Yo] Cerramos el trimestre.\n", encoding="utf-8"
        )
        (self.directory / "meeting_audio.wav").write_bytes(b"synthetic")

    def tearDown(self) -> None:
        self._env.stop()
        self.daemon.shutdown()
        self._temporary.cleanup()

    def run_command(self, cmd: str, **payload) -> None:
        self.daemon.handle_line(json.dumps({"cmd": cmd, "payload": payload}))

    def save_book(self, *glossaries: dict) -> None:
        self.run_command("glossaries.save", glossaries=list(glossaries))

    def test_an_empty_book_is_an_empty_list(self):
        self.run_command("glossaries.list")

        self.assertEqual(self.collector.wait_for("glossaries")["glossaries"], [])

    def test_the_book_is_saved_and_published(self):
        self.save_book({"id": "mineria", "name": "Minería", "tag": "Minería", "entries": [{"term": "Andesur"}]})

        payload = self.collector.wait_for("glossaries")
        self.assertEqual([item["name"] for item in payload["glossaries"]], ["Minería"])
        self.assertTrue(Path(payload["path"]).is_file())

    def test_two_glossaries_on_the_same_tag_are_refused(self):
        self.save_book(
            {"id": "a", "name": "Minería", "tag": "Delta"},
            {"id": "b", "name": "Otra", "tag": "delta"},
        )

        self.assertIn("misma etiqueta", self.collector.payloads("failed")[-1]["message"])

    def test_a_meeting_says_which_glossaries_it_inherits(self):
        self.save_book(
            {"id": "mineria", "name": "Minería", "tag": "Minería"},
            {"id": "salmon", "name": "Salmonicultura", "tag": "Salmon"},
        )
        self.run_command("meetings.setTags", dir=self.directory.name, tags=["Minería"])

        self.assertEqual(self.collector.payloads("meetings")[-1]["meetings"][0]["glossaries"], ["Minería"])

    def test_a_meeting_without_the_tag_inherits_nothing(self):
        self.save_book({"id": "mineria", "name": "Minería", "tag": "Minería"})

        self.run_command("meetings.list")

        self.assertEqual(self.collector.wait_for("meetings")["meetings"][0]["glossaries"], [])

    def test_the_meeting_glossary_is_the_one_its_tag_points_at(self):
        self.save_book(
            {
                "id": "mineria",
                "name": "Minería",
                "tag": "Minería",
                "entries": [{"term": "Andesur", "variants": ["andes sur"]}],
            }
        )
        self.run_command("meetings.setTags", dir=self.directory.name, tags=["mineria"])

        entries = self.daemon._meeting_glossary(self.directory)

        self.assertEqual([entry.term for entry in entries], ["Andesur"])
        self.assertEqual(entries[0].variants, ("andes sur",))

    def test_the_transcription_prompt_carries_the_client_terms(self):
        self.save_book({"id": "mineria", "name": "Minería", "tag": "Minería", "entries": [{"term": "Andesur"}]})
        real = MeetingDaemon(
            config=AppConfig(output_root=self.output_root),
            send=self.collector.send,
            fake=False,
        )
        try:
            with mock.patch.object(meik_daemon, "FasterWhisperTranscriber") as transcriber:
                real._create_transcriber(
                    diarize=False,
                    glossary_entries=[GlossaryEntry("Andesur"), GlossaryEntry("pique")],
                )
            config = transcriber.call_args.args[0]
        finally:
            real.shutdown()

        self.assertIn("Andesur", config.initial_prompt or "")
        self.assertIn("pique", config.initial_prompt or "")

    def test_without_client_terms_the_configured_prompt_is_left_alone(self):
        real = MeetingDaemon(
            config=AppConfig(output_root=self.output_root, initial_prompt="mi prompt"),
            send=self.collector.send,
            fake=False,
        )
        try:
            with mock.patch.object(meik_daemon, "FasterWhisperTranscriber") as transcriber:
                real._create_transcriber(diarize=False, glossary_entries=[])
            config = transcriber.call_args.args[0]
        finally:
            real.shutdown()

        self.assertEqual(config.initial_prompt, "mi prompt")

    def test_the_summarizer_of_a_meeting_gets_its_client_glossary(self):
        self.save_book({"id": "mineria", "name": "Minería", "tag": "Minería", "entries": [{"term": "Andesur"}]})
        self.run_command("meetings.setTags", dir=self.directory.name, tags=["Minería"])
        real = MeetingDaemon(
            config=AppConfig(output_root=self.output_root),
            send=self.collector.send,
            fake=False,
        )
        try:
            with mock.patch.object(meik_daemon, "MeetingSummarizer") as summarizer:
                real._summarizer_for(self.directory)
            entries = summarizer.call_args.kwargs["glossary_entries"]
        finally:
            real.shutdown()

        self.assertEqual([entry.term for entry in entries], ["Andesur"])

    def test_a_meeting_without_a_client_glossary_gets_the_general_one(self):
        real = MeetingDaemon(
            config=AppConfig(output_root=self.output_root),
            send=self.collector.send,
            fake=False,
        )
        try:
            with mock.patch.object(meik_daemon, "MeetingSummarizer") as summarizer:
                real._summarizer_for(self.directory)
            self.assertIsNone(summarizer.call_args.kwargs["glossary_entries"])
        finally:
            real.shutdown()


class DaemonAutoTitleTests(unittest.TestCase):
    """``meetings.transcribe`` names the meeting at the end, without being asked."""

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.output_root = Path(self._temporary.name)
        self.collector = _Collector()
        self.daemon = MeetingDaemon(
            config=AppConfig(output_root=self.output_root, enable_diarization=False),
            send=self.collector.send,
            fake=True,
        )
        self.directory = self.output_root / "20260101_120000"
        self.directory.mkdir()
        (self.directory / "meeting_audio.wav").write_bytes(b"synthetic")

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self._temporary.cleanup()

    def run_command(self, cmd: str, **payload) -> None:
        self.daemon.handle_line(json.dumps({"cmd": cmd, "payload": payload}))

    def test_the_meeting_is_titled_when_the_transcription_finishes(self):
        self.run_command("meetings.transcribe", dir=self.directory.name)
        self.collector.wait_for("transcribe.complete", timeout=20.0)

        self.assertTrue((self.directory / "meeting_title.json").is_file())
        self.assertEqual(
            self.collector.payloads("title.suggested")[-1],
            {"dir": self.directory.name, "title": "Ventas del trimestre y plan de lanzamiento"},
        )

    def test_the_tags_feed_the_name(self):
        (self.directory / "meeting.json").write_text(
            json.dumps({"user_id": "local", "tags": ["Andesur"]}), encoding="utf-8"
        )

        self.run_command("meetings.transcribe", dir=self.directory.name)

        self.assertEqual(
            self.collector.wait_for("transcribe.complete", timeout=20.0)["outputDir"],
            str(self.directory),
        )
        self.assertEqual(
            self.collector.payloads("title.suggested")[-1]["title"],
            "Andesur: Ventas del trimestre y plan de lanzamiento",
        )

    def test_a_name_written_by_hand_is_left_alone(self):
        (self.directory / "meeting_title.txt").write_text("Cierre del trimestre\n", encoding="utf-8")

        self.run_command("meetings.transcribe", dir=self.directory.name)
        self.collector.wait_for("transcribe.complete", timeout=20.0)

        self.assertEqual(self.collector.payloads("title.suggested"), [])
        self.assertFalse((self.directory / "meeting_title.json").exists())

    def test_a_meeting_that_is_already_titled_is_not_asked_about_again(self):
        (self.directory / "meeting_title.json").write_text(
            json.dumps({"title": "Nombre anterior", "source": "llm"}), encoding="utf-8"
        )

        self.run_command("meetings.transcribe", dir=self.directory.name)
        self.collector.wait_for("transcribe.complete", timeout=20.0)

        self.assertEqual(self.collector.payloads("title.suggested"), [])


class DaemonMeetingDeleteTests(unittest.TestCase):
    """``meetings.delete`` removes one folder and refreshes the library."""

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.output_root = Path(self._temporary.name)
        self.collector = _Collector()
        self.daemon = MeetingDaemon(
            config=AppConfig(output_root=self.output_root),
            send=self.collector.send,
            fake=True,
        )

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self._temporary.cleanup()

    def run_command(self, cmd: str, **payload) -> None:
        self.daemon.handle_line(json.dumps({"cmd": cmd, "payload": payload}))

    def _meeting(self, name: str = "20260101_120000") -> Path:
        directory = self.output_root / name
        directory.mkdir()
        (directory / "transcript_raw.md").write_text("# Raw\n\nSe revisaron ventas.", encoding="utf-8")
        (directory / "meeting_audio.wav").write_bytes(b"synthetic")
        return directory

    def test_delete_removes_the_folder_and_reports_the_new_library(self):
        directory = self._meeting()

        self.run_command("meetings.delete", dir=directory.name)

        self.assertFalse(directory.exists())
        self.assertEqual(self.collector.payloads("meetings")[-1]["meetings"], [])
        self.assertNotIn("failed", self.collector.names())

    def test_delete_is_refused_while_the_engine_is_busy(self):
        directory = self._meeting()
        self.daemon.set_state("processing", "TRANSCRIBIENDO", "Transcribiendo...", "transcribing")

        self.run_command("meetings.delete", dir=directory.name)

        self.assertTrue(directory.is_dir())
        self.assertIn("Espera a que termine", self.collector.payloads("failed")[-1]["message"])
        self.assertEqual(self.collector.payloads("meetings"), [])

    def test_delete_refuses_a_folder_outside_the_output_root(self):
        outside = self.output_root.parent / "secreto"
        outside.mkdir(exist_ok=True)
        self.addCleanup(outside.rmdir)

        self.run_command("meetings.delete", dir="../secreto")

        self.assertTrue(outside.is_dir())
        self.assertIn("no valido", self.collector.payloads("failed")[-1]["message"])

    def test_delete_reports_a_missing_meeting(self):
        self.run_command("meetings.delete", dir="20200101_000000")

        self.assertIn("no existe", self.collector.payloads("failed")[-1]["message"])


class DaemonUploadTests(unittest.TestCase):
    """``meetings.upload`` sends one finished meeting to the client's registry."""

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.output_root = Path(self._temporary.name)
        self.collector = _Collector()
        self.daemon = MeetingDaemon(
            config=AppConfig(output_root=self.output_root),
            send=self.collector.send,
            fake=True,
        )

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self._temporary.cleanup()

    def run_command(self, cmd: str, **payload) -> None:
        self.daemon.handle_line(json.dumps({"cmd": cmd, "payload": payload}))

    def _meeting(self, name: str = "20260101_120000") -> Path:
        directory = self.output_root / name
        directory.mkdir()
        (directory / "transcript_raw.txt").write_text("[Yo] Se revisaron ventas.\n", encoding="utf-8")
        return directory

    def test_upload_is_refused_without_supabase_settings(self):
        directory = self._meeting()

        self.run_command("meetings.upload", dir=directory.name)

        self.assertIn("Supabase no esta configurado", self.collector.payloads("failed")[-1]["message"])
        self.assertEqual(self.daemon.state, "idle")

    def _wait_for(self, event: str, timeout: float = 10.0) -> dict:
        """The worker can emit before ``wait_for`` registers; poll instead."""

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            payloads = self.collector.payloads(event)
            if payloads:
                return payloads[-1]
            time.sleep(0.01)
        raise AssertionError(f"no llego el evento {event}; recibidos: {self.collector.names()}")

    def test_upload_reports_the_row_the_database_returned(self):
        directory = self._meeting()
        self.daemon._config = AppConfig(
            output_root=self.output_root,
            supabase_url="https://project.supabase.co",
            supabase_service_key="service-role-key",
        )
        result = SyncResult(
            row_id="row-1",
            created=True,
            cliente="Acme Group",
            hash_transcripcion="abc",
            characters=24,
            duration_seconds=None,
        )

        with mock.patch("meik_daemon.sync_meeting", return_value=result) as sync:
            self.run_command("meetings.upload", dir=directory.name)
            synced = self._wait_for("cloud.synced")

        sync.assert_called_once()
        self.assertTrue(synced["ok"])
        self.assertEqual(synced["id"], "row-1")
        self.assertIn("insertada", synced["detail"])
        self.assertEqual(Path(synced["outputDir"]), directory)

        deadline = time.monotonic() + 10.0
        while self.daemon.state != "idle" and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.daemon.state, "idle")

    def test_upload_is_refused_while_the_engine_is_busy(self):
        directory = self._meeting()
        self.daemon._config = AppConfig(
            output_root=self.output_root,
            supabase_url="https://project.supabase.co",
            supabase_service_key="service-role-key",
        )
        self.daemon.set_state("processing", "TRANSCRIBIENDO", "Transcribiendo...", "transcribing")

        self.run_command("meetings.upload", dir=directory.name)

        self.assertIn("Espera a que termine", self.collector.payloads("failed")[-1]["message"])


class DaemonSummarizeTests(unittest.TestCase):
    """``meetings.summarize`` writes what a transcribed meeting is missing."""

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.output_root = Path(self._temporary.name)
        self.collector = _Collector()
        self.daemon = MeetingDaemon(
            config=AppConfig(output_root=self.output_root),
            send=self.collector.send,
            fake=True,
        )

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self._temporary.cleanup()

    def run_command(self, cmd: str, **payload) -> None:
        self.daemon.handle_line(json.dumps({"cmd": cmd, "payload": payload}))

    def _meeting(self, name: str = "20260101_120000", **files: str) -> Path:
        directory = self.output_root / name
        directory.mkdir()
        (directory / "transcript_raw.md").write_text(
            "# Raw\n\nSe revisaron las ventas del trimestre.", encoding="utf-8"
        )
        for filename, content in files.items():
            (directory / filename).write_text(content, encoding="utf-8")
        return directory

    def test_writes_the_report_and_the_analysis_a_transcribed_meeting_lacks(self):
        directory = self._meeting()

        self.run_command("meetings.summarize", dir=directory.name)
        payload = self.collector.wait_for("summarize.complete")
        listed = self.collector.wait_for("meetings")["meetings"][0]

        self.assertTrue((directory / "meeting_report.md").is_file())
        self.assertTrue((directory / "meeting_analysis.md").is_file())
        self.assertEqual(sorted(payload["documents"]), ["meeting_analysis.md", "meeting_report.md"])
        self.assertTrue(listed["hasReport"])
        self.assertTrue(listed["hasAnalysis"])
        progress = [item["percent"] for item in self.collector.payloads("progress") if "percent" in item]
        self.assertIn(50.0, progress)
        self.assertEqual(progress[-1], 100.0)

    def test_writes_only_the_analysis_when_the_report_is_already_there(self):
        directory = self._meeting(**{"meeting_report.md": "# Mi informe escrito a mano\n"})

        self.run_command("meetings.summarize", dir=directory.name)
        payload = self.collector.wait_for("summarize.complete")

        self.assertEqual(payload["documents"], ["meeting_analysis.md"])
        self.assertEqual(
            (directory / "meeting_report.md").read_text(encoding="utf-8"),
            "# Mi informe escrito a mano\n",
        )

    def test_refuses_a_meeting_that_already_has_both_documents(self):
        directory = self._meeting(
            **{"meeting_report.md": "# Informe\n", "meeting_analysis.md": "# Analisis\n"}
        )

        self.run_command("meetings.summarize", dir=directory.name)

        self.assertIn("ya tiene informe", self.collector.payloads("failed")[-1]["message"])
        self.assertEqual(self.collector.payloads("summarize.complete"), [])

    def test_refuses_a_meeting_without_a_transcript(self):
        directory = self.output_root / "20260102_090000"
        directory.mkdir()

        self.run_command("meetings.summarize", dir=directory.name)

        self.assertIn("no tiene transcripcion", self.collector.payloads("failed")[-1]["message"])
        self.assertFalse((directory / "meeting_report.md").exists())

    def test_is_refused_while_the_engine_is_busy(self):
        directory = self._meeting()
        self.daemon.set_state("processing", "TRANSCRIBIENDO", "Transcribiendo...", "transcribing")

        self.run_command("meetings.summarize", dir=directory.name)

        self.assertIn("Espera a que termine", self.collector.payloads("failed")[-1]["message"])
        self.assertFalse((directory / "meeting_report.md").exists())


class DaemonFileTranscriptionTests(unittest.TestCase):
    """``files.transcribe`` on a loose file, with the fake engine."""

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        self.collector = _Collector()
        self.daemon = MeetingDaemon(
            config=AppConfig(output_root=self.root / "outputs", enable_diarization=False),
            send=self.collector.send,
            fake=True,
        )

    def tearDown(self) -> None:
        self.daemon.shutdown()
        self._temporary.cleanup()

    def run_command(self, cmd: str, **payload) -> None:
        self.daemon.handle_line(json.dumps({"cmd": cmd, "payload": payload}))

    def _drop_file(self, name: str = "entrevista.mp3") -> Path:
        source = self.root / name
        source.write_bytes(b"\x00" * 128)
        return source

    def test_writes_the_requested_format_and_reports_the_progress(self):
        source = self._drop_file()

        self.run_command("files.transcribe", path=str(source), format="json", outputDir=str(self.root / "out"))

        complete = self.collector.wait_for("files.complete", timeout=20.0)
        output = Path(complete["output"])
        self.assertEqual(output.name, "entrevista_transcription.json")
        self.assertTrue(output.is_file())
        self.assertEqual(complete["format"], "json")
        self.assertEqual(complete["source"], str(source))
        self.assertIn("Se revisaron las ventas del trimestre", complete["text"])
        self.assertTrue(self.collector.payloads("files.progress"))
        self.assertEqual(self.daemon.state, "idle")

    def test_writes_subtitles_with_the_fake_segments(self):
        source = self._drop_file("clase.wav")

        self.run_command("files.transcribe", path=str(source), format="srt", outputDir=str(self.root / "out"))

        complete = self.collector.wait_for("files.complete", timeout=20.0)
        body = Path(complete["output"]).read_text(encoding="utf-8")
        self.assertIn("00:00:00,000 --> 00:00:02,000", body)
        self.assertIn("Se revisaron las ventas del trimestre", body)

    def test_rejects_an_unsupported_file_without_touching_the_engine(self):
        notes = self.root / "notas.txt"
        notes.write_text("hola", encoding="utf-8")

        self.run_command("files.transcribe", path=str(notes), format="txt")

        self.assertIn("Formato no compatible", self.collector.payloads("failed")[-1]["message"])
        self.assertEqual(self.collector.payloads("files.complete"), [])

    def test_rejects_an_unknown_output_format_and_a_missing_path(self):
        self.run_command("files.transcribe", path=str(self._drop_file()), format="docx")
        self.assertIn("Formato de salida desconocido", self.collector.payloads("failed")[-1]["message"])

        self.run_command("files.transcribe", format="txt")
        self.assertIn("necesita la ruta", self.collector.payloads("failed")[-1]["message"])


class DaemonPathTests(unittest.TestCase):
    def test_meeting_path_refuses_names_outside_the_output_root(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            root = Path(temporary_dir)
            for name in ("../escape", "sub/dir", "", None, ".."):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    meeting_path(root, name)

    def test_meeting_path_requires_an_existing_folder(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            root = Path(temporary_dir)
            (root / "20260101_120000").mkdir()

            self.assertEqual(meeting_path(root, "20260101_120000"), root / "20260101_120000")
            with self.assertRaises(ValueError):
                meeting_path(root, "20260101_120001")


class DaemonStdoutTests(unittest.TestCase):
    """stdout must carry protocol frames only; every log line goes to stderr."""

    def test_selftest_prints_only_json_frames(self):
        completed = subprocess.run(
            [sys.executable, str(Path(meik_daemon.__file__).resolve()), "--fake", "--selftest"],
            cwd=Path(meik_daemon.__file__).resolve().parent,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
            check=False,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        lines = [line for line in completed.stdout.splitlines() if line.strip()]
        self.assertEqual([json.loads(line)["event"] for line in lines], ["ready", "devices"])


if __name__ == "__main__":
    unittest.main()
