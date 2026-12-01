"""Check that the configured summary provider works, without sending a meeting.

Usage:
    python check_summary.py              # key, budget, model and one real call
    python check_summary.py --no-call    # skip the paid call
"""

from __future__ import annotations

import sys

import main
from core.config import load_config
from core.summary_diagnostics import check_openrouter
from core.summarizer import MeetingSummarizer, SummaryConfig


def _live_probe(model: str):
    """Run one tiny completion through the same code path the app uses."""

    def probe() -> str:
        summarizer = MeetingSummarizer(
            SummaryConfig(provider="openrouter", openrouter_model=model)
        )
        return summarizer.build_meeting_analysis(
            "Reunion de prueba de conectividad. Un participante confirma que la prueba responde."
        )

    return probe


def main_check() -> int:
    main._force_utf8_console()
    args = sys.argv[1:]
    live = "--no-call" not in args
    config = load_config()

    print(f"Proveedor configurado: {config.summary_provider}")
    if config.summary_provider != "openrouter":
        print("Este diagnostico solo cubre OpenRouter; revisa el proveedor configurado.")
        return 2

    probe = None
    if live:
        probe = _live_probe(config.openrouter_model)
    check = check_openrouter(config.openrouter_model, live_probe=probe)
    for line in check.lines:
        print(f" - {line}")
    if check.ok:
        print("Resultado: OpenRouter responde correctamente.")
        return 0
    print("Resultado: hay un problema con el resumen (ver lineas ERROR).")
    return 1


if __name__ == "__main__":
    raise SystemExit(main_check())
