"""Upload a finished meeting to the client's Supabase registry.

The consulting database keeps one row per meeting in ``consultoria_reuniones``.
This module builds that row from the folder the pipeline already wrote and
upserts it over PostgREST. Re-uploading a meeting updates its row instead of
duplicating it: the table is unique on ``(cliente, hash_transcripcion)`` and
``hash_transcripcion`` is the MD5 of the stored transcript, as every previous
row was written.

``procesada`` is never sent, so an upload cannot undo the flag the consulting
pipeline sets once it has turned a meeting into bitácora and acciones.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import requests

from core.meetings import MEETING_TITLE_FILENAME, derive_meeting_title, meeting_audio_duration
from core.summarizer import CLEANED_TRANSCRIPT_FILENAME

logger = logging.getLogger(__name__)

DEFAULT_TABLE = "consultoria_reuniones"
DEFAULT_CLIENTE = "default"
REPORT_FILENAME = "meeting_report.md"
ANALYSIS_FILENAME = "meeting_analysis.md"
RAW_TEXT_FILENAME = "transcript_raw.txt"
RAW_MARKDOWN_FILENAME = "transcript_raw.md"

# The table's CHECK constraints. Anything else is rejected by Postgres, so the
# configuration fails here, where the message can name the accepted values.
ALLOWED_TIPOS = ("gerencia", "equipo", "otra")
ALLOWED_FUENTES = ("zoom", "manual", "teams", "meet", "otra")

SPEAKER_LABEL = re.compile(r"^\[([^\]\n]{1,60})\]\s", re.MULTILINE)


class SupabaseSyncError(RuntimeError):
    """Raised when a meeting cannot be written to the client's database."""


class SupabaseConfigError(ValueError):
    """Raised when the Supabase settings cannot produce a valid row."""


