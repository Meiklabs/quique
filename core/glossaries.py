"""Per-client glossaries, and the rule that decides which one a meeting uses.

The general glossary is the file the app has always edited: the words every
meeting gets. On top of it, a client glossary —minería, salmonicultura, Andesur—
is a second list that only applies to the meetings about that client.

They are linked by the only thing the user already types: the **tag**. A glossary
carries the tag it answers to, and a meeting inherits every glossary whose tag is
one of its own. Nothing else to configure, and the tag is visible in the library.
"""

from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from core.config import GlossaryEntry, glossary_path

logger = logging.getLogger(__name__)

GLOSSARIES_FILENAME = "glossaries.json"
MAX_GLOSSARIES = 40
MAX_NAME_LENGTH = 40
MAX_ENTRIES = 500


def _fold(value: str) -> str:
    """Case- and accent-insensitive, so "Minería" and "mineria" are the same tag."""

    decomposed = unicodedata.normalize("NFD", value)
    return "".join(char for char in decomposed if unicodedata.category(char) != "Mn").casefold().strip()


def slugify(name: str) -> str:
    """A stable id for a glossary, derived from the name the user typed."""

    folded = _fold(name)
    slug = re.sub(r"[^a-z0-9]+", "-", folded).strip("-")
    return slug or "glosario"


@dataclass(frozen=True)
class ClientGlossary:
    """One client's vocabulary, and the tag that ties it to its meetings."""

    id: str
    name: str
    #: The meeting tag that activates it. Empty means "never on its own".
    tag: str = ""
    entries: tuple[GlossaryEntry, ...] = ()

    def to_payload(self) -> dict[str, object]:
        return {
            "id": self.id,
            "name": self.name,
            "tag": self.tag,
            "entries": [
                {"term": entry.term, "variants": list(entry.variants)} for entry in self.entries
            ],
        }


@dataclass
class GlossaryBook:
    """The client glossaries, as one editable list."""

    glossaries: list[ClientGlossary] = field(default_factory=list)

    def to_payload(self) -> dict[str, object]:
        return {"glossaries": [glossary.to_payload() for glossary in self.glossaries]}


def glossaries_path(general: Path | None = None) -> Path:
    """The book lives next to the general glossary, wherever that one is."""

    return (general or glossary_path()).parent / GLOSSARIES_FILENAME


def _entries_from_payload(raw: object) -> tuple[GlossaryEntry, ...]:
    if not isinstance(raw, list):
        return ()
    entries: list[GlossaryEntry] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        term = item.get("term")
        if not isinstance(term, str) or not term.strip():
            continue
        variants = item.get("variants")
        parsed = (
            tuple(value.strip() for value in variants if isinstance(value, str) and value.strip())
            if isinstance(variants, list)
            else ()
        )
        entries.append(GlossaryEntry(term.strip(), parsed))
    return tuple(entries)


def load_glossaries(path: Path | None = None) -> list[ClientGlossary]:
    """Read the book, tolerating a missing or hand-broken file."""

    target = path or glossaries_path()
    if not target.is_file():
        return []
    try:
        raw = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        logger.warning("Could not read %s: %s", target, exc)
        return []
    items = raw.get("glossaries") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return []

    glossaries: list[ClientGlossary] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        identifier = item.get("id")
        tag = item.get("tag")
        glossaries.append(
            ClientGlossary(
                id=identifier.strip() if isinstance(identifier, str) and identifier.strip() else slugify(name),
                name=name.strip(),
                tag=tag.strip() if isinstance(tag, str) else "",
                entries=_entries_from_payload(item.get("entries")),
            )
        )
    return glossaries


def normalize_glossaries(items: Iterable[ClientGlossary]) -> list[ClientGlossary]:
    """Clean what is about to be saved, or explain why it cannot be.

    Two glossaries answering to the same tag would make the meeting's vocabulary
    depend on the order of a list, so the tag has to be unique.
    """

    cleaned: list[ClientGlossary] = []
    seen_tags: dict[str, str] = {}
    seen_ids: set[str] = set()
    for item in items:
        name = " ".join(item.name.split())
        if not name:
            raise ValueError("Un glosario necesita un nombre.")
        if len(name) > MAX_NAME_LENGTH:
            raise ValueError(f"El nombre del glosario es demasiado largo: {name[:40]}…")
        identifier = item.id.strip() or slugify(name)
        if identifier in seen_ids:
            raise ValueError(f"Hay dos glosarios con el mismo identificador: {identifier}")
        seen_ids.add(identifier)

        tag = " ".join(item.tag.split())
        if tag:
            key = _fold(tag)
            if key in seen_tags:
                raise ValueError(
                    f"Los glosarios {seen_tags[key]} y {name} responden a la misma etiqueta: {tag}"
                )
            seen_tags[key] = name

        entries: list[GlossaryEntry] = []
        seen_terms: dict[str, str] = {}
        for entry in item.entries:
            term = " ".join(entry.term.split())
            if not term:
                continue
            if "|" in term or "," in term:
                raise ValueError(f"Un término no puede llevar '|' ni ',': {term}")
            key = term.casefold()
            if key in seen_terms:
                raise ValueError(f"Término repetido en {name}: {term}")
            seen_terms[key] = term
            variants = tuple(
                variant for variant in (" ".join(value.split()) for value in entry.variants) if variant
            )
            if any("|" in variant or "," in variant for variant in variants):
                raise ValueError(f"Una variante no puede llevar '|' ni ',': {term}")
            entries.append(GlossaryEntry(term, variants))
        if len(entries) > MAX_ENTRIES:
            raise ValueError(f"{name} tiene demasiados términos (máximo {MAX_ENTRIES}).")
        cleaned.append(ClientGlossary(id=identifier, name=name, tag=tag, entries=tuple(entries)))

    if len(cleaned) > MAX_GLOSSARIES:
        raise ValueError(f"No se pueden tener más de {MAX_GLOSSARIES} glosarios.")
    return cleaned


def save_glossaries(items: Iterable[ClientGlossary], path: Path | None = None) -> Path:
    """Write the book atomically; nothing is replaced unless it all validates."""

    target = path or glossaries_path()
    clean = normalize_glossaries(items)
    payload = json.dumps(GlossaryBook(glossaries=clean).to_payload(), ensure_ascii=False, indent=2) + "\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f"{target.name}.tmp")
    try:
        temporary.write_text(payload, encoding="utf-8")
        os.replace(temporary, target)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise
    return target


def matching_glossaries(tags: Iterable[str], book: Iterable[ClientGlossary]) -> list[ClientGlossary]:
    """The glossaries a meeting with these tags inherits, in book order."""

    wanted = {_fold(tag) for tag in tags if tag.strip()}
    if not wanted:
        return []
    return [glossary for glossary in book if glossary.tag and _fold(glossary.tag) in wanted]


def merge_entries(groups: Iterable[Iterable[GlossaryEntry]]) -> list[GlossaryEntry]:
    """One list out of many, first term wins and the variants are kept together."""

    merged: dict[str, GlossaryEntry] = {}
    for group in groups:
        for entry in group:
            key = entry.term.casefold()
            found = merged.get(key)
            if found is None:
                merged[key] = entry
                continue
            variants = tuple(dict.fromkeys((*found.variants, *entry.variants)))
            merged[key] = GlossaryEntry(found.term, variants)
    return list(merged.values())


def glossary_prompt(entries: Iterable[GlossaryEntry]) -> str:
    """The line Whisper receives: only the canonical terms, comma separated."""

    terms = [entry.term for entry in entries]
    return ", ".join(terms) + "." if terms else ""
