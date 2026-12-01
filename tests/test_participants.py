"""Naming the voices of a meeting: `core.participants`."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from core.meeting_meta import load_meeting_meta
from core.participants import (
    SEGMENTS_JSON_FILENAME,
    ParticipantsError,
    list_speakers,
    rename_speakers,
    stale_documents,
    write_segments_json,
)

RAW = """# Raw Meeting Transcript

**Date:** `2026-11-26`

---

[Yo] Cerramos el trimestre.
[Participante 1] La renovación queda para enero.
[Participante 2] Yo me encargo del contrato.
[Participante 1] Perfecto.
"""

SEGMENTS = """# Timestamped Transcript

**00:00:05 - 00:00:09** **[Yo]** Cerramos el trimestre.

**00:00:10 - 00:00:20** **[Participante 1]** La renovación queda para enero.

**00:00:21 - 00:00:24** **[Participante 2]** Yo me encargo del contrato.

**00:00:25 - 00:00:26** **[Participante 1]** Perfecto.
"""


class ParticipantsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self._temporary.name)

    def tearDown(self) -> None:
        self._temporary.cleanup()

    def write(self, name: str, text: str) -> None:
        (self.directory / name).write_text(text, encoding="utf-8")

    def read(self, name: str) -> str:
        return (self.directory / name).read_text(encoding="utf-8-sig")

    def seed_legacy(self) -> None:
        self.write("transcript_raw.md", RAW)
        self.write("transcript_raw.txt", RAW.split("---\n\n", 1)[1])
        self.write("transcript_segments.md", SEGMENTS)

    def test_a_legacy_meeting_lists_its_voices_in_speaking_order_with_their_time(self):
        self.seed_legacy()

        speakers = list_speakers(self.directory)

        self.assertEqual([speaker.id for speaker in speakers], ["Yo", "Participante 1", "Participante 2"])
        self.assertEqual(speakers[1].segments, 2)
        self.assertEqual(speakers[1].seconds, 11.0)
        self.assertEqual(speakers[1].name, "")

    def test_renaming_rewrites_every_transcript_and_keeps_the_rest_of_the_file(self):
        self.seed_legacy()

        speakers = rename_speakers(self.directory, {"Participante 1": "Camila"})

        self.assertEqual(speakers[1].display, "Camila")
        self.assertIn("[Camila] La renovación queda para enero.", self.read("transcript_raw.md"))
        self.assertIn("[Camila] Perfecto.", self.read("transcript_raw.txt"))
        self.assertIn("**00:00:10 - 00:00:20** **[Camila]** La renovación", self.read("transcript_segments.md"))
        self.assertIn("**Date:** `2026-11-26`", self.read("transcript_raw.md"))
        self.assertIn("[Participante 2] Yo me encargo", self.read("transcript_raw.md"))
        self.assertEqual(load_meeting_meta(self.directory).participants, {"Participante 1": "Camila"})

    def test_two_voices_given_one_name_can_be_told_apart_again(self):
        self.seed_legacy()
        rename_speakers(self.directory, {"Participante 1": "Camila", "Participante 2": "Camila"})

        rename_speakers(self.directory, {"Participante 2": "Pedro"})

        raw = self.read("transcript_raw.md")
        self.assertIn("[Camila] La renovación", raw)
        self.assertIn("[Pedro] Yo me encargo", raw)
        self.assertIn("[Camila] Perfecto.", raw)

    def test_an_empty_name_gives_the_voice_its_label_back(self):
        self.seed_legacy()
        rename_speakers(self.directory, {"Participante 1": "Camila"})

        rename_speakers(self.directory, {"Participante 1": ""})

        self.assertIn("[Participante 1] Perfecto.", self.read("transcript_raw.md"))
        self.assertEqual(load_meeting_meta(self.directory).participants, {})

    def test_the_first_rename_fixes_the_ids_in_the_segments_json(self):
        self.seed_legacy()

        rename_speakers(self.directory, {"Participante 1": "Camila"})

        stored = json.loads((self.directory / SEGMENTS_JSON_FILENAME).read_text(encoding="utf-8"))
        self.assertEqual(stored["segments"][1]["speaker_id"], "Participante 1")
        self.assertEqual(list_speakers(self.directory)[1].id, "Participante 1")

    def test_the_transcriber_ids_are_used_when_the_json_exists(self):
        self.seed_legacy()
        write_segments_json(
            self.directory,
            [
                {"start": 5, "end": 9, "text": "Cerramos el trimestre.", "speaker": "Yo"},
                {"start": 10, "end": 20, "text": "La renovación queda para enero.", "speaker": "Participante 1", "speaker_id": "SPEAKER_01"},
                {"start": 21, "end": 24, "text": "Yo me encargo del contrato.", "speaker": "Participante 2", "speaker_id": "SPEAKER_00"},
                {"start": 25, "end": 26, "text": "Perfecto.", "speaker": "Participante 1", "speaker_id": "SPEAKER_01"},
            ],
        )

        rename_speakers(self.directory, {"SPEAKER_00": "Pedro"})

        self.assertIn("[Pedro] Yo me encargo", self.read("transcript_raw.md"))
        self.assertEqual(list_speakers(self.directory)[2].label, "Participante 2")

    def test_crlf_files_keep_their_line_endings(self):
        self.seed_legacy()
        (self.directory / "transcript_raw.txt").write_bytes(RAW.split("---\n\n", 1)[1].replace("\n", "\r\n").encode())

        rename_speakers(self.directory, {"Yo": "Ana"})

        data = (self.directory / "transcript_raw.txt").read_bytes()
        self.assertIn(b"[Ana] Cerramos el trimestre.\r\n", data)
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))

    def test_the_cleaned_copy_is_relabelled_by_name(self):
        self.seed_legacy()
        self.write("transcript_cleaned.md", "[Participante 1] La renovación, corregida.\n[Yo] Bien.\n")

        rename_speakers(self.directory, {"Participante 1": "Camila"})

        self.assertEqual(self.read("transcript_cleaned.md"), "[Camila] La renovación, corregida.\n[Yo] Bien.\n")

    def test_the_report_is_stale_after_a_rename(self):
        self.seed_legacy()
        self.write("meeting_report.md", "# Informe\n")
        self.assertEqual(stale_documents(self.directory), [])

        os.utime(self.directory / "meeting_report.md", (1, 1))
        rename_speakers(self.directory, {"Participante 1": "Camila"})

        self.assertEqual(stale_documents(self.directory), ["report"])

    def test_refuses_names_that_would_break_the_labels_and_unknown_voices(self):
        self.seed_legacy()

        with self.assertRaisesRegex(ParticipantsError, "corchetes"):
            rename_speakers(self.directory, {"Yo": "Ed [jefe]"})
        with self.assertRaisesRegex(ParticipantsError, "no tiene el hablante"):
            rename_speakers(self.directory, {"SPEAKER_09": "Nadie"})
        self.assertIn("[Yo] Cerramos", self.read("transcript_raw.md"))

    def test_a_meeting_without_transcript_has_nobody_to_name(self):
        with self.assertRaises(ParticipantsError):
            rename_speakers(self.directory, {"Yo": "Ana"})
        self.assertEqual(list_speakers(self.directory), [])


if __name__ == "__main__":
    unittest.main()