@dataclass(frozen=True)
class SupabaseSyncConfig:
    """Where and how one meeting is written."""

    url: str
    # Never in a repr: this object can end up in a log line.
    service_key: str = field(repr=False)
    cliente: str = DEFAULT_CLIENTE
    tipo: str = "gerencia"
    fuente: str = "manual"
    table: str = DEFAULT_TABLE
    #: Replaces the local "Yo" speaker label, which means nothing to the client.
    user_name: str = ""
    timeout_seconds: float = 30.0

    def __post_init__(self) -> None:
        if self.tipo not in ALLOWED_TIPOS:
            raise SupabaseConfigError(
                f"SUPABASE_TIPO no valido: {self.tipo!r}. Se admite: {', '.join(ALLOWED_TIPOS)}."
            )
        if self.fuente not in ALLOWED_FUENTES:
            raise SupabaseConfigError(
                f"SUPABASE_FUENTE no valido: {self.fuente!r}. Se admite: {', '.join(ALLOWED_FUENTES)}."
            )

    @property
    def endpoint(self) -> str:
        return f"{self.url.rstrip('/')}/rest/v1/{self.table}"

    @property
    def headers(self) -> dict[str, str]:
        return {
            "apikey": self.service_key,
            "Authorization": f"Bearer {self.service_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }


@dataclass(frozen=True)
class MeetingPayload:
    """The row to upsert plus the facts worth logging."""

    row: dict[str, Any]
    characters: int
    duration_seconds: float | None


@dataclass(frozen=True)
class SyncResult:
    """What the database did with the meeting."""

    row_id: str | None
    created: bool
    cliente: str
    hash_transcripcion: str
    characters: int
    duration_seconds: float | None


def sync_config_from_app(config: Any) -> SupabaseSyncConfig | None:
    """Build the sync settings from ``AppConfig``; None when it is not configured."""

    if getattr(config, "supabase_enabled", False) is not True:
        return None
    url = getattr(config, "supabase_url", "")
    key = getattr(config, "supabase_service_key", "")
    if not isinstance(url, str) or not isinstance(key, str):
        return None
    if not url.strip() or not key.strip():
        return None
    return SupabaseSyncConfig(
        url=url.strip(),
        service_key=key.strip(),
        cliente=getattr(config, "supabase_cliente", DEFAULT_CLIENTE) or DEFAULT_CLIENTE,
        tipo=getattr(config, "supabase_tipo", "gerencia") or "gerencia",
        fuente=getattr(config, "supabase_fuente", "manual") or "manual",
        user_name=getattr(config, "user_name", "") or "",
    )


def _meeting_moment(directory: Path) -> datetime:
    """The capture start, taken from the folder name the recorder writes."""

    try:
        return datetime.strptime(directory.name, "%Y%m%d_%H%M%S")
    except ValueError:
        return datetime.fromtimestamp(directory.stat().st_mtime)


def _markdown_body(markdown: str) -> str:
    """Drop the header ``_format_markdown`` writes above the transcript."""

    lines = markdown.splitlines()
    for index, line in enumerate(lines):
        if line.strip() == "---":
            return "\n".join(lines[index + 1 :]).strip()
    return markdown.strip()


def _transcript_text(directory: Path) -> str:
    """Prefer the glossary-corrected copy; fall back to the raw transcript."""

    for name in (CLEANED_TRANSCRIPT_FILENAME, RAW_TEXT_FILENAME):
        path = directory / name
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8-sig").strip()
        except (OSError, UnicodeError) as exc:
            logger.warning("Could not read %s to upload the meeting: %s", path, exc)
            continue
        if text:
            return text

    markdown_path = directory / RAW_MARKDOWN_FILENAME
    if markdown_path.is_file():
        try:
            body = _markdown_body(markdown_path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError) as exc:
            logger.warning("Could not read %s to upload the meeting: %s", markdown_path, exc)
        else:
            if body:
                return body

    raise SupabaseSyncError(f"La reunion {directory.name} no tiene transcripcion que subir.")


def _meeting_title(directory: Path, text: str) -> str:
    title_path = directory / MEETING_TITLE_FILENAME
    if title_path.is_file():
        try:
            manual = title_path.read_text(encoding="utf-8-sig").strip()
        except (OSError, UnicodeError) as exc:
            logger.warning("Could not read the meeting title in %s: %s", title_path, exc)
        else:
            if manual:
                return manual
    # The speaker labels are useful in the transcript and noise in a title.
    return derive_meeting_title(SPEAKER_LABEL.sub("", text))


def _participants(text: str, user_name: str) -> list[str]:
    """Every speaker label the transcript uses, in the order they appear."""

    labels: dict[str, None] = {}
    for line in text.splitlines():
        match = SPEAKER_LABEL.match(line)
        if match is None:
            continue
        label = match.group(1).strip()
        if not label:
            continue
        if user_name and label.casefold() in {"yo", "participantes", "microphone", "microfono", "micrófono"}:
            label = user_name
        labels.setdefault(label, None)
    return list(labels)


def _summary_text(directory: Path) -> str:
    """The full report followed by the analysis, which is what the client reads."""

    parts: list[str] = []
    for name in (REPORT_FILENAME, ANALYSIS_FILENAME):
        path = directory / name
        if not path.is_file():
            continue
        try:
            body = path.read_text(encoding="utf-8-sig").strip()
        except (OSError, UnicodeError) as exc:
            logger.warning("Could not read %s to upload the meeting: %s", path, exc)
            continue
        if body:
            parts.append(body)
    return "\n\n".join(parts)


def build_meeting_row(directory: Path, config: SupabaseSyncConfig) -> MeetingPayload:
    """Turn a meeting folder into the ``consultoria_reuniones`` row it maps to."""

    text = _transcript_text(directory)
    moment = _meeting_moment(directory)
    duration = meeting_audio_duration(directory)
    row: dict[str, Any] = {
        "cliente": config.cliente,
        "fecha": moment.date().isoformat(),
        "hora_inicio": moment.strftime("%H:%M:%S"),
        "titulo": _meeting_title(directory, text),
        "tipo": config.tipo,
        "fuente": config.fuente,
        # The convention the existing rows follow: the source and its moment.
        "fuente_id": f"{directory.name} {moment:%Y-%m-%d %H:%M:%S}",
        "participantes": _participants(text, config.user_name),
        "transcripcion": text,
        "hash_transcripcion": hashlib.md5(text.encode("utf-8")).hexdigest(),
    }
    if duration is not None:
        row["hora_fin"] = (moment + timedelta(seconds=duration)).strftime("%H:%M:%S")
    summary = _summary_text(directory)
    if summary:
        row["resumen"] = summary
    return MeetingPayload(row=row, characters=len(text), duration_seconds=duration)


def _describe_failure(response: Any) -> str:
    """PostgREST explains itself in JSON; keep that, minus any credential."""

    detail = ""
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        detail = " · ".join(
            str(body[key]) for key in ("message", "details", "hint") if body.get(key)
        )
    if not detail:
        detail = (response.text or "").strip()
    detail = " ".join(detail.split())[:300]
    return f"Supabase respondio {response.status_code}: {detail or 'sin detalle'}"


def push_meeting(
    directory: Path,
    config: SupabaseSyncConfig,
    *,
    session: Any = None,
) -> SyncResult:
    """Upsert one meeting and report whether it was inserted or updated."""

    payload = build_meeting_row(directory, config)
    client = session if session is not None else requests.Session()
    headers = dict(config.headers)
    headers["Prefer"] = "resolution=merge-duplicates,return=representation"
    try:
        response = client.post(
            config.endpoint,
            params={"on_conflict": "cliente,hash_transcripcion"},
            headers=headers,
            json=payload.row,
            timeout=config.timeout_seconds,
        )
    except requests.RequestException as exc:
        raise SupabaseSyncError(f"No se pudo conectar con Supabase: {exc}") from exc

    if not response.ok:
        raise SupabaseSyncError(_describe_failure(response))

    rows = response.json() if response.content else []
    row_id: str | None = None
    if isinstance(rows, list) and rows and isinstance(rows[0], dict):
        value = rows[0].get("id")
        row_id = str(value) if value is not None else None
    # PostgREST answers 201 for the insert and 200 when merge-duplicates updated.
    created = response.status_code == 201
    logger.info(
        "Meeting %s %s in Supabase as %s (%d chars)",
        directory.name,
        "inserted" if created else "updated",
        row_id,
        payload.characters,
    )
    return SyncResult(
        row_id=row_id,
        created=created,
        cliente=config.cliente,
        hash_transcripcion=payload.row["hash_transcripcion"],
        characters=payload.characters,
        duration_seconds=payload.duration_seconds,
    )


def sync_meeting(directory: Path, app_config: Any, *, session: Any = None) -> SyncResult | None:
    """Upload one meeting when Supabase is configured; None when it is not."""

    config = sync_config_from_app(app_config)
    if config is None:
        return None
    return push_meeting(directory, config, session=session)
