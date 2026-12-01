"""Configuration helpers for the Meik Labs meeting assistant."""

from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

from core.capture_watch import CaptureWatchConfig


SummaryProvider = Literal["openrouter", "anthropic", "google", "lmstudio"]

DEFAULT_OPENROUTER_MODEL = "nvidia/nemotron-3-ultra-550b-a55b"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WHISPER_GLOSSARY_PATH = PROJECT_ROOT / "whisper_glossary.txt"

FALLBACK_GLOSSARY_PROMPT = (
    "Reunión técnica: Kubernetes, Docker, AWS, GCP, microservicios, API, backend, frontend, "
    "pull request, merge, sprint, deploy, CI/CD, refactor, observabilidad, log, tracing."
)

GLOSSARY_HEADER = (
    "# Edita esta lista para ir agregando términos técnicos nuevos.",
    "# La app carga esta lista y la usa como prompt para Whisper.",
    "# OpenRouter recibe estos términos al generar resúmenes y análisis.",
    "# Puedes también sobreescribirla temporalmente con WHISPER_GLOSSARY en .env.",
    "# Formato opcional: Nombre correcto | variante incorrecta, otra variante",
    "# Whisper recibe solo el nombre correcto; OpenRouter normaliza las variantes.",
)


@dataclass(frozen=True)
class GlossaryEntry:
    """One canonical term plus the transcription variants it replaces."""

    term: str
    variants: tuple[str, ...] = ()


def glossary_path() -> Path:
    """Return the glossary file the app reads and writes."""

    override = os.getenv("WHISPER_GLOSSARY_PATH")
    if not override:
        return DEFAULT_WHISPER_GLOSSARY_PATH
    configured = Path(override).expanduser()
    # Relative overrides land in the project, like MEIK_OUTPUT_ROOT: a path in
    # `.env` means the same thing wherever the process was started from.
    return configured if configured.is_absolute() else PROJECT_ROOT / configured


def _entries_from_text(text: str, path: Path) -> list[GlossaryEntry]:
    entries: list[GlossaryEntry] = []
    aliases: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        canonical, separator, variants = line.partition("|")
        canonical = canonical.strip()
        if not canonical:
            raise ValueError(f"Empty canonical glossary term in {path}: {line}")
        parsed: list[str] = []
        if separator:
            for variant in variants.split(","):
                variant = variant.strip()
                if not variant:
                    raise ValueError(f"Empty glossary alias in {path}: {line}")
                key = variant.casefold()
                if key in aliases and aliases[key] != canonical:
                    raise ValueError(f"Conflicting glossary alias in {path}: {variant}")
                aliases[key] = canonical
                parsed.append(variant)
        entries.append(GlossaryEntry(canonical, tuple(parsed)))
    return entries


def read_glossary_entries(path: Path | None = None) -> list[GlossaryEntry]:
    """Read the editable glossary entries, ignoring comments and blank lines."""

    target = path or glossary_path()
    if not target.exists():
        return []
    return _entries_from_text(target.read_text(encoding="utf-8-sig"), target)


def save_glossary_entries(entries: Iterable[GlossaryEntry], path: Path | None = None) -> Path:
    """Write the glossary atomically, keeping the existing comment header."""

    target = path or glossary_path()
    header: tuple[str, ...] = GLOSSARY_HEADER
    if target.exists():
        comments = tuple(
            raw_line.rstrip()
            for raw_line in target.read_text(encoding="utf-8-sig").splitlines()
            if raw_line.lstrip().startswith("#")
        )
        if comments:
            header = comments

    lines = [*header, ""]
    seen: dict[str, str] = {}
    for entry in entries:
        term = entry.term.strip()
        variants = tuple(variant.strip() for variant in entry.variants if variant.strip())
        if not term:
            raise ValueError("Empty glossary term")
        if "|" in term or "," in term:
            raise ValueError(f"Glossary term cannot contain '|' or ',': {term}")
        if any("|" in variant or "," in variant for variant in variants):
            raise ValueError(f"Glossary variants cannot contain '|' or ',': {term}")
        key = term.casefold()
        if key in seen:
            raise ValueError(f"Duplicate glossary term: {term}")
        seen[key] = term
        lines.append(f"{term} | {', '.join(variants)}" if variants else term)

    text = "\n".join(lines).rstrip("\n") + "\n"
    # Parse the result before replacing the file so an invalid edit never lands.
    _entries_from_text(text, target)

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f"{target.name}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, target)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise
    return target


