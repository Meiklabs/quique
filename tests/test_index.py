"""The search index: what it reads from a folder and what it answers."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.index import (
    INDEX_DIRECTORY,
    INDEX_FILENAME,
    IndexUnavailable,
    MeetingIndex,
    match_expression,
    parse_segments,
)
from core.meeting_meta import set_meeting_notes

TIMED = """# Timestamped Transcript

**00:00:05 - 00:00:09** **[Yo]** Cerramos el trimestre con tres clientes nuevos.

**00:12:30 - 00:12:44** **[Participante 1]** La renovación de Andesur queda para la primera semana de enero.

**00:12:45 - 00:12:50** **[Participante 1]** La minería del norte sigue en pie.
"""

PLAIN = """# Raw Meeting Transcript

**Date:** `2026-11-26`
**Audio:** `meeting_audio.wav`

---

[Yo] Estoy aquí en un co-work.
[Participante 1] Revisamos las ventas del trimestre y la renovación de Andesur.
"""


class ParseSegmentsTests(unittest.TestCase):
    def test_keeps_the_minute_of_every_timed_line(self):
        segments = parse_segments(TIMED)

        self.assertEqual(len(segments), 3)
        self.assertEqual(segments[1].start_seconds, 750.0)
        self.assertEqual(segments[1].speaker, "Participante 1")
        self.assertIn("Andesur", segments[1].text)

    def test_reads_a_plain_transcript_without_a_minute(self):
        segments = parse_segments(PLAIN)

        self.assertEqual([segment.speaker for segment in segments], ["Yo", "Participante 1"])
        self.assertTrue(all(segment.start_seconds is None for segment in segments))

    def test_never_indexes_the_heading_or_the_metadata_block(self):
        texts = " ".join(segment.text for segment in parse_segments(PLAIN))

        self.assertNotIn("Raw Meeting Transcript", texts)
        self.assertNotIn("meeting_audio.wav", texts)
        self.assertNotIn("Date:", texts)

    def test_ignores_the_separator_and_the_blank_lines(self):
        self.assertNotIn("---", [segment.text for segment in parse_segments(PLAIN)])

    def test_a_timed_line_without_a_speaker_is_still_a_segment(self):
        segments = parse_segments("**00:00:01 - 00:00:02** Nadie dijo quién hablaba.")

        self.assertEqual(segments[0].speaker, "")
        self.assertIn("Nadie dijo", segments[0].text)

    def test_an_empty_transcript_has_no_segments(self):
        self.assertEqual(parse_segments(""), [])


class MatchExpressionTests(unittest.TestCase):
    def test_turns_words_into_prefixes_joined_by_and(self):
        self.assertEqual(match_expression("renovacion andesur"), '"renovacion"* AND "andesur"*')

    def test_drops_a_single_letter_that_would_match_everything(self):
        self.assertEqual(match_expression("a andesur"), '"andesur"*')

    def test_cannot_be_used_to_write_fts5_syntax(self):
        expression = match_expression('renovacion" OR NEAR( *')

        # Every term is quoted, so an operator the user types is searched as a
        # word instead of being executed.
        self.assertIsNotNone(expression)
        self.assertRegex(expression or "", r'^(?:"[^"]+"\*)(?: AND "[^"]+"\*)*$')

    def test_a_query_with_no_usable_word_is_answered_with_nothing(self):
        self.assertIsNone(match_expression(""))
        self.assertIsNone(match_expression("  . . "))
        self.assertIsNone(match_expression("a b c"))


class IndexTestCase(unittest.TestCase):
    """One temporary output root with the folders a query needs."""

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        self.index = MeetingIndex(self.root)

    def tearDown(self) -> None:
        self.index.close()
        self._temporary.cleanup()

    def meeting(self, name: str, content: str, filename: str = "transcript_segments.md") -> Path:
        directory = self.root / name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / filename).write_text(content, encoding="utf-8")
        return directory


class SyncTests(IndexTestCase):
    def test_indexes_every_meeting_with_a_transcript(self):
        self.meeting("20261126_091017", TIMED)
        self.meeting("20261124_100000", PLAIN, filename="transcript_raw.md")

        report = self.index.sync()

        self.assertEqual(report.indexed, 2)
        self.assertEqual(self.index.stats(), {"meetings": 2, "segments": 5})

    def test_skips_a_folder_without_a_transcript(self):
        (self.root / "20261120_083348").mkdir()

        self.assertEqual(self.index.sync().indexed, 0)

    def test_a_second_sync_does_no_work_when_nothing_changed(self):
        self.meeting("20261126_091017", TIMED)
        self.index.sync()

        report = self.index.sync()

        self.assertFalse(report.changed)

    def test_a_rewritten_transcript_is_indexed_again(self):
        directory = self.meeting("20261126_091017", TIMED)
        self.index.sync()
        (directory / "transcript_segments.md").write_text(
            TIMED + "\n**00:20:00 - 00:20:03** **[Yo]** Un cierre distinto.\n", encoding="utf-8"
        )

        report = self.index.sync()

        self.assertEqual(report.refreshed, 1)
        self.assertEqual(self.index.stats()["segments"], 4)

    def test_a_deleted_folder_leaves_no_rows_behind(self):
        directory = self.meeting("20261126_091017", TIMED)
        self.index.sync()
        for path in directory.iterdir():
            path.unlink()
        directory.rmdir()

        report = self.index.sync()

        self.assertEqual(report.removed, 1)
        self.assertEqual(self.index.stats(), {"meetings": 0, "segments": 0})

    def test_the_timed_transcript_wins_over_the_raw_one(self):
        directory = self.meeting("20261126_091017", TIMED)
        (directory / "transcript_raw.md").write_text(PLAIN, encoding="utf-8")

        self.index.sync()

        hit = self.index.search("andesur")[0]
        self.assertEqual(hit.start_seconds, 750.0)

    def test_the_corrected_copy_is_preferred_when_there_are_no_timings(self):
        directory = self.meeting("20261124_100000", PLAIN, filename="transcript_cleaned.md")

        self.index.sync()

        self.assertEqual(self.index.search("andesur")[0].dir, directory.name)

    def test_the_index_can_be_thrown_away_and_rebuilt(self):
        self.meeting("20261126_091017", TIMED)
        self.index.sync()
        self.index.close()
        (self.root / INDEX_DIRECTORY / INDEX_FILENAME).unlink()

        with MeetingIndex(self.root) as rebuilt:
            self.assertEqual(rebuilt.sync().indexed, 1)
            self.assertEqual(len(rebuilt.search("renovacion")), 1)

    def test_lives_under_the_hidden_folder_of_the_output_root(self):
        self.meeting("20261126_091017", TIMED)

        self.index.sync()

        self.assertEqual(self.index.database_path, self.root / INDEX_DIRECTORY / INDEX_FILENAME)
        self.assertTrue(self.index.database_path.is_file())

    def test_an_output_root_that_does_not_exist_yet_indexes_nothing(self):
        empty = MeetingIndex(self.root / "todavía-no")

        try:
            self.assertEqual(empty.sync().indexed, 0)
        finally:
            empty.close()


class SearchTests(IndexTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.meeting("20261126_091017", TIMED)
        self.meeting("20261124_100000", PLAIN, filename="transcript_raw.md")
        self.index.sync()

    def test_finds_the_word_inside_a_transcript(self):
        hits = self.index.search("andesur")

        self.assertEqual({hit.dir for hit in hits}, {"20261126_091017", "20261124_100000"})

    def test_a_partial_word_finds_the_meeting(self):
        self.assertTrue(self.index.search("renov"))

    def test_ignores_accents_in_both_directions(self):
        self.assertTrue(self.index.search("mineria"))
        self.assertTrue(self.index.search("minería"))

    def test_returns_the_minute_of_the_match(self):
        hit = next(item for item in self.index.search("enero"))

        self.assertEqual(hit.start_seconds, 750.0)
        self.assertEqual(hit.speaker, "Participante 1")

    def test_the_snippet_marks_the_words_that_matched(self):
        hit = self.index.search("andesur")[0]

        self.assertIn("«", hit.snippet)
        self.assertIn("»", hit.snippet)

    def test_counts_the_segments_that_matched_in_one_meeting(self):
        hit = next(item for item in self.index.search("renovacion") if item.dir == "20261126_091017")

        self.assertEqual(hit.matches, 1)

    def test_every_word_has_to_be_there(self):
        self.assertTrue(self.index.search("renovacion enero"))
        self.assertEqual(self.index.search("renovacion pensiones"), [])

    def test_a_meeting_can_be_left_out_of_the_answer(self):
        hits = self.index.search("andesur", dirs=["20261124_100000"])

        self.assertEqual([hit.dir for hit in hits], ["20261124_100000"])

    def test_a_word_nobody_said_finds_nothing(self):
        self.assertEqual(self.index.search("salmonicultura"), [])

    def test_an_empty_query_answers_without_touching_the_database(self):
        self.assertEqual(self.index.search(""), [])

    def test_a_query_full_of_operators_is_just_words(self):
        # "OR" and "NEAR" are searched as words, so nothing matches — and, more to
        # the point, nothing raises and nothing returns the whole library.
        self.assertEqual(self.index.search('andesur" OR NEAR( *'), [])

    def test_forgets_one_meeting_without_rebuilding_the_rest(self):
        self.index.forget("20261124_100000")

        hits = self.index.search("andesur")

        self.assertEqual([hit.dir for hit in hits], ["20261126_091017"])


class NotesIndexTests(IndexTestCase):
    """What the user writes about a meeting is searchable too."""

    def setUp(self) -> None:
        super().setUp()
        self.meeting("20261126_091017", TIMED)

    def write_notes(self, notes: str, name: str = "20261126_091017") -> Path:
        return set_meeting_notes(self.root / name, notes)

    def test_notes_reach_the_index(self):
        self.write_notes("Llamar a Camila por el presupuesto de marzo.")

        self.index.sync()

        hit = self.index.search("presupuesto")[0]
        self.assertEqual(hit.dir, "20261126_091017")
        self.assertEqual(hit.kind, "notes")
        self.assertIsNone(hit.start_seconds)

    def test_a_meeting_with_notes_and_no_transcript_is_indexed(self):
        (self.root / "20261120_083348").mkdir()
        self.write_notes("Pendiente el contrato.", name="20261120_083348")

        report = self.index.sync()

        self.assertEqual(report.indexed, 2)
        self.assertEqual(self.index.search("contrato")[0].dir, "20261120_083348")

    def test_saving_notes_again_reindexes_that_meeting(self):
        self.write_notes("Pendiente la marcaalfa.")
        self.index.sync()

        self.write_notes("Cambiado a la marcabeta.")
        report = self.index.sync()

        self.assertEqual(report.refreshed, 1)
        self.assertTrue(self.index.search("marcabeta"))
        self.assertEqual(self.index.search("marcaalfa"), [])

    def test_clearing_the_notes_removes_them_from_the_index(self):
        self.write_notes("Hable con Camila del presupuesto.")
        self.index.sync()

        self.write_notes("")
        self.index.sync()

        self.assertEqual(self.index.search("presupuesto"), [])

    def test_the_transcript_keeps_being_searchable_next_to_the_notes(self):
        self.write_notes("Revisar el presupuesto.")

        self.index.sync()

        self.assertTrue(self.index.search("andesur"))
        self.assertTrue(self.index.search("presupuesto"))

    def test_an_index_from_an_older_schema_is_thrown_away_and_rebuilt(self):
        self.index.sync()
        self.index.close()
        connection = sqlite3.connect(str(self.root / INDEX_DIRECTORY / INDEX_FILENAME))
        connection.execute("UPDATE meta SET value = '1' WHERE key = 'schema_version'")
        connection.commit()
        connection.close()

        with MeetingIndex(self.root) as rebuilt:
            report = rebuilt.sync()
            self.assertEqual(report.indexed, 1)
            self.assertTrue(rebuilt.search("andesur"))


class IndexWithoutFts5Tests(unittest.TestCase):
    def test_a_sqlite_without_fts5_says_so_instead_of_crashing(self):
        with tempfile.TemporaryDirectory() as temporary:
            index = MeetingIndex(Path(temporary))
            try:
                with mock.patch.object(
                    index, "_create_schema", side_effect=sqlite3.OperationalError("no such module: fts5")
                ):
                    with self.assertRaises(IndexUnavailable):
                        _ = index.connection
            finally:
                index.close()


if __name__ == "__main__":
    unittest.main()
