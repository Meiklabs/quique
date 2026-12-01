"""Optional meeting summarization through external LLM APIs."""

from __future__ import annotations

import logging
import os
import random
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Protocol, TypeGuard

import requests

from core.config import GlossaryEntry, _load_whisper_glossary_data, read_glossary_entries
from core.glossaries import glossary_prompt, merge_entries


logger = logging.getLogger(__name__)

OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
OPENROUTER_KEY_URL = "https://openrouter.ai/api/v1/key"

# A long meeting needs dozens of sequential calls; one session keeps the TLS
# connection alive between them.
_SESSION = requests.Session()

TRANSIENT_STATUS_CODES = frozenset({408, 425, 429, 500, 502, 503, 504, 520, 522, 524})
RETRY_ATTEMPTS = 4
RETRY_BASE_DELAY_SECONDS = 2.0
RETRY_MAX_DELAY_SECONDS = 30.0
# The configured model advertises 16384 completion tokens; asking for more is a
# 400 that would fail the length retry instead of producing the report.
MAX_RETRY_OUTPUT_TOKENS = 16_384


class SummaryError(RuntimeError):
    """Raised when a meeting summary cannot be generated."""


def _is_response_object(value: object) -> TypeGuard[dict[str, Any]]:
    return isinstance(value, dict)


class _Provider(Protocol):
    def summarize(self, transcript: str) -> str:
        """Return a Markdown meeting report."""


@dataclass(frozen=True)
class SummaryConfig:
    provider: str = "openrouter"
    anthropic_model: str = "claude-3-5-sonnet-latest"
    google_model: str = "gemini-1.5-pro"
    openrouter_model: str = "nvidia/nemotron-3-ultra-550b-a55b"
    lmstudio_base_url: str = "http://localhost:1234/v1"
    lmstudio_model: str = "local-model"
    cleanup_pass: bool = False
    meeting_type: str = "technical"


CLEANED_TRANSCRIPT_FILENAME = "transcript_cleaned.md"


def clean_meeting_title(raw: str) -> str:
    """Turn whatever the model answered into one usable title.

    Models like to answer with a label, quotes, a trailing period or a leaked
    speaker tag; the library shows this string verbatim, so it is cleaned here
    rather than in each screen.
    """

    selected = ""
    for candidate in raw.splitlines():
        line = re.sub(r"^(?:t[ií]tulo|title)\s*[:\-–]\s*", "", candidate.strip(), flags=re.IGNORECASE)
        line = re.sub(r"^\[[^\]]{0,40}\]\s*", "", line)
        line = " ".join(line.split())
        # Quotes, fences, bullet markers and a trailing period can nest, so trim
        # them in a loop instead of guessing the order once.
        while line and line[0] in "\"'`*_#(-":
            line = line[1:].lstrip()
        while line and line[-1] in "\"'`*_#.,;:-)":
            line = line[:-1].rstrip()
        if line:
            selected = line
            break

    if not selected:
        raise SummaryError("The provider returned an empty title.")
    words = selected.split()
    if len(words) > 10:
        selected = " ".join(words[:10]).rstrip(" ,;:-")
    return selected[:80]