def _load_whisper_glossary() -> str:
    return _load_whisper_glossary_data()[0]


def _load_whisper_glossary_data() -> tuple[str, dict[str, str]]:
    """Return the central glossary to improve transcription quality.

    Priority order:
    1) WHISPER_GLOSSARY env var (fast override for ad-hoc additions)
    2) WHISPER_GLOSSARY_PATH file path (single editable source file)
    3) built-in fallback list
    """

    override = os.getenv("WHISPER_GLOSSARY")
    if override and override.strip():
        return override.strip(), {}

    entries = read_glossary_entries()
    if entries:
        prompt = ", ".join(entry.term for entry in entries) + "."
        aliases = {
            variant.casefold(): entry.term
            for entry in entries
            for variant in entry.variants
        }
        return prompt, aliases

    return FALLBACK_GLOSSARY_PROMPT, {}


def resolve_initial_prompt() -> str:
    """Return the prompt Whisper receives, honoring the environment override."""

    return os.getenv("WHISPER_INITIAL_PROMPT") or _load_whisper_glossary()


@dataclass(frozen=True)
class AppConfig:
    """Runtime configuration loaded from environment variables."""

    output_root: Path = PROJECT_ROOT / "outputs"
    sample_rate: int = 16_000
    channels: int = 1
    language: str = "es"
    whisper_model: str = "large"
    whisper_device: str = "cuda"
    whisper_compute_type: str = "float16"
    allow_cpu_fallback: bool = True
    initial_prompt: str | None = _load_whisper_glossary()
    enable_diarization: bool = True
    silence_autostop_seconds: float = 600.0
    voice_prompt_seconds: float = 120.0
    loopback_stall_seconds: float = 15.0
    system_voice_notice_seconds: float = 90.0
    max_recording_seconds: float = 8 * 3_600
    min_free_disk_gb: float = 2.0
    critical_free_disk_gb: float = 0.5
    summary_provider: SummaryProvider = "openrouter"
    anthropic_model: str = "claude-3-5-sonnet-latest"
    google_model: str = "gemini-1.5-pro"
    openrouter_model: str = DEFAULT_OPENROUTER_MODEL
    #: The name the local speaker label "Yo" becomes in the client's registry.
    user_name: str = ""
    supabase_url: str = ""
    supabase_service_key: str = ""
    #: Which client's registry the meetings belong to; the table needs one.
    supabase_cliente: str = "default"
    #: `tipo` and `fuente` are CHECK-constrained in `consultoria_reuniones`.
    supabase_tipo: str = "gerencia"
    supabase_fuente: str = "manual"
    supabase_enabled: bool = True


