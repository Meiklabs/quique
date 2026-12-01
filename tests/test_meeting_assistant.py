import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

import core.config as config_module
from core.config import (
    DEFAULT_OPENROUTER_MODEL,
    AppConfig,
    GlossaryEntry,
    load_config,
    read_glossary_entries,
    resolve_initial_prompt,
    save_glossary_entries,
    _load_whisper_glossary,
)
from core.summarizer import CLEANED_TRANSCRIPT_FILENAME, MeetingSummarizer, SummaryConfig, SummaryError


class OpenRouterRetryTests(unittest.TestCase):
    """A long report is dozens of calls; one transient blip must not lose it."""

    def setUp(self):
        patcher = mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"})
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def provider():
        from core.summarizer import _OpenRouterProvider

        return _OpenRouterProvider(DEFAULT_OPENROUTER_MODEL)

    @staticmethod
    def response(status_code: int, content: str = "Resumen generado", headers=None):
        response = mock.Mock(status_code=status_code, headers=headers or {})
        response.text = f"status {status_code}"
        response.json.return_value = {
            "choices": [{"finish_reason": "stop", "message": {"content": content}}],
            "usage": {"completion_tokens": 10},
        }
        return response

    def test_retries_a_rate_limited_request(self):
        provider = self.provider()
        with (
            mock.patch(
                "core.summarizer._SESSION.post",
                side_effect=[self.response(429), self.response(200)],
            ) as post,
            mock.patch("core.summarizer.time.sleep") as sleep,
        ):
            summary = provider.summarize("Reunion breve.")

        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once()
        self.assertEqual(summary, "Resumen generado")

    def test_retries_connection_errors(self):
        provider = self.provider()
        with (
            mock.patch(
                "core.summarizer._SESSION.post",
                side_effect=[requests.ConnectionError("reset"), self.response(200)],
            ) as post,
            mock.patch("core.summarizer.time.sleep"),
        ):
            summary = provider.summarize("Reunion breve.")

        self.assertEqual(post.call_count, 2)
        self.assertEqual(summary, "Resumen generado")

    def test_honours_retry_after(self):
        provider = self.provider()
        with (
            mock.patch(
                "core.summarizer._SESSION.post",
                side_effect=[self.response(503, headers={"Retry-After": "7"}), self.response(200)],
            ),
            mock.patch("core.summarizer.time.sleep") as sleep,
        ):
            provider.summarize("Reunion breve.")

        sleep.assert_called_once_with(7.0)

    def test_gives_up_after_the_attempt_budget(self):
        provider = self.provider()
        with (
            mock.patch(
                "core.summarizer._SESSION.post", return_value=self.response(503)
            ) as post,
            mock.patch("core.summarizer.time.sleep"),
            self.assertRaisesRegex(SummaryError, "after 4 attempts"),
        ):
            provider.summarize("Reunion breve.")

        self.assertEqual(post.call_count, 4)

    def test_client_errors_are_not_retried(self):
        provider = self.provider()
        with (
            mock.patch(
                "core.summarizer._SESSION.post", return_value=self.response(400)
            ) as post,
            mock.patch("core.summarizer.time.sleep") as sleep,
            self.assertRaisesRegex(SummaryError, "400"),
        ):
            provider.summarize("Reunion breve.")

        self.assertEqual(post.call_count, 1)
        sleep.assert_not_called()


