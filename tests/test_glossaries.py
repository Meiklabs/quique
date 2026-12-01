"""Client glossaries: the words a meeting about one client has to recognise."""

import json
import tempfile
import unittest
from pathlib import Path

from core.config import GlossaryEntry
from core.glossaries import (
    MAX_GLOSSARIES,
    ClientGlossary,
    glossary_prompt,
    glossaries_path,
    load_glossaries,
    matching_glossaries,
    merge_entries,
    normalize_glossaries,
    save_glossaries,
    slugify,
)

MINERIA = ClientGlossary(
    id="mineria",
    name="Minería",
    tag="Minería",
    entries=(GlossaryEntry("Andesur", ("andes sur",)), GlossaryEntry("pique")),
)
SALMON = ClientGlossary(
    id="salmonicultura",
    name="Salmonicultura",
    tag="Salmon",
    entries=(GlossaryEntry("smoltificación"),),
)


class SlugTests(unittest.TestCase):
    def test_makes_an_id_out_of_the_name(self):
        self.assertEqual(slugify("Minería del norte"), "mineria-del-norte")

    def test_never_returns_an_empty_id(self):
        self.assertEqual(slugify("!!! "), "glosario")


class BookFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self._temporary.name)
        self.target = self.directory / "glossaries.json"

    def tearDown(self) -> None:
        self._temporary.cleanup()

    def test_a_missing_file_is_an_empty_book(self):
        self.assertEqual(load_glossaries(self.target), [])

    def test_the_book_round_trips(self):
        save_glossaries([MINERIA, SALMON], self.target)

        loaded = load_glossaries(self.target)

        self.assertEqual([item.name for item in loaded], ["Minería", "Salmonicultura"])
        self.assertEqual(loaded[0].entries[0], GlossaryEntry("Andesur", ("andes sur",)))

    def test_the_book_lives_next_to_the_general_glossary(self):
        self.assertEqual(
            glossaries_path(self.directory / "whisper_glossary.txt"),
            self.directory / "glossaries.json",
        )

    def test_a_broken_file_is_an_empty_book(self):
        self.target.write_text("{no es json", encoding="utf-8")

        self.assertEqual(load_glossaries(self.target), [])

    def test_saving_leaves_no_temporary_file(self):
        save_glossaries([MINERIA], self.target)

        self.assertEqual(sorted(path.name for path in self.directory.iterdir()), ["glossaries.json"])

    def test_a_glossary_without_an_id_gets_one_from_its_name(self):
        save_glossaries([ClientGlossary(id="", name="Minería del norte")], self.target)

        self.assertEqual(json.loads(self.target.read_text(encoding="utf-8"))["glossaries"][0]["id"], "mineria-del-norte")


class NormalizeTests(unittest.TestCase):
    def test_trims_the_name_and_the_tag(self):
        cleaned = normalize_glossaries([ClientGlossary(id="a", name="  Minería  ", tag="  Minería ")])

        self.assertEqual(cleaned[0].name, "Minería")
        self.assertEqual(cleaned[0].tag, "Minería")

    def test_refuses_two_glossaries_for_the_same_tag(self):
        with self.assertRaisesRegex(ValueError, "misma etiqueta"):
            normalize_glossaries(
                [
                    ClientGlossary(id="a", name="Minería", tag="Delta"),
                    ClientGlossary(id="b", name="Minería 2", tag="delta"),
                ]
            )

    def test_refuses_two_glossaries_with_the_same_id(self):
        with self.assertRaisesRegex(ValueError, "mismo identificador"):
            normalize_glossaries(
                [ClientGlossary(id="x", name="Uno"), ClientGlossary(id="x", name="Dos")]
            )

    def test_refuses_the_same_term_twice_inside_one_glossary(self):
        with self.assertRaisesRegex(ValueError, "repetido"):
            normalize_glossaries(
                [
                    ClientGlossary(
                        id="a", name="Uno", entries=(GlossaryEntry("Andesur"), GlossaryEntry("andesur"))
                    )
                ]
            )

    def test_refuses_a_term_with_a_separator(self):
        with self.assertRaisesRegex(ValueError, "'\\|'"):
            normalize_glossaries([ClientGlossary(id="a", name="Uno", entries=(GlossaryEntry("a|b"),))])

    def test_refuses_a_glossary_without_a_name(self):
        with self.assertRaisesRegex(ValueError, "nombre"):
            normalize_glossaries([ClientGlossary(id="a", name="   ")])

    def test_refuses_more_glossaries_than_the_book_holds(self):
        many = [ClientGlossary(id=f"g{index}", name=f"G{index}") for index in range(MAX_GLOSSARIES + 1)]

        with self.assertRaisesRegex(ValueError, "más de"):
            normalize_glossaries(many)

    def test_a_glossary_without_a_tag_is_kept_but_never_applies_on_its_own(self):
        cleaned = normalize_glossaries([ClientGlossary(id="a", name="Suelto", tag="")])

        self.assertEqual(cleaned[0].tag, "")
        self.assertEqual(matching_glossaries(["Suelto"], cleaned), [])


class MatchingTests(unittest.TestCase):
    def test_a_meeting_inherits_the_glossary_of_its_tag(self):
        found = matching_glossaries(["Minería"], [MINERIA, SALMON])

        self.assertEqual([item.id for item in found], ["mineria"])

    def test_the_tag_matches_without_case_or_accents(self):
        self.assertEqual([item.id for item in matching_glossaries(["mineria"], [MINERIA])], ["mineria"])

    def test_a_meeting_with_two_tags_inherits_both_glossaries(self):
        found = matching_glossaries(["Minería", "Salmon"], [MINERIA, SALMON])

        self.assertEqual([item.id for item in found], ["mineria", "salmonicultura"])

    def test_a_meeting_without_matching_tags_inherits_nothing(self):
        self.assertEqual(matching_glossaries(["Delta"], [MINERIA, SALMON]), [])

    def test_a_meeting_without_tags_inherits_nothing(self):
        self.assertEqual(matching_glossaries([], [MINERIA, SALMON]), [])

    def test_an_empty_tag_never_matches(self):
        loose = ClientGlossary(id="a", name="Suelto", tag="")

        self.assertEqual(matching_glossaries([""], [loose]), [])


class MergeTests(unittest.TestCase):
    def test_the_first_list_wins_and_the_variants_are_joined(self):
        merged = merge_entries(
            [
                [GlossaryEntry("Andesur", ("andes sur",))],
                [GlossaryEntry("andesur", ("andesul",)), GlossaryEntry("Norte")],
            ]
        )

        self.assertEqual(
            merged,
            [GlossaryEntry("Andesur", ("andes sur", "andesul")), GlossaryEntry("Norte")],
        )

    def test_nothing_merged_is_nothing(self):
        self.assertEqual(merge_entries([]), [])

    def test_the_prompt_lists_only_the_canonical_terms(self):
        self.assertEqual(glossary_prompt([GlossaryEntry("Andesur", ("andes sur",)), GlossaryEntry("Delta")]), "Andesur, Delta.")

    def test_an_empty_glossary_gives_no_prompt_at_all(self):
        self.assertEqual(glossary_prompt([]), "")


if __name__ == "__main__":
    unittest.main()
