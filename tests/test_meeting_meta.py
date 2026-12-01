"""``meeting.json``: what the user decides about a meeting."""

import json
import tempfile
import unittest
from pathlib import Path

from core.meeting_meta import (
    LOCAL_USER_ID,
    MAX_NOTES_LENGTH,
    MAX_TAGS,
    MAX_TAG_LENGTH,
    MEETING_META_FILENAME,
    known_tags,
    load_meeting_meta,
    normalize_tags,
    set_meeting_notes,
    set_meeting_tags,
)


class NormalizeTagsTests(unittest.TestCase):
    def test_trims_and_collapses_the_inner_whitespace(self):
        self.assertEqual(normalize_tags(["  Minería   norte "]), ["Minería norte"])

    def test_drops_the_duplicates_keeping_the_first_spelling(self):
        self.assertEqual(normalize_tags(["Andesur", "andesur", "ANDESUR"]), ["Andesur"])

    def test_keeps_the_order_the_user_typed(self):
        self.assertEqual(normalize_tags(["b", "a", "c"]), ["b", "a", "c"])

    def test_ignores_empty_values_and_anything_that_is_not_text(self):
        self.assertEqual(normalize_tags(["", "   ", None, 7, "cliente"]), ["cliente"])

    def test_returns_nothing_for_something_that_is_not_a_list(self):
        self.assertEqual(normalize_tags("cliente"), [])
        self.assertEqual(normalize_tags(None), [])

    def test_refuses_a_tag_that_is_too_long(self):
        with self.assertRaises(ValueError):
            normalize_tags(["x" * (MAX_TAG_LENGTH + 1)])

    def test_refuses_more_tags_than_a_meeting_can_hold(self):
        with self.assertRaises(ValueError):
            normalize_tags([f"tag-{index}" for index in range(MAX_TAGS + 1)])

    def test_keeps_exactly_the_maximum(self):
        tags = [f"tag-{index}" for index in range(MAX_TAGS)]
        self.assertEqual(len(normalize_tags(tags)), MAX_TAGS)


class MeetingMetaFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        self.meeting = self.root / "20260101_120000"
        self.meeting.mkdir()

    def tearDown(self) -> None:
        self._temporary.cleanup()

    def test_a_meeting_without_the_file_has_no_tags(self):
        meta = load_meeting_meta(self.meeting)
        self.assertEqual(meta.tags, [])
        self.assertEqual(meta.user_id, LOCAL_USER_ID)

    def test_saving_and_reading_gives_back_the_same_tags(self):
        set_meeting_tags(self.meeting, ["Andesur", "Minería"])

        self.assertEqual(load_meeting_meta(self.meeting).tags, ["Andesur", "Minería"])

    def test_the_file_names_the_user_it_belongs_to(self):
        set_meeting_tags(self.meeting, ["Andesur"])
        raw = json.loads((self.meeting / MEETING_META_FILENAME).read_text(encoding="utf-8"))

        self.assertEqual(raw["user_id"], LOCAL_USER_ID)
        self.assertEqual(raw["tags"], ["Andesur"])

    def test_saving_leaves_no_temporary_file_behind(self):
        set_meeting_tags(self.meeting, ["Andesur"])

        names = sorted(path.name for path in self.meeting.iterdir())
        self.assertEqual(names, [MEETING_META_FILENAME])

    def test_clearing_the_tags_leaves_an_empty_list(self):
        set_meeting_tags(self.meeting, ["Andesur"])
        set_meeting_tags(self.meeting, [])

        self.assertEqual(load_meeting_meta(self.meeting).tags, [])

    def test_a_hand_broken_file_is_treated_as_a_meeting_without_tags(self):
        (self.meeting / MEETING_META_FILENAME).write_text("{no es json", encoding="utf-8")

        self.assertEqual(load_meeting_meta(self.meeting).tags, [])

    def test_a_file_with_a_json_list_instead_of_an_object_is_ignored(self):
        (self.meeting / MEETING_META_FILENAME).write_text('["Andesur"]', encoding="utf-8")

        self.assertEqual(load_meeting_meta(self.meeting).tags, [])

    def test_tags_that_are_no_longer_valid_do_not_break_the_read(self):
        payload = {"user_id": LOCAL_USER_ID, "tags": ["x" * (MAX_TAG_LENGTH + 1)]}
        (self.meeting / MEETING_META_FILENAME).write_text(json.dumps(payload), encoding="utf-8")

        self.assertEqual(load_meeting_meta(self.meeting).tags, [])


class KnownTagsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        for name in ("20260101_120000", "20260102_120000", "20260103_120000"):
            (self.root / name).mkdir()

    def tearDown(self) -> None:
        self._temporary.cleanup()

    def test_counts_each_tag_once_per_meeting_and_puts_the_most_used_first(self):
        set_meeting_tags(self.root / "20260101_120000", ["Andesur", "minería"])
        set_meeting_tags(self.root / "20260102_120000", ["Andesur"])
        set_meeting_tags(self.root / "20260103_120000", ["Delta"])

        self.assertEqual(known_tags(self.root), ["Andesur", "Delta", "minería"])

    def test_ignores_the_files_that_are_not_folders(self):
        (self.root / "notas.txt").write_text("hola", encoding="utf-8")

        self.assertEqual(known_tags(self.root), [])

    def test_an_output_root_that_does_not_exist_yet_has_no_tags(self):
        self.assertEqual(known_tags(self.root / "todavía-no"), [])


class NotesFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        self.meeting = self.root / "20260101_120000"
        self.meeting.mkdir()

    def tearDown(self) -> None:
        self._temporary.cleanup()

    def test_a_meeting_without_the_file_has_no_notes(self):
        self.assertEqual(load_meeting_meta(self.meeting).notes, "")

    def test_notes_round_trip_with_their_line_breaks_and_markdown(self):
        text = "## Pendientes\n\n- Llamar a Camila\n- Enviar el presupuesto\n"
        set_meeting_notes(self.meeting, text)

        self.assertEqual(load_meeting_meta(self.meeting).notes, text)

    def test_saving_notes_keeps_the_tags(self):
        set_meeting_tags(self.meeting, ["Andesur"])

        set_meeting_notes(self.meeting, "Una nota")

        self.assertEqual(load_meeting_meta(self.meeting).tags, ["Andesur"])
        self.assertEqual(load_meeting_meta(self.meeting).notes, "Una nota")

    def test_saving_tags_keeps_the_notes(self):
        set_meeting_notes(self.meeting, "Una nota")

        set_meeting_tags(self.meeting, ["Andesur"])

        self.assertEqual(load_meeting_meta(self.meeting).notes, "Una nota")

    def test_windows_line_endings_are_normalised(self):
        set_meeting_notes(self.meeting, "una\r\ndos\r\ntres")

        self.assertEqual(load_meeting_meta(self.meeting).notes, "una\ndos\ntres")

    def test_notes_that_are_too_long_are_refused(self):
        with self.assertRaises(ValueError):
            set_meeting_notes(self.meeting, "x" * (MAX_NOTES_LENGTH + 1))

    def test_notes_that_are_not_text_are_refused(self):
        with self.assertRaises(ValueError):
            set_meeting_notes(self.meeting, 42)  # type: ignore[arg-type]

    def test_a_file_with_notes_of_the_wrong_type_ignores_them(self):
        (self.meeting / MEETING_META_FILENAME).write_text(
            json.dumps({"user_id": LOCAL_USER_ID, "tags": ["Delta"], "notes": 7}), encoding="utf-8"
        )

        meta = load_meeting_meta(self.meeting)

        self.assertEqual(meta.notes, "")
        self.assertEqual(meta.tags, ["Delta"])

    def test_a_file_written_before_notes_existed_still_reads(self):
        (self.meeting / MEETING_META_FILENAME).write_text(
            json.dumps({"user_id": LOCAL_USER_ID, "tags": ["Delta"]}), encoding="utf-8"
        )

        self.assertEqual(load_meeting_meta(self.meeting).notes, "")


if __name__ == "__main__":
    unittest.main()