class GlossaryFileTests(unittest.TestCase):
    """The glossary is edited from the UI, so saving must preserve the file."""

    def test_saved_entries_round_trip_and_keep_the_comment_header(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "whisper_glossary.txt"
            path.write_text("# Header\nAndesur\n", encoding="utf-8")

            self.assertEqual(
                save_glossary_entries(
                    [GlossaryEntry("Andesur", ("ANDESUL",)), GlossaryEntry("Ignacio", ("Inacio",))],
                    path,
                ),
                path,
            )

            text = path.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("# Header\n"))
            self.assertIn("Andesur | ANDESUL", text)
            self.assertEqual(
                read_glossary_entries(path),
                [GlossaryEntry("Andesur", ("ANDESUL",)), GlossaryEntry("Ignacio", ("Inacio",))],
            )

    def test_saving_rejects_conflicting_variants_without_touching_the_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "whisper_glossary.txt"
            path.write_text("Nimbus | Nimbos\n", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "Conflicting glossary alias"):
                save_glossary_entries(
                    [GlossaryEntry("One", ("variant",)), GlossaryEntry("Two", ("VARIANT",))], path
                )

            self.assertEqual(path.read_text(encoding="utf-8"), "Nimbus | Nimbos\n")

    def test_duplicate_terms_are_rejected_before_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "whisper_glossary.txt"

            with self.assertRaisesRegex(ValueError, "Duplicate glossary term"):
                save_glossary_entries([GlossaryEntry("Ignacio"), GlossaryEntry("IGNACIO")], path)

            self.assertFalse(path.exists())

    def test_new_terms_reach_the_whisper_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "whisper_glossary.txt"
            save_glossary_entries(
                [GlossaryEntry("Andesur", ("ANDESUL",)), GlossaryEntry("Ignacio", ("Inacio",))], path
            )

            with mock.patch.dict(os.environ, {"WHISPER_GLOSSARY_PATH": str(path)}, clear=True):
                self.assertEqual(_load_whisper_glossary(), "Andesur, Ignacio.")
                self.assertEqual(resolve_initial_prompt(), "Andesur, Ignacio.")