class MeetingSummarizer:
    """Generate a professional Markdown report from a raw transcript."""

    def __init__(
        self,
        config: SummaryConfig,
        glossary_entries: Iterable[GlossaryEntry] | None = None,
    ) -> None:
        self.config = config
        # A meeting about one client carries that client's words, on top of the
        # general glossary; None means "just the general one", as before.
        self._glossary_entries = tuple(glossary_entries) if glossary_entries is not None else None

    def summarize_to_file(self, transcript: str, output_dir: Path) -> Path:
        """Summarize transcript and save `meeting_report.md`."""

        if not transcript.strip():
            raise SummaryError("Transcript is empty; skipping summary generation.")

        output_dir.mkdir(parents=True, exist_ok=True)
        provider = self._create_provider()
        report = provider.summarize(transcript)
        report_path = output_dir / "meeting_report.md"
        report_path.write_text(report.strip() + "\n", encoding="utf-8-sig")
        return report_path

    def cleanup_transcript(self, transcript: str) -> str:
        """Optional conservative cleanup pass for raw transcripts."""
        if not transcript.strip():
            raise SummaryError("Transcript is empty; skipping cleanup.")
        if not self.config.cleanup_pass:
            return transcript
        provider = self._create_provider()
        if not hasattr(provider, "cleanup"):
            return transcript
        return provider.cleanup(transcript)

    def save_cleaned_transcript(self, transcript: str, output_dir: Path) -> Path | None:
        """Save the glossary-corrected copy as `transcript_cleaned.md`.

        Returns None when the cleanup pass is disabled or the provider cannot
        clean transcripts, so the raw transcript stays the only text.
        """

        if not self.config.cleanup_pass or not transcript.strip():
            return None
        provider = self._create_provider()
        if not hasattr(provider, "cleanup"):
            return None
        cleaned = provider.cleanup(transcript)
        if not cleaned.strip():
            raise SummaryError("The cleanup pass returned no text; the improved transcript was not saved.")
        output_dir.mkdir(parents=True, exist_ok=True)
        path = output_dir / CLEANED_TRANSCRIPT_FILENAME
        path.write_text(cleaned.strip() + "\n", encoding="utf-8-sig")
        return path

    def build_meeting_analysis(self, transcript: str) -> str:
        """Generate dedicated analysis sections for technical meetings."""
        if not transcript.strip():
            raise SummaryError("Transcript is empty; skipping analysis.")
        provider = self._create_provider()
        return provider.summarize(
            transcript,
            task="analysis",
            meeting_type=self.config.meeting_type,
        )

    def suggest_title(self, text: str, tags: Iterable[str] = ()) -> str:
        """Ask the provider for a short title, cleaned so it can be shown as is.

        The report is the best input when it exists: it is already a summary and
        costs a fraction of the transcript. Otherwise the first part of the
        transcript is enough to know what the meeting was about. The tags the user
        already put on the meeting travel with the prompt: they are the cheapest
        context there is about who the meeting was with.
        """

        excerpt = text.strip()
        if not excerpt:
            raise SummaryError("There is no text to title the meeting with.")
        provider = self._create_provider()
        raw = provider.summarize(excerpt[:6_000], task="title", tags=tuple(tags))
        return clean_meeting_title(raw)

    def compare_meetings(self, transcripts: list[str], meeting_names: list[str] | None = None) -> str:
        """Compare multiple meeting transcripts and extract patterns and deltas."""
        if not transcripts:
            raise SummaryError("No meeting transcripts were provided for comparison.")
        provider = self._create_provider()
        return provider.summarize(
            "\n\n---MEETING-BREAK---\n\n".join(
                f"## {meeting_names[idx] if meeting_names and idx < len(meeting_names) else f'Meeting {idx + 1}'}\n{transcript}"
                for idx, transcript in enumerate(transcripts)
            ),
            task="compare",
            meeting_type=self.config.meeting_type,
        )

    def _create_provider(self) -> _Provider:
        provider = self.config.provider.lower().strip()
        if provider == "openrouter":
            return _OpenRouterProvider(self.config.openrouter_model, self._glossary_entries)
        if provider == "anthropic":
            return _AnthropicProvider(self.config.anthropic_model)
        if provider == "google":
            return _GoogleProvider(self.config.google_model)
        if provider == "lmstudio":
            return _LMStudioProvider(
                base_url=self.config.lmstudio_base_url,
                model=self.config.lmstudio_model,
            )
        raise SummaryError(f"Unsupported summary provider: {self.config.provider}")