def load_config() -> AppConfig:
    """Load configuration from `.env` and process environment variables."""

    # The project's own `.env` first, so a packaged copy can carry its defaults
    # next to the code; then the current directory, which is what the CLI and a
    # development run expect.
    load_dotenv(PROJECT_ROOT / ".env")
    load_dotenv()
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    prompt = resolve_initial_prompt()
    # Resolve the output root against the project so results do not land in
    # whatever directory the command happened to be launched from.
    output_root_env = os.getenv("MEIK_OUTPUT_ROOT")
    if output_root_env:
        configured = Path(output_root_env).expanduser()
        output_root = configured if configured.is_absolute() else PROJECT_ROOT / configured
    else:
        output_root = PROJECT_ROOT / "outputs"
    silence_autostop_minutes = float(os.getenv("MEIK_SILENCE_AUTOSTOP_MINUTES", "10") or "10")
    voice_prompt_minutes = float(os.getenv("MEIK_VOICE_PROMPT_MINUTES", "2") or "2")
    max_recording_hours = float(os.getenv("MEIK_MAX_RECORDING_HOURS", "8") or "8")
    return AppConfig(
        output_root=output_root,
        sample_rate=int(os.getenv("MEIK_SAMPLE_RATE", "16000")),
        channels=int(os.getenv("MEIK_CHANNELS", "1")),
        language=os.getenv("MEIK_LANGUAGE", "es"),
        whisper_model=os.getenv("WHISPER_MODEL", "large"),
        whisper_device=os.getenv("WHISPER_DEVICE", "cuda"),
        whisper_compute_type=os.getenv("WHISPER_COMPUTE_TYPE", "float16"),
        allow_cpu_fallback=os.getenv("WHISPER_ALLOW_CPU_FALLBACK", "true").lower()
        in {"1", "true", "yes", "y"},
        initial_prompt=prompt,
        enable_diarization=os.getenv("WHISPER_ENABLE_DIARIZATION", "true").lower()
        in {"1", "true", "yes", "y"},
        silence_autostop_seconds=max(0.0, silence_autostop_minutes * 60.0),
        voice_prompt_seconds=max(0.0, voice_prompt_minutes * 60.0),
        loopback_stall_seconds=max(1.0, float(os.getenv("MEIK_LOOPBACK_STALL_SECONDS", "15") or "15")),
        system_voice_notice_seconds=max(
            0.0, float(os.getenv("MEIK_SYSTEM_VOICE_NOTICE_SECONDS", "90") or "90")
        ),
        max_recording_seconds=max(0.0, max_recording_hours * 3_600.0),
        min_free_disk_gb=max(0.0, float(os.getenv("MEIK_MIN_FREE_DISK_GB", "2") or "2")),
        critical_free_disk_gb=max(
            0.0, float(os.getenv("MEIK_CRITICAL_FREE_DISK_GB", "0.5") or "0.5")
        ),
        summary_provider=os.getenv("SUMMARY_PROVIDER", "openrouter"),  # type: ignore[arg-type]
        anthropic_model=os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-latest"),
        google_model=os.getenv("GOOGLE_MODEL", "gemini-1.5-pro"),
        openrouter_model=os.getenv("OPENROUTER_MODEL", DEFAULT_OPENROUTER_MODEL),
        user_name=os.getenv("MEIK_USER_NAME", "").strip(),
        supabase_url=os.getenv("SUPABASE_URL", "").strip(),
        supabase_service_key=os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip(),
        supabase_cliente=os.getenv("SUPABASE_CLIENTE", "default").strip() or "default",
        supabase_tipo=os.getenv("SUPABASE_TIPO", "gerencia").strip() or "gerencia",
        supabase_fuente=os.getenv("SUPABASE_FUENTE", "manual").strip() or "manual",
        supabase_enabled=os.getenv("SUPABASE_SYNC_ENABLED", "true").lower()
        in {"1", "true", "yes", "y", "si", "sí"},
    )


def capture_watch_config(config: AppConfig) -> CaptureWatchConfig:
    """Build the running-capture thresholds from the application configuration."""

    return CaptureWatchConfig(
        silence_autostop_seconds=config.silence_autostop_seconds,
        voice_prompt_seconds=config.voice_prompt_seconds,
        stall_seconds=config.loopback_stall_seconds,
        system_voice_notice_seconds=config.system_voice_notice_seconds,
        max_recording_seconds=config.max_recording_seconds,
        min_free_disk_gb=config.min_free_disk_gb,
        critical_free_disk_gb=config.critical_free_disk_gb,
    )
