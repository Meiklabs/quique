"""Diagnostics for the configured summary provider.

The summary step talks to a third party, so "it stopped working" can mean a bad
key, an exhausted budget, a model that was delisted, or a transient outage. This
module answers those questions without sending any meeting content.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Callable

import requests

from core.summarizer import OPENROUTER_KEY_URL, OPENROUTER_MODELS_URL

REQUEST_TIMEOUT_SECONDS = 60.0


@dataclass
class ProviderCheck:
    """Result of checking one provider configuration."""

    ok: bool = True
    lines: list[str] = field(default_factory=list)

    def add(self, line: str) -> None:
        self.lines.append(line)

    def fail(self, line: str) -> None:
        self.ok = False
        self.lines.append(f"ERROR: {line}")


def mask_key(api_key: str) -> str:
    """Return a key preview that is safe to paste into a bug report."""

    if len(api_key) <= 12:
        return "<set>"
    return f"{api_key[:8]}...{api_key[-4:]}"


def check_openrouter(
    model: str,
    api_key: str | None = None,
    *,
    session: requests.Session | None = None,
    live_probe: Callable[[], str] | None = None,
) -> ProviderCheck:
    """Verify key, budget, model availability and (optionally) one real call."""

    check = ProviderCheck()
    api_key = api_key or os.getenv("OPENROUTER_API_KEY")
    http = session or requests.Session()

    if not api_key:
        check.fail("OPENROUTER_API_KEY no esta configurada en .env")
        return check
    check.add(f"API key: {mask_key(api_key)}")
    check.add(f"Modelo configurado: {model}")

    headers = {"Authorization": f"Bearer {api_key}"}
    try:
        response = http.get(OPENROUTER_KEY_URL, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS)
    except (requests.RequestException, OSError) as exc:
        check.fail(f"no se pudo consultar el estado de la key: {exc}")
        return check
    if response.status_code >= 400:
        check.fail(f"la key fue rechazada ({response.status_code}): {response.text[:200]}")
        return check

    key_data = _as_object(_as_object(response.json()).get("data"))
    limit = key_data.get("limit")
    remaining = key_data.get("limit_remaining")
    if isinstance(limit, (int, float)) and isinstance(remaining, (int, float)):
        check.add(f"Presupuesto: {remaining:.2f} USD disponibles de {limit:.2f}")
        if remaining <= 0:
            check.fail("el presupuesto de la key esta agotado hasta el proximo reinicio")
    else:
        check.add("Presupuesto: la key no tiene limite declarado")

    try:
        response = http.get(OPENROUTER_MODELS_URL, timeout=REQUEST_TIMEOUT_SECONDS)
        response.raise_for_status()
        models = _as_object(response.json()).get("data") or []
    except (requests.RequestException, OSError, ValueError) as exc:
        check.fail(f"no se pudo leer el catalogo de modelos: {exc}")
        return check

    entry = next(
        (item for item in models if isinstance(item, dict) and item.get("id") == model), None
    )
    if entry is None:
        check.fail(
            f"el modelo '{model}' no esta en el catalogo de OpenRouter; elige otro con "
            "`OPENROUTER_MODEL` o desde el panel de proveedores"
        )
    else:
        top = _as_object(entry.get("top_provider"))
        check.add(
            f"Modelo disponible: contexto {entry.get('context_length', '?')} tokens, "
            f"salida maxima {top.get('max_completion_tokens', '?')} tokens"
        )

    if live_probe is None:
        return check
    try:
        text = live_probe()
    except Exception as exc:  # the probe reports the provider message already
        check.fail(f"la llamada real fallo: {exc}")
        return check
    if not text.strip():
        check.fail("la llamada real devolvio una respuesta vacia")
    else:
        check.add(f"Llamada real correcta ({len(text)} caracteres de respuesta)")
    return check


def _as_object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}