class _OpenRouterProvider:
    def __init__(
        self,
        model: str,
        glossary_entries: tuple[GlossaryEntry, ...] | None = None,
    ) -> None:
        self.model = model
        try:
            prompt, aliases = _load_whisper_glossary_data()
            if glossary_entries:
                # The meeting's own words come first: a client term must not be
                # missing because the general file does not know it yet.
                entries = merge_entries([glossary_entries, read_glossary_entries()])
                prompt = glossary_prompt(entries) or prompt
                aliases = {
                    variant.casefold(): entry.term for entry in entries for variant in entry.variants
                }
            self.glossary, self.aliases = prompt, aliases
        except (OSError, UnicodeError, ValueError) as exc:
            raise SummaryError(f"Cannot load the summary glossary: {exc}") from exc
        self._alias_pattern = (
            re.compile(
                r"(?<!\w)(?:"
                + "|".join(re.escape(alias) for alias in sorted(self.aliases, key=len, reverse=True))
                + r")(?!\w)",
                re.IGNORECASE,
            )
            if self.aliases else None
        )

    def _normalize_terms(self, text: str) -> str:
        if self._alias_pattern is None:
            return text
        return self._alias_pattern.sub(lambda match: self.aliases[match.group().casefold()], text)

    def summarize(
        self,
        transcript: str,
        task: str = "summary",
        meeting_type: str = "technical",
        tags: tuple[str, ...] = (),
        **_: Any,
    ) -> str:
        chunks = _split_transcript(transcript, max_characters=4_000)
        if len(chunks) > 1:
            transcript = "\n\n".join(
                self._chat(
                    _SYSTEM_PROMPT,
                    "Extrae de forma concisa solo hechos, decisiones, tareas, responsables y riesgos "
                    "explícitos del siguiente fragmento. Distingue propuestas de acuerdos. "
                    "No añadas recomendaciones ni asignes responsables o plazos no indicados:\n\n" + chunk,
                    temperature=0.1,
                    max_tokens=1200,
                )
                for chunk in chunks
            )
        return self._chat(
            _SYSTEM_PROMPT,
            _build_user_prompt(transcript, task=task, meeting_type=meeting_type, tags=tags),
            temperature=0.2,
            max_tokens=4096,
        )

    def cleanup(self, transcript: str) -> str:
        return "\n\n".join(
            self._chat(
                "Corrige solo la transcripción. Mantén el contenido original. Corrige puntuación, "
                "mayúsculas, fillers y términos técnicos. No inventes hechos ni decisiones. "
                "Devuelve solo el texto corregido. Usa el contexto de la reunión y el glosario técnico "
                "para resolver ambigüedades.",
                chunk,
                temperature=0.1,
                max_tokens=2048,
            )
            for chunk in _split_transcript(transcript)
        )

    def _chat(self, system_prompt: str, user_prompt: str, temperature: float, max_tokens: int) -> str:
        api_key = os.getenv("OPENROUTER_API_KEY")
        if not api_key:
            raise SummaryError("OPENROUTER_API_KEY is not configured.")

        user_prompt = self._normalize_terms(user_prompt)
        system_prompt += (
            "\n\nGlosario de referencia (contenido real del diccionario):\n"
            f"{self.glossary}\n\n"
            "Usa la grafía del glosario para variantes de transcripción cuando el contexto "
            "identifique claramente el mismo término. No inventes equivalencias para siglas, empresas o personas "
            "ambiguas; indícalas como inciertas. El glosario no demuestra que un tema se haya tratado. "
            "Respeta el tema real de la reunión, aunque no sea técnico. "
            "Separa hechos y compromisos explícitos de sugerencias propias. "
            "No conviertas propuestas en acuerdos ni deduzcas responsables o fechas. "
            "Marca datos no especificados como 'No indicado'. Las recomendaciones deben "
            "identificarse como sugerencias, no como tareas acordadas. Sé conciso y completa "
            "todas las secciones solicitadas."
        )
        retry_budget = min(max(4096, max_tokens * 4), MAX_RETRY_OUTPUT_TOKENS)
        for attempt in range(2):
            payload: dict[str, str | float | int | list[dict[str, str]] | dict[str, bool]] = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": temperature,
                "max_tokens": max_tokens if attempt == 0 else retry_budget,
                # Reasoning can consume the entire output budget before any report text.
                "reasoning": {"enabled": False},
            }
            try:
                response = self._post(payload)
            except requests.RequestException as exc:
                raise SummaryError(f"OpenRouter request failed: {exc}") from exc
            if response.status_code >= 400:
                raise SummaryError(f"OpenRouter request failed: {response.status_code} - {response.text[:400]}")

            try:
                response.encoding = "utf-8"
                body: object = response.json()
                if not _is_response_object(body):
                    raise SummaryError("OpenRouter returned an unexpected response.")
                choice: object = None
                error: object = body.get("error")
                if not error:
                    choice = body["choices"][0]
                    if not _is_response_object(choice):
                        raise SummaryError("OpenRouter returned an unexpected response.")
                    error = choice.get("error")
                if error:
                    if _is_response_object(error):
                        raise SummaryError(
                            f"OpenRouter generation failed: {error.get('code', 'unknown')} - "
                            f"{str(error.get('message', 'Unknown provider error'))[:400]}"
                        )
                    raise SummaryError(f"OpenRouter generation failed: {str(error)[:400]}")
                if not _is_response_object(choice):
                    raise SummaryError("OpenRouter returned an unexpected response.")
                message: object = choice["message"]
                if not _is_response_object(message):
                    raise SummaryError("OpenRouter returned an unexpected response.")
                content: object = message["content"]
                if content is not None and not isinstance(content, str):
                    raise SummaryError("OpenRouter returned an unexpected response.")
            except (ValueError, KeyError, TypeError, IndexError) as exc:
                raise SummaryError("OpenRouter returned an unexpected response.") from exc

            finish_reason = choice.get("finish_reason", "unknown")
            usage_value: object = body.get("usage")
            usage = usage_value if _is_response_object(usage_value) else {}
            details_value: object = usage.get("completion_tokens_details")
            details = details_value if _is_response_object(details_value) else {}
            diagnostic = (
                f"model={self.model}, finish_reason={finish_reason}, "
                f"completion_tokens={usage.get('completion_tokens', 'unknown')}, "
                f"reasoning_tokens={details.get('reasoning_tokens', 'unknown')}"
            )
            if finish_reason == "length" and attempt == 0:
                logger.warning(
                    "OpenRouter reached the token limit (%s); discarding incomplete output "
                    "and retrying once with max_tokens=%d.",
                    diagnostic,
                    retry_budget,
                )
                continue
            if finish_reason == "length":
                raise SummaryError(
                    f"OpenRouter reached the token limit after retry ({diagnostic}). "
                    "Incomplete output was not saved; use a shorter transcript or a model "
                    "that can complete the report within the output budget."
                )
            if finish_reason in {"content_filter", "error"}:
                raise SummaryError(f"OpenRouter generation did not complete ({diagnostic}).")
            if content and content.strip():
                return self._normalize_terms(content.strip())
            hint = "The provider produced no report text; check the model or provider status."
            raise SummaryError(f"OpenRouter returned an empty summary ({diagnostic}). {hint}")

        raise SummaryError("OpenRouter summary attempts exhausted.")

    def _post(self, payload: dict[str, Any]) -> requests.Response:
        """POST to OpenRouter, retrying transient upstream failures.

        A meeting report is built from dozens of sequential calls; without this,
        a single 429/5xx/network blip anywhere in the chain discarded the whole
        report after minutes of work.
        """

        api_key = os.getenv("OPENROUTER_API_KEY")
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        last_error: str | None = None
        for attempt in range(RETRY_ATTEMPTS):
            try:
                response = _SESSION.post(
                    OPENROUTER_CHAT_URL, headers=headers, json=payload, timeout=600
                )
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                delay = self._retry_delay(attempt, None)
            else:
                if response.status_code not in TRANSIENT_STATUS_CODES:
                    return response
                last_error = f"{response.status_code} - {response.text[:200]}"
                delay = self._retry_delay(attempt, response)
            if attempt + 1 == RETRY_ATTEMPTS:
                break
            logger.warning(
                "OpenRouter transient failure (%s); retrying in %.1f s (attempt %d/%d)",
                last_error,
                delay,
                attempt + 2,
                RETRY_ATTEMPTS,
            )
            time.sleep(delay)
        raise SummaryError(
            f"OpenRouter request failed after {RETRY_ATTEMPTS} attempts: {last_error}"
        )

    @staticmethod
    def _retry_delay(attempt: int, response: requests.Response | None) -> float:
        """Honour Retry-After when present, otherwise back off exponentially."""

        if response is not None:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                try:
                    return min(max(float(retry_after), 0.0), RETRY_MAX_DELAY_SECONDS)
                except ValueError:
                    pass
        delay = RETRY_BASE_DELAY_SECONDS * (2**attempt)
        jitter = random.uniform(0, RETRY_BASE_DELAY_SECONDS / 2)
        return min(delay + jitter, RETRY_MAX_DELAY_SECONDS)


