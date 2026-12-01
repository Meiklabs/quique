"""Tests for the summary-provider diagnostics.

"Summaries stopped working" is either a key, a budget, a delisted model or a
transient outage; the diagnostic has to name which one without sending meeting
content.
"""

from __future__ import annotations

import unittest
from unittest import mock

from core.summary_diagnostics import check_openrouter, mask_key


class FakeResponse:
    def __init__(self, status_code: int, payload: object) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = str(payload)[:200]

    def json(self) -> object:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise ValueError(f"status {self.status_code}")


class FakeSession:
    def __init__(self, key_response: FakeResponse, models_response: FakeResponse) -> None:
        self.key_response = key_response
        self.models_response = models_response

    def get(self, url: str, **_kwargs) -> FakeResponse:
        return self.key_response if url.endswith("/key") else self.models_response


def key_payload(limit: float | None, remaining: float | None) -> dict:
    return {"data": {"limit": limit, "limit_remaining": remaining}}


def models_payload(*model_ids: str) -> dict:
    return {
        "data": [
            {"id": model_id, "context_length": 262_144, "top_provider": {"max_completion_tokens": 16_384}}
            for model_id in model_ids
        ]
    }


class SummaryDiagnosticsTests(unittest.TestCase):
    def test_missing_key_is_reported(self):
        check = check_openrouter("model/x", api_key="")

        self.assertFalse(check.ok)
        self.assertIn("OPENROUTER_API_KEY", check.lines[-1])

    def test_rejected_key_is_reported(self):
        session = FakeSession(FakeResponse(401, {"error": "invalid"}), FakeResponse(200, models_payload()))

        check = check_openrouter("model/x", api_key="sk-or-v1-secret", session=session)

        self.assertFalse(check.ok)
        self.assertIn("rechazada", check.lines[-1])

    def test_exhausted_budget_is_reported(self):
        session = FakeSession(FakeResponse(200, key_payload(50, 0)), FakeResponse(200, models_payload("model/x")))

        check = check_openrouter("model/x", api_key="sk-or-v1-secret", session=session)

        self.assertFalse(check.ok)
        self.assertIn("presupuesto de la key esta agotado", "\n".join(check.lines))

    def test_delisted_model_is_reported_with_its_name(self):
        session = FakeSession(
            FakeResponse(200, key_payload(50, 20)), FakeResponse(200, models_payload("other/model"))
        )

        check = check_openrouter("model/gone", api_key="sk-or-v1-secret", session=session)

        self.assertFalse(check.ok)
        self.assertIn("model/gone", check.lines[-1])

    def test_healthy_configuration_reports_limits(self):
        session = FakeSession(
            FakeResponse(200, key_payload(50, 12.5)), FakeResponse(200, models_payload("model/x"))
        )

        check = check_openrouter("model/x", api_key="sk-or-v1-secret", session=session)

        self.assertTrue(check.ok)
        joined = "\n".join(check.lines)
        self.assertIn("12.50 USD", joined)
        self.assertIn("salida maxima 16384", joined)

    def test_live_probe_failure_is_reported(self):
        session = FakeSession(
            FakeResponse(200, key_payload(50, 12.5)), FakeResponse(200, models_payload("model/x"))
        )

        def probe() -> str:
            raise RuntimeError("OpenRouter request failed: 429 - rate limited")

        check = check_openrouter("model/x", api_key="sk-or-v1-secret", session=session, live_probe=probe)

        self.assertFalse(check.ok)
        self.assertIn("429", check.lines[-1])

    def test_live_probe_success_is_reported(self):
        session = FakeSession(
            FakeResponse(200, key_payload(50, 12.5)), FakeResponse(200, models_payload("model/x"))
        )

        check = check_openrouter(
            "model/x", api_key="sk-or-v1-secret", session=session, live_probe=lambda: "ok"
        )

        self.assertTrue(check.ok)
        self.assertIn("Llamada real correcta", check.lines[-1])

    def test_mask_never_returns_the_whole_key(self):
        masked = mask_key("sk-or-v1-1234567890abcdef")

        self.assertNotIn("1234567890abcdef", masked)
        self.assertTrue(masked.startswith("sk-or-v1"))

    def test_unreachable_provider_is_reported(self):
        session = mock.Mock()
        session.get.side_effect = OSError("network down")

        check = check_openrouter("model/x", api_key="sk-or-v1-secret", session=session)

        self.assertFalse(check.ok)
        self.assertIn("no se pudo consultar", check.lines[-1])


if __name__ == "__main__":
    unittest.main()
