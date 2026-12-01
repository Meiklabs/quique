from __future__ import annotations

import hashlib
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import requests

from core.config import AppConfig
from core.supabase_sync import (
    SupabaseConfigError,
    SupabaseSyncConfig,
    SupabaseSyncError,
    build_meeting_row,
    push_meeting,
    sync_config_from_app,
    sync_meeting,
)


class _FakeResponse:
    def __init__(self, status_code: int = 201, payload: object = None, text: str = "") -> None:
        self.status_code = status_code
        self.payload = [] if payload is None else payload
        self.text = text
        self.content = b"[]" if payload is None else b"{}"

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300

    def json(self) -> object:
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class _FakeSession:
    """Stand-in for ``requests.Session`` that records the one upload."""

    def __init__(self, response: object = None, error: Exception | None = None) -> None:
        self.response = response if response is not None else _FakeResponse()
        self.error = error
        self.calls: list[tuple[str, dict]] = []

    def post(self, url: str, **kwargs: object) -> object:
        self.calls.append((url, dict(kwargs)))
        if self.error is not None:
            raise self.error
        return self.response


def _config(**overrides: object) -> SupabaseSyncConfig:
    settings: dict = {
        "url": "https://project.supabase.co",
        "service_key": "service-role-key",
        "cliente": "Acme Group",
        "tipo": "gerencia",
        "fuente": "manual",
    }
    settings.update(overrides)
    return SupabaseSyncConfig(**settings)


def _write_wav(path: Path, seconds: float) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16_000)
        handle.writeframes(b"\x00\x00" * int(16_000 * seconds))