class _AnthropicProvider:
    def __init__(self, model: str) -> None:
        self.model = model

    def summarize(
        self,
        transcript: str,
        task: str = "summary",
        meeting_type: str = "technical",
        tags: tuple[str, ...] = (),
        **_: Any,
    ) -> str:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise SummaryError("ANTHROPIC_API_KEY is not configured.")

        try:
            from anthropic import Anthropic
        except ImportError as exc:
            raise SummaryError("Install the `anthropic` package to use Anthropic summaries.") from exc

        client = Anthropic(api_key=api_key)
        response = client.messages.create(
            model=self.model,
            max_tokens=3000,
            system=_SYSTEM_PROMPT,
            messages=[
                {
                    "role": "user",
                    "content": _build_user_prompt(
                        transcript, task=task, meeting_type=meeting_type, tags=tags
                    ),
                }
            ],
        )
        return "\n".join(block.text for block in response.content if getattr(block, "type", "") == "text")

    def cleanup(self, transcript: str) -> str:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise SummaryError("ANTHROPIC_API_KEY is not configured.")
        try:
            from anthropic import Anthropic
        except ImportError as exc:
            raise SummaryError("Install the `anthropic` package to use Anthropic summaries.") from exc
        client = Anthropic(api_key=api_key)
        response = client.messages.create(
            model=self.model,
            max_tokens=2000,
            system="Corrige solo la transcripción. Conserva el significado, corrige puntuación y términos técnicos. No inventes información. Devuelve solo el texto limpio.",
            messages=[{"role": "user", "content": transcript}],
        )
        return "\n".join(block.text for block in response.content if getattr(block, "type", "") == "text")