class CleanedTranscriptTests(unittest.TestCase):
    """The improved copy is a separate deliverable from the raw transcript."""

    def test_cleanup_pass_saves_the_improved_copy_next_to_the_raw_one(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            provider = mock.Mock()
            provider.cleanup.return_value = "Reunion con Andesur"
            with mock.patch.object(MeetingSummarizer, "_create_provider", return_value=provider):
                path = MeetingSummarizer(SummaryConfig(cleanup_pass=True)).save_cleaned_transcript(
                    "Reunion con ANDESUL", output
                )

            self.assertEqual(path, output / CLEANED_TRANSCRIPT_FILENAME)
            self.assertEqual(path.read_text(encoding="utf-8-sig"), "Reunion con Andesur\n")

    def test_disabled_cleanup_writes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.assertIsNone(
                MeetingSummarizer(SummaryConfig()).save_cleaned_transcript("Texto", output)
            )
            self.assertFalse((output / CLEANED_TRANSCRIPT_FILENAME).exists())

    def test_provider_without_cleanup_writes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            provider = mock.Mock(spec=["summarize"])
            with mock.patch.object(MeetingSummarizer, "_create_provider", return_value=provider):
                self.assertIsNone(
                    MeetingSummarizer(SummaryConfig(provider="google", cleanup_pass=True))
                    .save_cleaned_transcript("Texto", output)
                )
            self.assertFalse((output / CLEANED_TRANSCRIPT_FILENAME).exists())


class SuggestedTitleTests(unittest.TestCase):
    """The name of a meeting: one short line, built with what the user knows."""

    def test_the_tags_reach_the_prompt_so_the_name_can_name_the_client(self):
        response = mock.Mock(status_code=200)
        response.json.return_value = {"choices": [{"message": {"content": "Andesur: renovacion y plan de enero"}}]}
        with (
            mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-openrouter-key"}, clear=True),
            mock.patch("core.summarizer._SESSION.post", return_value=response) as post,
        ):
            title = MeetingSummarizer(SummaryConfig(provider="openrouter")).suggest_title(
                "Se reviso la renovacion.", tags=("Andesur", "mineria")
            )

        prompt = post.call_args.kwargs["json"]["messages"][1]["content"]
        self.assertIn("Andesur, mineria", prompt)
        self.assertEqual(title, "Andesur: renovacion y plan de enero")

    def test_a_meeting_without_tags_gets_the_same_prompt_as_before(self):
        response = mock.Mock(status_code=200)
        response.json.return_value = {"choices": [{"message": {"content": "Cierre del trimestre"}}]}
        with (
            mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-openrouter-key"}, clear=True),
            mock.patch("core.summarizer._SESSION.post", return_value=response) as post,
        ):
            MeetingSummarizer(SummaryConfig(provider="openrouter")).suggest_title("Se cerro el trimestre.")

        prompt = post.call_args.kwargs["json"]["messages"][1]["content"]
        self.assertNotIn("Etiquetas", prompt)
        self.assertIn("Escribe el título de esta reunión", prompt)

    def test_the_title_comes_back_without_quotes_or_markdown(self):
        provider = mock.Mock()
        provider.summarize.return_value = '```\n"Renovación de Andesur"\n```'
        with mock.patch.object(MeetingSummarizer, "_create_provider", return_value=provider):
            title = MeetingSummarizer(SummaryConfig()).suggest_title("Texto")

        self.assertEqual(title, "Renovación de Andesur")
        self.assertEqual(provider.summarize.call_args.kwargs["task"], "title")

    def test_an_empty_text_is_refused_before_calling_the_provider(self):
        with self.assertRaises(SummaryError):
            MeetingSummarizer(SummaryConfig()).suggest_title("   ")


class MeetingAssistantTests(unittest.TestCase):
    def test_lmstudio_summary_config_is_supported(self):
        config = SummaryConfig(
            provider="lmstudio",
            lmstudio_base_url="http://localhost:1234/v1",
            lmstudio_model="local-model",
        )
        self.assertEqual(config.provider, "lmstudio")
        self.assertEqual(config.lmstudio_base_url, "http://localhost:1234/v1")
        self.assertEqual(config.lmstudio_model, "local-model")

    def test_openrouter_is_the_default_summary_provider_and_model(self):
        self.assertTrue(AppConfig().enable_diarization)
        self.assertEqual(AppConfig().summary_provider, "openrouter")
        self.assertEqual(AppConfig().openrouter_model, "nvidia/nemotron-3-ultra-550b-a55b")
        self.assertEqual(SummaryConfig().provider, "openrouter")
        self.assertEqual(SummaryConfig().openrouter_model, DEFAULT_OPENROUTER_MODEL)

    def test_diarization_can_be_disabled_with_environment_setting(self):
        with (
            mock.patch("core.config.load_dotenv"),
            mock.patch.dict(os.environ, {"WHISPER_ENABLE_DIARIZATION": "false"}, clear=True),
        ):
            self.assertFalse(load_config().enable_diarization)

    def test_a_relative_output_root_lands_under_the_project(self):
        with (
            mock.patch("core.config.load_dotenv"),
            mock.patch.dict(os.environ, {"MEIK_OUTPUT_ROOT": "outputs"}, clear=True),
        ):
            output_root = load_config().output_root

        self.assertTrue(output_root.is_absolute())
        self.assertEqual(output_root, config_module.PROJECT_ROOT / "outputs")

    def test_an_absolute_output_root_is_kept(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            with (
                mock.patch("core.config.load_dotenv"),
                mock.patch.dict(os.environ, {"MEIK_OUTPUT_ROOT": temporary_dir}, clear=True),
            ):
                self.assertEqual(load_config().output_root, Path(temporary_dir))

    def test_openrouter_uses_configured_model_and_bearer_key(self):
        response = mock.Mock(status_code=200)
        response.json.return_value = {"choices": [{"message": {"content": "Resumen generado"}}]}
        with (
            mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-openrouter-key"}, clear=True),
            mock.patch("core.summarizer._SESSION.post", return_value=response) as post,
        ):
            summary = MeetingSummarizer(
                SummaryConfig(provider="openrouter", openrouter_model="google/gemma-4-26b-a4b-it:free")
            ).build_meeting_analysis("Se acordó revisar el plan.")

        self.assertEqual(summary, "Resumen generado")
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer test-openrouter-key")
        self.assertEqual(post.call_args.kwargs["json"]["model"], "google/gemma-4-26b-a4b-it:free")
        self.assertIn("Decisiones clave", post.call_args.kwargs["json"]["messages"][1]["content"])

    def test_openrouter_uses_nemotron_default_model_in_request(self):
        response = mock.Mock(status_code=200)
        response.json.return_value = {"choices": [{"message": {"content": "Resumen generado"}}]}
        with (
            mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-openrouter-key"}, clear=True),
            mock.patch("core.summarizer._SESSION.post", return_value=response) as post,
        ):
            MeetingSummarizer(SummaryConfig()).build_meeting_analysis("Se acordó revisar el plan.")

        self.assertEqual(post.call_args.kwargs["json"]["model"], "nvidia/nemotron-3-ultra-550b-a55b")

    def test_openrouter_reports_missing_api_key(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(SummaryError, "OPENROUTER_API_KEY is not configured"):
                MeetingSummarizer(SummaryConfig(provider="openrouter")).build_meeting_analysis("Transcript")

    def test_openrouter_reports_api_errors(self):
        response = mock.Mock(status_code=401, text="Unauthorized")
        with (
            mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-openrouter-key"}, clear=True),
            mock.patch("core.summarizer._SESSION.post", return_value=response),
        ):
            with self.assertRaisesRegex(SummaryError, "OpenRouter request failed: 401"):
                MeetingSummarizer(SummaryConfig(provider="openrouter")).build_meeting_analysis("Transcript")

    def test_openrouter_disables_reasoning_for_visible_output(self):
        response = mock.Mock(status_code=200)
        response.json.return_value = {"choices": [{"message": {"content": "Report"}}]}
        with (
            mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}, clear=True),
            mock.patch("core.summarizer._SESSION.post", return_value=response) as post,
        ):
            MeetingSummarizer(SummaryConfig()).build_meeting_analysis("Transcript")

        self.assertEqual(post.call_args.kwargs["json"]["reasoning"], {"enabled": False})

    def test_openrouter_retries_empty_token_limited_output(self):
        empty_response = mock.Mock(status_code=200)
        empty_response.json.return_value = {
            "choices": [{
                "finish_reason": "length",
                "message": {"content": None, "reasoning": "Internal reasoning, not a report"},
            }],
            "usage": {"completion_tokens": 1500, "completion_tokens_details": {"reasoning_tokens": 1500}},
        }
        report_response = mock.Mock(status_code=200)
        report_response.json.return_value = {"choices": [{"message": {"content": "  Final report  "}}]}
        with (
            mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}, clear=True),
            mock.patch("core.summarizer._SESSION.post", side_effect=[empty_response, report_response]) as post,
            self.assertLogs("core.summarizer", level="WARNING") as logs,
        ):
            report = MeetingSummarizer(SummaryConfig()).build_meeting_analysis("Transcript")

        self.assertEqual(report, "Final report")
        self.assertEqual(post.call_count, 2)
        first_payload, second_payload = [call.kwargs["json"] for call in post.call_args_list]
        self.assertEqual(first_payload["max_tokens"], 4096)
        self.assertEqual(second_payload["max_tokens"], 16384)
        self.assertEqual(first_payload["messages"], second_payload["messages"])
        self.assertEqual(second_payload["reasoning"], {"enabled": False})
        self.assertNotIn("Internal reasoning", "\n".join(logs.output))

    def test_openrouter_limits_retries_and_reports_empty_response_details(self):
        response = mock.Mock(status_code=200)
        response.json.return_value = {
            "choices": [{"finish_reason": "length", "message": {"content": ""}}],
            "usage": {"completion_tokens": 6000, "completion_tokens_details": {"reasoning_tokens": 6000}},
        }
        with (
            mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}, clear=True),
            mock.patch("core.summarizer._SESSION.post", return_value=response) as post,
            self.assertLogs("core.summarizer", level="WARNING"),
            self.assertRaises(SummaryError) as error,
        ):
            MeetingSummarizer(SummaryConfig()).build_meeting_analysis("Transcript")

        self.assertEqual(post.call_count, 2)
        self.assertIn(DEFAULT_OPENROUTER_MODEL, str(error.exception))
        self.assertIn("finish_reason=length", str(error.exception))
        self.assertIn("reasoning_tokens=6000", str(error.exception))
        self.assertIn("token limit", str(error.exception))

    def test_openrouter_does_not_retry_other_empty_responses(self):
        responses: list[tuple[dict[str, str | None], str]] = [
            ({"content": " \n "}, "stop"),
            ({"content": None, "reasoning": "Do not use reasoning as the report"}, "stop"),
            ({"content": "", "refusal": "Cannot comply"}, "content_filter"),
        ]
        for message, finish_reason in responses:
            with self.subTest(message=message, finish_reason=finish_reason):
                response = mock.Mock(status_code=200)
                response.json.return_value = {"choices": [{"finish_reason": finish_reason, "message": message}]}
                with (
                    mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}, clear=True),
                    mock.patch("core.summarizer._SESSION.post", return_value=response) as post,
                    self.assertRaises(SummaryError) as error,
                ):
                    MeetingSummarizer(SummaryConfig()).build_meeting_analysis("Transcript")
                post.assert_called_once()
                self.assertIn(f"finish_reason={finish_reason}", str(error.exception))
                self.assertNotIn("Do not use reasoning", str(error.exception))

    def test_openrouter_reports_generation_errors_in_successful_http_responses(self):
        bodies: list[dict[str, object]] = [
            {"error": {"code": 502, "message": "Provider unavailable"}},
            {"choices": [{
                "finish_reason": "error",
                "error": {"code": 502, "message": "Provider unavailable"},
                "message": {"content": ""},
            }]},
        ]
        for body in bodies:
            with self.subTest(body=body):
                response = mock.Mock(status_code=200)
                response.json.return_value = body
                with (
                    mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}, clear=True),
                    mock.patch("core.summarizer._SESSION.post", return_value=response) as post,
                    self.assertRaisesRegex(SummaryError, "502.*Provider unavailable"),
                ):
                    MeetingSummarizer(SummaryConfig()).build_meeting_analysis("Transcript")
                post.assert_called_once()

    def test_openrouter_rejects_malformed_responses(self):
        bodies: list[object] = [
            None, [], {}, {"choices": []}, {"choices": [None]},
            {"choices": [{"message": None}]}, {"choices": [{"message": {"content": 123}}]},
        ]
        for body in bodies:
            with self.subTest(body=body):
                response = mock.Mock(status_code=200)
                response.json.return_value = body
                with (
                    mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}, clear=True),
                    mock.patch("core.summarizer._SESSION.post", return_value=response),
                    self.assertRaisesRegex(SummaryError, "unexpected response"),
                ):
                    MeetingSummarizer(SummaryConfig()).build_meeting_analysis("Transcript")

    def test_openrouter_reports_invalid_json_and_network_errors(self):
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}, clear=True):
            response = mock.Mock(status_code=200)
            response.json.side_effect = ValueError("Invalid JSON")
            with (
                mock.patch("core.summarizer._SESSION.post", return_value=response),
                self.assertRaisesRegex(SummaryError, "unexpected response"),
            ):
                MeetingSummarizer(SummaryConfig()).build_meeting_analysis("Transcript")
            with (
                mock.patch("core.summarizer._SESSION.post", side_effect=requests.Timeout("Timed out")),
                mock.patch("core.summarizer.time.sleep"),
                self.assertRaisesRegex(SummaryError, "OpenRouter request failed"),
            ):
                MeetingSummarizer(SummaryConfig()).build_meeting_analysis("Transcript")

    def test_openrouter_recovery_applies_to_chunks_cleanup_and_saved_reports(self):
        empty_response = mock.Mock(status_code=200)
        empty_response.json.return_value = {
            "choices": [{"finish_reason": "length", "message": {"content": ""}}],
        }
        report_response = mock.Mock(status_code=200)
        report_response.json.return_value = {"choices": [{"message": {"content": "Report"}}]}
        for operation, initial_budget in [("summary", 1200), ("cleanup", 2048)]:
            with self.subTest(operation=operation), tempfile.TemporaryDirectory() as directory:
                summarizer = MeetingSummarizer(SummaryConfig(cleanup_pass=True))
                with (
                    mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}, clear=True),
                    mock.patch("core.summarizer._SESSION.post",
                               side_effect=[empty_response, report_response, report_response, report_response]) as post,
                    self.assertLogs("core.summarizer", level="WARNING"),
                ):
                    if operation == "summary":
                        report_path = summarizer.summarize_to_file("word " * 1000, Path(directory))
                        self.assertEqual(report_path.read_text(encoding="utf-8-sig"), "Report\n")
                    else:
                        self.assertEqual(summarizer.cleanup_transcript("Transcript"), "Report")
                self.assertEqual(post.call_args_list[0].kwargs["json"]["max_tokens"], initial_budget)
                self.assertEqual(post.call_args_list[1].kwargs["json"]["max_tokens"], initial_budget * 4)

    def test_openrouter_sends_glossary_contents_to_every_processing_stage(self):
        response = mock.Mock(status_code=200)
        response.json.return_value = {"choices": [{"finish_reason": "stop", "message": {"content": "Nimbus"}}]}
        with tempfile.TemporaryDirectory() as directory:
            glossary_path = Path(directory) / "dictionary.txt"
            glossary_path.write_text("# Not a term\nNimbus\nCustomProject\n", encoding="utf-8")
            with (
                mock.patch.dict(os.environ, {
                    "OPENROUTER_API_KEY": "test-key",
                    "WHISPER_GLOSSARY_PATH": str(glossary_path),
                }, clear=True),
                mock.patch("core.summarizer._SESSION.post", return_value=response) as post,
            ):
                summarizer = MeetingSummarizer(SummaryConfig(cleanup_pass=True))
                summarizer.cleanup_transcript("Nimbos")
                summarizer.summarize_to_file("Nimbos " * 700, Path(directory))
                summarizer.build_meeting_analysis("Nimbos")
                summarizer.compare_meetings(["Nimbos", "CustomProject"])

            self.assertGreaterEqual(post.call_count, 6)
            for call in post.call_args_list:
                system_prompt = call.kwargs["json"]["messages"][0]["content"]
                self.assertIn("Nimbus, CustomProject.", system_prompt)
                self.assertNotIn("# Not a term", system_prompt)
                self.assertIn("No inventes equivalencias", system_prompt)

    def test_openrouter_respects_glossary_override(self):
        response = mock.Mock(status_code=200)
        response.json.return_value = {"choices": [{"message": {"content": "Report"}}]}
        with (
            mock.patch.dict(os.environ, {
                "OPENROUTER_API_KEY": "test-key", "WHISPER_GLOSSARY": "OverrideProject",
            }, clear=True),
            mock.patch("core.summarizer._SESSION.post", return_value=response) as post,
        ):
            MeetingSummarizer(SummaryConfig()).build_meeting_analysis("Transcript")
        self.assertIn("OverrideProject", post.call_args.kwargs["json"]["messages"][0]["content"])

    def test_openrouter_reports_unreadable_glossary(self):
        with (
            mock.patch("core.summarizer._load_whisper_glossary_data", side_effect=OSError("Permission denied")),
            self.assertRaisesRegex(SummaryError, "Cannot load the summary glossary"),
        ):
            MeetingSummarizer(SummaryConfig()).build_meeting_analysis("Transcript")

    def test_openrouter_retries_truncated_text_before_saving(self):
        truncated = mock.Mock(status_code=200)
        truncated.json.return_value = {
            "choices": [{"finish_reason": "length", "message": {"content": "Incomplete report"}}],
        }
        complete = mock.Mock(status_code=200)
        complete.json.return_value = {
            "choices": [{"finish_reason": "stop", "message": {"content": "Complete report"}}],
        }
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}, clear=True),
            mock.patch("core.summarizer._SESSION.post", side_effect=[truncated, complete]) as post,
            self.assertLogs("core.summarizer", level="WARNING"),
        ):
            path = MeetingSummarizer(SummaryConfig()).summarize_to_file("Transcript", Path(directory))
            self.assertEqual(path.read_text(encoding="utf-8-sig"), "Complete report\n")
            self.assertEqual(post.call_count, 2)

    def test_glossary_aliases_normalize_requests_and_reports_without_changing_other_names(self):
        response = mock.Mock(status_code=200)
        response.json.return_value = {
            "choices": [{"finish_reason": "stop", "message": {"content": "NIMBOS, ACME/AC Group; notNimbos"}}],
        }
        with tempfile.TemporaryDirectory() as directory:
            glossary_path = Path(directory) / "glossary.txt"
            glossary_path.write_text("Nimbus | Nimbos\n", encoding="utf-8")
            with (
                mock.patch.dict(os.environ, {
                    "OPENROUTER_API_KEY": "test-key", "WHISPER_GLOSSARY_PATH": str(glossary_path),
                }, clear=True),
                mock.patch("core.summarizer._SESSION.post", return_value=response) as post,
            ):
                self.assertEqual(_load_whisper_glossary(), "Nimbus.")
                result = MeetingSummarizer(SummaryConfig()).build_meeting_analysis("Nimbos, ACME/AC Group.")
                self.assertEqual(result, "Nimbus, ACME/AC Group; notNimbos")
                prompt = post.call_args.kwargs["json"]["messages"][1]["content"]
                self.assertIn("Nimbus, ACME/AC Group.", prompt)
                self.assertNotIn("Nimbos", prompt)

    def test_conflicting_glossary_aliases_are_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            glossary_path = Path(directory) / "glossary.txt"
            glossary_path.write_text("One | variant\nTwo | VARIANT\n", encoding="utf-8")
            with (
                mock.patch.dict(os.environ, {"WHISPER_GLOSSARY_PATH": str(glossary_path)}, clear=True),
                self.assertRaisesRegex(SummaryError, "Conflicting glossary alias"),
            ):
                MeetingSummarizer(SummaryConfig()).build_meeting_analysis("Transcript")

    def test_openrouter_never_overwrites_report_with_truncated_output(self):
        response = mock.Mock(status_code=200)
        response.json.return_value = {
            "choices": [{"finish_reason": "length", "message": {"content": "Incomplete report"}}],
        }
        for existing_report in [False, True]:
            with self.subTest(existing_report=existing_report), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "meeting_report.md"
                if existing_report:
                    path.write_text("Original report", encoding="utf-8")
                with (
                    mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}, clear=True),
                    mock.patch("core.summarizer._SESSION.post", return_value=response) as post,
                    self.assertLogs("core.summarizer", level="WARNING"),
                    self.assertRaisesRegex(SummaryError, "Incomplete output was not saved"),
                ):
                    MeetingSummarizer(SummaryConfig()).summarize_to_file("Transcript", Path(directory))
                self.assertEqual(post.call_count, 2)
                self.assertEqual(path.exists(), existing_report)
                if existing_report:
                    self.assertEqual(path.read_text(encoding="utf-8"), "Original report")

    def test_openrouter_does_not_use_truncated_chunks_in_final_report(self):
        truncated = mock.Mock(status_code=200)
        truncated.json.return_value = {
            "choices": [{"finish_reason": "length", "message": {"content": "Incomplete facts"}}],
        }
        complete = mock.Mock(status_code=200)
        complete.json.return_value = {
            "choices": [{"finish_reason": "stop", "message": {"content": "Complete facts"}}],
        }
        with (
            mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}, clear=True),
            mock.patch("core.summarizer._SESSION.post", side_effect=[truncated, complete, complete, complete]) as post,
            self.assertLogs("core.summarizer", level="WARNING"),
            tempfile.TemporaryDirectory() as directory,
        ):
            MeetingSummarizer(SummaryConfig()).summarize_to_file("word " * 1000, Path(directory))
        self.assertEqual(post.call_count, 4)
        final_prompt = post.call_args.kwargs["json"]["messages"][1]["content"]
        self.assertIn("Complete facts", final_prompt)
        self.assertNotIn("Incomplete facts", final_prompt)

    def test_meeting_tools_exist(self):
        summarizer = MeetingSummarizer(SummaryConfig(provider="lmstudio"))
        self.assertTrue(hasattr(summarizer, "cleanup_transcript"))
        self.assertTrue(hasattr(summarizer, "build_meeting_analysis"))
        self.assertTrue(hasattr(summarizer, "compare_meetings"))


if __name__ == "__main__":
    unittest.main()