class MeetingRowTests(unittest.TestCase):
    """The folder the pipeline writes has to become a valid registry row."""

    def _meeting(self, directory: Path, *, transcript: str | None = None) -> Path:
        meeting = directory / "20261126_091017"
        meeting.mkdir(parents=True)
        body = transcript or (
            "[Yo] Definimos el alcance del proyecto para el trimestre.\n"
            "[Participante 1] De acuerdo, lo revisamos el viernes.\n"
        )
        (meeting / "transcript_raw.txt").write_text(body, encoding="utf-8")
        (meeting / "meeting_report.md").write_text("# Executive Summary\nResumen.\n", encoding="utf-8")
        (meeting / "meeting_analysis.md").write_text("# Analisis\nDetalle.\n", encoding="utf-8")
        return meeting

    def test_the_row_follows_the_columns_the_table_already_uses(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting = self._meeting(Path(temporary_dir))
            _write_wav(meeting / "meeting_audio.wav", 1.0)

            row = build_meeting_row(meeting, _config()).row

        self.assertEqual(row["cliente"], "Acme Group")
        self.assertEqual(row["fecha"], "2026-11-26")
        self.assertEqual(row["hora_inicio"], "09:10:17")
        self.assertEqual(row["hora_fin"], "09:10:18")
        self.assertEqual(row["tipo"], "gerencia")
        self.assertEqual(row["fuente"], "manual")
        self.assertEqual(row["titulo"], "Definimos el alcance del proyecto para el trimestre")
        self.assertEqual(row["participantes"], ["Yo", "Participante 1"])
        self.assertEqual(
            row["transcripcion"],
            "[Yo] Definimos el alcance del proyecto para el trimestre.\n"
            "[Participante 1] De acuerdo, lo revisamos el viernes.",
        )
        # The table is unique on this pair, so it is what makes re-uploads idempotent.
        self.assertEqual(row["hash_transcripcion"], hashlib.md5(row["transcripcion"].encode()).hexdigest())
        # `procesada` belongs to the consulting pipeline and must never be reset.
        self.assertNotIn("procesada", row)

    def test_the_report_and_the_analysis_travel_together_as_the_summary(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting = self._meeting(Path(temporary_dir))

            row = build_meeting_row(meeting, _config()).row

        self.assertEqual(row["resumen"], "# Executive Summary\nResumen.\n\n# Analisis\nDetalle.")

    def test_the_cleaned_transcript_wins_over_the_raw_one(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting = self._meeting(Path(temporary_dir))
            (meeting / "transcript_cleaned.md").write_text("[Yo] Hola, Kubernetes.\n", encoding="utf-8")

            payload = build_meeting_row(meeting, _config())

        self.assertEqual(payload.row["transcripcion"], "[Yo] Hola, Kubernetes.")
        self.assertEqual(
            payload.row["hash_transcripcion"],
            hashlib.md5("[Yo] Hola, Kubernetes.".encode()).hexdigest(),
        )

    def test_the_manual_title_wins_and_the_local_speaker_gets_a_real_name(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting = self._meeting(Path(temporary_dir))
            (meeting / "meeting_title.txt").write_text("Comité de gerencia", encoding="utf-8")

            row = build_meeting_row(meeting, _config(user_name="Ana Pérez")).row

        self.assertEqual(row["titulo"], "Comité de gerencia")
        self.assertEqual(row["participantes"], ["Ana Pérez", "Participante 1"])

    def test_a_meeting_without_transcript_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting = Path(temporary_dir) / "20261126_091017"
            meeting.mkdir()

            with self.assertRaises(SupabaseSyncError):
                build_meeting_row(meeting, _config())


class PushMeetingTests(unittest.TestCase):
    def test_the_upsert_declares_the_conflict_key(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting = self._meeting_dir(Path(temporary_dir))
            session = _FakeSession(_FakeResponse(201, [{"id": "row-1"}]))

            result = push_meeting(meeting, _config(), session=session)

        url, kwargs = session.calls[0]
        self.assertEqual(url, "https://project.supabase.co/rest/v1/consultoria_reuniones")
        self.assertEqual(kwargs["params"], {"on_conflict": "cliente,hash_transcripcion"})
        self.assertEqual(kwargs["headers"]["apikey"], "service-role-key")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer service-role-key")
        self.assertIn("resolution=merge-duplicates", kwargs["headers"]["Prefer"])
        self.assertNotIn("procesada", kwargs["json"])
        self.assertTrue(result.created)
        self.assertEqual(result.row_id, "row-1")

    def test_an_existing_meeting_is_reported_as_updated(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting = self._meeting_dir(Path(temporary_dir))
            session = _FakeSession(_FakeResponse(200, [{"id": "row-1"}]))

            result = push_meeting(meeting, _config(), session=session)

        self.assertFalse(result.created)
        self.assertEqual(result.cliente, "Acme Group")

    def test_a_rejected_row_names_the_database_message_without_the_key(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting = self._meeting_dir(Path(temporary_dir))
            session = _FakeSession(
                _FakeResponse(
                    400,
                    {
                        "message": 'violates check constraint "consultoria_reuniones_fuente_check"',
                        "details": "Failing row contains (..., otro, ...)",
                    },
                )
            )

            with self.assertRaises(SupabaseSyncError) as caught:
                push_meeting(meeting, _config(), session=session)

        message = str(caught.exception)
        self.assertIn("400", message)
        self.assertIn("consultoria_reuniones_fuente_check", message)
        self.assertNotIn("service-role-key", message)

    def test_an_unreachable_project_is_a_sync_error(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting = self._meeting_dir(Path(temporary_dir))
            session = _FakeSession(error=requests.ConnectionError("connection refused"))

            with self.assertRaises(SupabaseSyncError) as caught:
                push_meeting(meeting, _config(), session=session)

        self.assertIn("connection refused", str(caught.exception))

    @staticmethod
    def _meeting_dir(directory: Path) -> Path:
        meeting = directory / "20261126_091017"
        meeting.mkdir(parents=True, exist_ok=True)
        (meeting / "transcript_raw.txt").write_text("[Yo] Hola.\n", encoding="utf-8")
        return meeting


class SyncConfigTests(unittest.TestCase):
    def test_an_unknown_tipo_is_refused_before_any_request(self):
        with self.assertRaises(SupabaseConfigError):
            _config(tipo="junta")

    def test_an_unknown_fuente_is_refused(self):
        with self.assertRaises(SupabaseConfigError):
            _config(fuente="quique")

    def test_nothing_is_configured_without_url_and_key(self):
        self.assertIsNone(sync_config_from_app(AppConfig()))
        self.assertIsNone(sync_config_from_app(AppConfig(supabase_url="https://x.supabase.co")))
        self.assertIsNone(
            sync_config_from_app(AppConfig(supabase_enabled=False, supabase_url="https://x", supabase_service_key="k"))
        )

    def test_a_mock_config_never_looks_configured(self):
        """MeetingSession tests pass a Mock; it must not reach the network."""

        self.assertIsNone(sync_config_from_app(mock.Mock()))

    def test_the_settings_come_from_the_application_config(self):
        config = sync_config_from_app(
            AppConfig(
                supabase_url="https://project.supabase.co/",
                supabase_service_key=" service-role-key ",
                supabase_cliente="Acme Group",
                supabase_tipo="equipo",
                supabase_fuente="teams",
                user_name="Ana",
            )
        )

        assert config is not None
        self.assertEqual(config.endpoint, "https://project.supabase.co/rest/v1/consultoria_reuniones")
        self.assertEqual(config.service_key, "service-role-key")
        self.assertEqual(config.tipo, "equipo")
        self.assertEqual(config.fuente, "teams")
        self.assertEqual(config.user_name, "Ana")

    def test_the_key_never_appears_in_the_representation(self):
        self.assertNotIn("service-role-key", repr(_config()))

    def test_an_unconfigured_application_uploads_nothing(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            meeting = Path(temporary_dir) / "20261126_091017"
            meeting.mkdir()
            session = _FakeSession()

            result = sync_meeting(meeting, AppConfig(), session=session)

        self.assertIsNone(result)
        self.assertEqual(session.calls, [])


if __name__ == "__main__":
    unittest.main()