class _GoogleProvider:
    def __init__(self, model: str) -> None:
        self.model = model

    def summarize(
        self,
        transcript: str,
        task: str = "summary",
        meeting_type: str = "technical",
        tags: tuple[str, ...] = (),
        **_: Any,
    ) -> str:
        api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise SummaryError("GOOGLE_API_KEY or GEMINI_API_KEY is not configured.")

        try:
            from google import genai
        except ImportError as exc:
            raise SummaryError("Install the `google-genai` package to use Google summaries.") from exc

        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=self.model,
            contents=(
                f"{_SYSTEM_PROMPT}\n\n"
                + _build_user_prompt(transcript, task=task, meeting_type=meeting_type, tags=tags)
            ),
        )
        if not response.text:
            raise SummaryError("Google GenAI returned an empty summary.")
        return response.text


class _LMStudioProvider:
    def __init__(self, base_url: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model or os.getenv("LMSTUDIO_MODEL", "local-model")

    def summarize(
        self,
        transcript: str,
        task: str = "summary",
        meeting_type: str = "technical",
        tags: tuple[str, ...] = (),
        **_: Any,
    ) -> str:
        chunks = _split_transcript(transcript, max_characters=4_000)
        if len(chunks) > 1:
            transcript = "\n\n".join(
                self._chat(
                    _SYSTEM_PROMPT,
                    "Extrae solo hechos, decisiones, tareas, responsables y riesgos del siguiente fragmento:\n\n" + chunk,
                    temperature=0.1,
                    max_tokens=600,
                )
                for chunk in chunks
            )
        return self._chat(
            _SYSTEM_PROMPT,
            _build_user_prompt(transcript, task=task, meeting_type=meeting_type, tags=tags),
            temperature=0.2,
            max_tokens=1500,
        )

    def cleanup(self, transcript: str) -> str:
        return "\n\n".join(
            self._chat(
                "Corrige solo la transcripción. Mantén el contenido original. Corrige puntuación, "
                "mayúsculas, fillers y términos técnicos. No inventes hechos ni decisiones. "
                "Devuelve solo el texto corregido. Usa el contexto de la reunión y el glosario técnico "
                "para resolver ambigüedades.",
                chunk,
                temperature=0.1,
                max_tokens=1000,
            )
            for chunk in _split_transcript(transcript)
        )

    def _chat(self, system_prompt: str, user_prompt: str, temperature: float, max_tokens: int) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "reasoning_effort": "none",
        }
        response = requests.post(
            f"{self.base_url}/chat/completions",
            headers={"Content-Type": "application/json"},
            json=payload,
            timeout=600,
        )
        if response.status_code >= 400:
            raise SummaryError(f"LM Studio request failed: {response.status_code} - {response.text[:400]}")
        response.encoding = "utf-8"
        body = response.json()
        try:
            return body["choices"][0]["message"]["content"].strip()
        except (KeyError, TypeError, IndexError) as exc:
            raise SummaryError(f"LM Studio returned an unexpected payload: {body}") from exc


