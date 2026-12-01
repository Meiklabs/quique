"""A rebuildable search index over the meeting folders.

Searching used to mean reading every transcript on every keystroke: with a
hundred meetings of one hour that is hundreds of megabytes per query. The index
turns it into one SQLite `MATCH`.

It is **not** the source of truth. The folders are, and everything here can be
thrown away and rebuilt from them, which is why the file lives in
`outputs/.quique/index.db` and never holds anything that cannot be derived.

FTS5 is used through the `sqlite3` of the standard library — no native module to
recompile in Electron — with `remove_diacritics 2` so "mineria" finds "minería".
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from core.meeting_meta import MEETING_META_FILENAME, load_meeting_meta

logger = logging.getLogger(__name__)

INDEX_DIRECTORY = ".quique"
INDEX_FILENAME = "index.db"
SCHEMA_VERSION = "2"

#: One file per meeting, most useful first: the timed one, then the corrected
#: copy, then the raw transcript every meeting with audio eventually gets.
SOURCE_FILENAMES = ("transcript_segments.md", "transcript_cleaned.md", "transcript_raw.md")

#: Column order of the FTS table, which `snippet()` needs by index.
TEXT_COLUMN = 5

KIND_TRANSCRIPT = "transcript"
KIND_NOTES = "notes"

#: `**00:01:02 - 00:01:05** **[Yo]** texto`, as `core.transcriber` writes it.
TIMED_LINE = re.compile(
    r"^\*\*(?P<start>\d{1,2}:\d{2}:\d{2})\s*-\s*\d{1,2}:\d{2}:\d{2}\*\*\s*"
    r"(?:\*\*\[(?P<speaker>[^\]]{1,60})\]\*\*)?\s*(?P<text>.*)$"
)
#: `[Yo] texto`, the shape of `transcript_raw.md`.
PLAIN_LINE = re.compile(r"^\[(?P<speaker>[^\]]{1,60})\]\s*(?P<text>.+)$")

MAX_QUERY_TOKENS = 8
SNIPPET_TOKENS = 18
SNIPPET_START = "«"
SNIPPET_END = "»"


class IndexUnavailable(RuntimeError):
    """The SQLite build has no FTS5, so there is nothing to search with."""


@dataclass(frozen=True)
class IndexedSegment:
    start_seconds: float | None
    speaker: str
    text: str


@dataclass(frozen=True)
class SearchHit:
    """The best match of one meeting, and how many fragments matched in it."""

    dir: str
    start_seconds: float | None
    speaker: str
    snippet: str
    matches: int
    #: `transcript` for something that was said, `notes` for something written.
    kind: str = KIND_TRANSCRIPT


@dataclass(frozen=True)
class SyncReport:
    """What changed in the index, so the caller can say it instead of guessing."""

    indexed: int = 0
    refreshed: int = 0
    removed: int = 0
    segments: int = 0

    @property
    def changed(self) -> bool:
        return bool(self.indexed or self.refreshed or self.removed)


def parse_timestamp(value: str) -> float:
    hours, minutes, seconds = (int(part) for part in value.split(":"))
    return float(hours * 3600 + minutes * 60 + seconds)


def parse_segments(markdown: str) -> list[IndexedSegment]:
    """Split a transcript into searchable pieces with the timing they carry.

    Both transcript shapes go through here: the timed one keeps its minute, and
    the plain one — an older meeting, or a file drop — is indexed without it.
    """

    segments: list[IndexedSegment] = []
    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("---"):
            continue
        timed = TIMED_LINE.match(line)
        if timed:
            text = timed.group("text").strip()
            if text:
                segments.append(
                    IndexedSegment(
                        start_seconds=parse_timestamp(timed.group("start")),
                        speaker=(timed.group("speaker") or "").strip(),
                        text=text,
                    )
                )
            continue
        plain = PLAIN_LINE.match(line)
        if plain:
            text = plain.group("text").strip()
            if text:
                segments.append(
                    IndexedSegment(start_seconds=None, speaker=plain.group("speaker").strip(), text=text)
                )
            continue
        # The metadata block at the top of the raw transcript is not conversation.
        if line.startswith("**") or line.startswith("`"):
            continue
        if len(line) >= 12:
            segments.append(IndexedSegment(start_seconds=None, speaker="", text=line))
    return segments


def match_expression(query: str) -> str | None:
    """Turn what the user typed into an FTS5 expression, or None if it is useless.

    Every word becomes a quoted prefix, so partial words find their meeting and
    no character the user types can turn into FTS5 syntax.
    """

    tokens = [token for token in re.findall(r"[^\W_]{2,}", query, flags=re.UNICODE)][:MAX_QUERY_TOKENS]
    if not tokens:
        return None
    return " AND ".join(f'"{token}"*' for token in tokens)


class MeetingIndex:
    """The SQLite FTS5 database, opened lazily and kept for the daemon's lifetime."""

    def __init__(self, output_root: Path, database_path: Path | None = None) -> None:
        self.output_root = Path(output_root)
        self.database_path = database_path or self.output_root / INDEX_DIRECTORY / INDEX_FILENAME
        self._connection: sqlite3.Connection | None = None
        # The search runs on the protocol thread and the rebuild on a worker, so
        # the connection is shared and every entry point takes the lock.
        self._lock = threading.RLock()

    # -- lifecycle ---------------------------------------------------------

    @property
    def connection(self) -> sqlite3.Connection:
        with self._lock:
            if self._connection is None:
                self.database_path.parent.mkdir(parents=True, exist_ok=True)
                connection = sqlite3.connect(str(self.database_path), check_same_thread=False)
                connection.row_factory = sqlite3.Row
                try:
                    self._create_schema(connection)
                except sqlite3.OperationalError as exc:
                    connection.close()
                    raise IndexUnavailable(f"SQLite sin FTS5 en este equipo: {exc}") from exc
                self._connection = connection
            return self._connection

    def close(self) -> None:
        with self._lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None

    def __enter__(self) -> MeetingIndex:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    @staticmethod
    def _create_schema(connection: sqlite3.Connection) -> None:
        connection.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        stored = connection.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        if stored is not None and stored[0] != SCHEMA_VERSION:
            # The index is a cache with nothing of the user's in it: a schema
            # change means throwing it away, not migrating it.
            logger.info("Rebuilding the index: schema %s, this build wants %s", stored[0], SCHEMA_VERSION)
            connection.execute("DROP TABLE IF EXISTS segments")
            connection.execute("DROP TABLE IF EXISTS meetings")
        connection.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS segments USING fts5(
                dir UNINDEXED,
                kind UNINDEXED,
                seq UNINDEXED,
                start UNINDEXED,
                speaker UNINDEXED,
                text,
                tokenize = 'unicode61 remove_diacritics 2'
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS meetings(
                dir TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                signature TEXT NOT NULL,
                segments INTEGER NOT NULL,
                indexed_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)", (SCHEMA_VERSION,)
        )
        connection.commit()

    # -- writing -----------------------------------------------------------

    def sync(self, force: bool = False) -> SyncReport:
        """Bring the index up to date with the folders, touching only what changed.

        Comparing `mtime:size` is a `stat` per meeting, so this is cheap enough to
        run before every query; `force` reindexes everything, which is what the
        repair command does.
        """

        connection = self.connection
        known = {row["dir"]: row for row in connection.execute("SELECT * FROM meetings")}
        seen: set[str] = set()
        indexed = refreshed = segments_total = 0

        with self._lock:
            for meeting_dir in self._meeting_directories():
                source = self._source_of(meeting_dir)
                notes_mtime = self._notes_stamp(meeting_dir)
                if source is None and not notes_mtime:
                    continue
                name = meeting_dir.name
                seen.add(name)
                signature = f"{self._signature(source) if source else 'sin-transcripcion'}|notas:{notes_mtime}"
                previous = known.get(name)
                if not force and previous is not None and previous["signature"] == signature:
                    continue

                segments = self._read_segments(source) if source is not None else []
                notes = load_meeting_meta(meeting_dir).notes if notes_mtime else ""
                written = self._write_meeting(connection, name, source, signature, segments, notes)
                if previous is None:
                    indexed += 1
                else:
                    refreshed += 1
                segments_total += written

            vanished = [name for name in known if name not in seen]
            for name in vanished:
                self._drop_meeting(connection, name)
            connection.commit()
        if indexed or refreshed or vanished:
            logger.info(
                "Index: %s nuevas, %s actualizadas, %s borradas, %s segmentos",
                indexed,
                refreshed,
                len(vanished),
                segments_total,
            )
        return SyncReport(
            indexed=indexed, refreshed=refreshed, removed=len(vanished), segments=segments_total
        )

    def _meeting_directories(self) -> Iterable[Path]:
        if not self.output_root.is_dir():
            return []
        return [
            path
            for path in sorted(self.output_root.iterdir())
            if path.is_dir() and not path.name.startswith(".")
        ]

    @staticmethod
    def _source_of(meeting_dir: Path) -> Path | None:
        for filename in SOURCE_FILENAMES:
            candidate = meeting_dir / filename
            if candidate.is_file():
                return candidate
        return None

    @staticmethod
    def _signature(path: Path) -> str:
        stat = path.stat()
        return f"{path.name}:{stat.st_mtime_ns}:{stat.st_size}"

    @staticmethod
    def _notes_stamp(meeting_dir: Path) -> int:
        """The mtime of `meeting.json`, or 0 when the meeting has none.

        A `stat` per meeting keeps notes in the index without reading a file the
        user has not touched.
        """

        try:
            return (meeting_dir / MEETING_META_FILENAME).stat().st_mtime_ns
        except OSError:
            return 0

    @staticmethod
    def _read_segments(source: Path) -> list[IndexedSegment]:
        try:
            return parse_segments(source.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError) as exc:
            logger.warning("Could not read %s to index it: %s", source, exc)
            return []

    def _write_meeting(
        self,
        connection: sqlite3.Connection,
        name: str,
        source: Path | None,
        signature: str,
        segments: list[IndexedSegment],
        notes: str = "",
    ) -> int:
        """Replace the rows of one meeting and return how many were written."""

        self._drop_meeting(connection, name)
        rows: list[tuple[str, str, int, str, str, str]] = [
            (name, KIND_TRANSCRIPT, order, "" if segment.start_seconds is None else str(segment.start_seconds), segment.speaker, segment.text)
            for order, segment in enumerate(segments)
        ]
        if notes.strip():
            # One row for the notes: it is a single document, not a conversation,
            # so it has no minute and no speaker.
            rows.append((name, KIND_NOTES, 0, "", "", notes))
        connection.executemany(
            "INSERT INTO segments(dir, kind, seq, start, speaker, text) VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )
        connection.execute(
            "INSERT OR REPLACE INTO meetings(dir, source, signature, segments, indexed_at) VALUES (?, ?, ?, ?, ?)",
            (
                name,
                source.name if source is not None else "",
                signature,
                len(rows),
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        return len(rows)

    def _drop_meeting(self, connection: sqlite3.Connection, name: str) -> None:
        connection.execute("DELETE FROM segments WHERE dir = ?", (name,))
        connection.execute("DELETE FROM meetings WHERE dir = ?", (name,))

    def forget(self, name: str) -> None:
        """Drop one meeting, for the folder that was just deleted or renamed."""

        with self._lock:
            self._drop_meeting(self.connection, name)
            self.connection.commit()

    # -- reading -----------------------------------------------------------

    def search(self, query: str, *, dirs: Iterable[str] | None = None, limit: int = 40) -> list[SearchHit]:
        """Best match per meeting, ranked by relevance, with its minute and speaker."""

        expression = match_expression(query)
        if expression is None:
            return []
        with self._lock:
            return self._search_locked(expression, dirs, limit)

    def _search_locked(
        self, expression: str, dirs: Iterable[str] | None, limit: int
    ) -> list[SearchHit]:
        connection = self.connection
        allowed = None if dirs is None else {name for name in dirs}

        counts: dict[str, int] = {}
        for row in connection.execute(
            "SELECT dir, count(*) AS matches FROM segments WHERE segments MATCH ? GROUP BY dir", (expression,)
        ):
            if allowed is None or row["dir"] in allowed:
                counts[row["dir"]] = int(row["matches"])
        if not counts:
            return []

        # The rows arrive ranked, so the first one seen for a meeting is its best.
        best: dict[str, SearchHit] = {}
        for row in connection.execute(
            """
            SELECT dir, kind, start, speaker, snippet(segments, ?, ?, ?, '…', ?) AS snippet
            FROM segments WHERE segments MATCH ? ORDER BY rank LIMIT ?
            """,
            (TEXT_COLUMN, SNIPPET_START, SNIPPET_END, SNIPPET_TOKENS, expression, limit * 4),
        ):
            name = row["dir"]
            if name in best or name not in counts:
                continue
            best[name] = SearchHit(
                dir=name,
                start_seconds=float(row["start"]) if row["start"] else None,
                speaker=row["speaker"] or "",
                snippet=(row["snippet"] or "").strip(),
                matches=counts[name],
                kind=row["kind"] or KIND_TRANSCRIPT,
            )
            if len(best) >= limit:
                break
        return list(best.values())

    def stats(self) -> dict[str, int]:
        """How much is indexed, for the settings screen and the tests."""

        with self._lock:
            connection = self.connection
            meetings = int(connection.execute("SELECT count(*) FROM meetings").fetchone()[0])
            segments = int(connection.execute("SELECT count(*) FROM segments").fetchone()[0])
        return {"meetings": meetings, "segments": segments}