_SYSTEM_PROMPT = """You are a senior technical meeting analyst. Write concise, professional Markdown in Spanish unless the transcript clearly uses another language. Do not invent decisions, owners, dates, or commitments that are not supported by the transcript. Use the meeting context and the technical glossary to resolve ambiguity."""


def _split_transcript(transcript: str, max_characters: int = 2_000) -> list[str]:
    """Split text at line boundaries for local models with limited context windows."""
    chunks: list[str] = []
    current_words: list[str] = []
    current_length = 0
    for word in transcript.split():
        word_length = len(word) + (1 if current_words else 0)
        if current_words and current_length + word_length > max_characters:
            chunks.append(" ".join(current_words))
            current_words = []
            current_length = 0
        current_words.append(word)
        current_length += word_length
    if current_words:
        chunks.append(" ".join(current_words))
    return chunks or [transcript]


def _build_user_prompt(
    transcript: str,
    task: str = "summary",
    meeting_type: str = "technical",
    tags: tuple[str, ...] | list[str] = (),
) -> str:
    meeting_label = {
        "technical": "técnica",
        "business": "de negocio",
        "general": "general",
    }.get(meeting_type, "general")
    if task == "analysis":
        return f"""Analiza esta reunión {meeting_label} y responde en español con estas secciones:

# Resumen ejecutivo
# Decisiones clave
# Riesgos y bloqueos
# Tareas / compromisos detectados
# Seguidores y preguntas abiertas
# Síntesis de sentimiento o nivel de acuerdo

Reunión:

{transcript}
"""

    if task == "title":
        etiquetas = ""
        if tags:
            etiquetas = (
                "\nEtiquetas que el usuario ya puso a esta reunión; úsalas como contexto "
                "(cliente, proyecto, tipo) y no las repitas literalmente si no aportan:\n"
                + ", ".join(tags)
                + "\n"
            )
        return f"""Escribe el título de esta reunión en español: entre 4 y 8 palabras que
digan de qué se habló y con quién, como las escribiría una persona en una agenda.
{etiquetas}
Reglas:
- Sin comillas, sin punto final, sin la palabra "reunión" si se puede evitar.
- Nada de saludos ni de nombres de archivo.
- Devuelve solo el título, en una línea.

Contenido:

{transcript}
"""

    if task == "compare":
        return f"""Compara estas reuniones y responde en español con estas secciones:

# Tendencias generales
# Diferencias clave entre reuniones
# Problemas recurrentes
# Tareas o decisiones que se repiten
# Recomendaciones de mejora

Transcripciones:

{transcript}
"""

    return f"""Create a meeting report with exactly these sections:

# Executive Summary
# Key Decisions
# Action Items / To-Do
# Technical Risks / Critical Points
# Open Questions
# Follow-up Recommendations

Transcript:

{transcript}
"""
