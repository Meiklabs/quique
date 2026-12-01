"""Tests for the running-capture decisions.

These cover the policy that decides when the desktop window warns, asks, or
stops a recording. It is plain Python, so the whole timing behaviour is tested
without a Tk window or an audio device.
"""

from __future__ import annotations

import unittest

from core.capture_watch import (
    VOICE_PROMPT_IDLE_SECONDS,
    CaptureSnapshot,
    CaptureWatch,
    CaptureWatchConfig,
)


def snapshot(
    *,
    elapsed: float = 600.0,
    silence: float = 0.0,
    voice_silence: float = 0.0,
    audio: bool = True,
    voice: bool = True,
    stalled: float = 0.0,
    system_voice_silence: float = 0.0,
    system_voice: bool = True,
    free_disk_gb: float | None = 100.0,
) -> CaptureSnapshot:
    return CaptureSnapshot(
        elapsed_seconds=elapsed,
        silence_seconds=silence,
        voice_silence_seconds=voice_silence,
        has_audio_activity=audio,
        has_voice_activity=voice,
        system_stalled_seconds=stalled,
        system_voice_silence_seconds=system_voice_silence,
        has_system_voice=system_voice,
        free_disk_gb=free_disk_gb,
    )


class CaptureWatchTests(unittest.TestCase):
    def setUp(self):
        self.watch = CaptureWatch(CaptureWatchConfig())

    def test_a_healthy_capture_needs_nothing(self):
        decision = self.watch.evaluate(snapshot())

        self.assertIsNone(decision.notice)
        self.assertIsNone(decision.popup)
        self.assertFalse(decision.prompt_voice)
        self.assertFalse(decision.stops_recording)

    def test_a_meeting_channel_with_data_but_no_voice_is_reported(self):
        decision = self.watch.evaluate(
            snapshot(system_voice_silence=120.0, system_voice=False)
        )

        self.assertIn("No se detecta voz de la reunion", decision.notice or "")
        self.assertIn("SIN VOZ DE REUNION", decision.popup or "")
        self.assertFalse(decision.stops_recording)

    def test_the_missing_meeting_voice_notice_waits_while_the_channel_has_voice(self):
        decision = self.watch.evaluate(snapshot(system_voice_silence=10.0))

        self.assertIsNone(decision.notice)

    def test_the_missing_meeting_voice_notice_needs_someone_talking(self):
        decision = self.watch.evaluate(
            snapshot(system_voice_silence=600.0, system_voice=False, voice=False)
        )

        self.assertIsNone(decision.notice)

    def test_a_stalled_channel_wins_over_the_missing_voice_notice(self):
        decision = self.watch.evaluate(
            snapshot(stalled=600.0, system_voice_silence=600.0, system_voice=False)
        )

        self.assertIn("dejo de llegar", decision.notice or "")

    def test_stalled_meeting_audio_is_reported_with_its_minute(self):
        decision = self.watch.evaluate(snapshot(elapsed=1_800.0, stalled=600.0))

        self.assertIn("dejo de llegar en el minuto 20", decision.notice or "")
        self.assertIn("SIN AUDIO DE REUNION", decision.popup or "")
        self.assertFalse(decision.stops_recording)

    def test_the_continuity_prompt_coexists_with_a_stall_notice(self):
        decision = self.watch.evaluate(snapshot(stalled=600.0, voice_silence=300.0))

        self.assertIn("dejo de llegar", decision.notice or "")
        self.assertTrue(decision.prompt_voice)

    def test_silence_counts_down_before_stopping(self):
        decision = self.watch.evaluate(snapshot(silence=540.0))

        self.assertIn("00:09:00", decision.notice or "")
        self.assertIn("00:01:00", decision.notice or "")
        self.assertFalse(decision.stops_recording)

    def test_silence_stops_the_recording_at_the_limit(self):
        decision = self.watch.evaluate(snapshot(silence=601.0))

        self.assertTrue(decision.stops_recording)
        self.assertIn("detenida automaticamente", decision.stop_reason or "")

    def test_silence_never_stops_a_capture_that_has_no_audio(self):
        decision = self.watch.evaluate(snapshot(silence=3_600.0, audio=False))

        self.assertFalse(decision.stops_recording)
        self.assertIsNone(decision.notice)

    def test_disabled_autostop_only_warns(self):
        decision = self.watch.evaluate(snapshot(silence=3_600.0), silence_autostop_enabled=False)

        self.assertFalse(decision.stops_recording)
        self.assertIn("desactivada", decision.notice or "")

    def test_zero_timeout_disables_the_autostop_entirely(self):
        watch = CaptureWatch(CaptureWatchConfig(silence_autostop_seconds=0.0))

        decision = watch.evaluate(snapshot(silence=3_600.0))

        self.assertFalse(decision.stops_recording)
        self.assertIn("desactivada", decision.notice or "")

    def test_voice_prompt_appears_after_the_configured_voice_silence(self):
        watch = CaptureWatch(CaptureWatchConfig(voice_prompt_seconds=120.0))

        decision = watch.evaluate(snapshot(voice_silence=120.0))

        self.assertTrue(decision.prompt_voice)

    def test_voice_prompt_waits_while_voice_is_present(self):
        decision = self.watch.evaluate(snapshot(voice_silence=30.0))

        self.assertFalse(decision.prompt_voice)

    def test_voice_prompt_is_not_asked_for_a_silent_recording(self):
        decision = self.watch.evaluate(snapshot(voice_silence=3_600.0, voice=False))

        self.assertFalse(decision.prompt_voice)

    def test_answering_continue_reschedules_the_prompt(self):
        self.watch.snooze_voice_prompt(130.0)

        decision = self.watch.evaluate(snapshot(voice_silence=200.0))
        self.assertFalse(decision.prompt_voice)

        decision = self.watch.evaluate(snapshot(voice_silence=251.0))
        self.assertTrue(decision.prompt_voice)

    def test_voice_returning_resets_the_prompt_and_dismisses_it(self):
        self.watch.snooze_voice_prompt(600.0)

        decision = self.watch.evaluate(snapshot(voice_silence=VOICE_PROMPT_IDLE_SECONDS - 1))

        self.assertTrue(decision.dismiss_voice_prompt)
        self.assertFalse(decision.prompt_voice)
        decision = self.watch.evaluate(snapshot(voice_silence=121.0))
        self.assertTrue(decision.prompt_voice)

    def test_prompt_can_be_disabled(self):
        decision = self.watch.evaluate(
            snapshot(voice_silence=600.0), voice_prompt_enabled=False
        )

        self.assertFalse(decision.prompt_voice)

    def test_priority_order_stops_before_warning(self):
        decision = self.watch.evaluate(
            snapshot(silence=3_600.0, stalled=600.0, free_disk_gb=0.1)
        )

        self.assertTrue(decision.stops_recording)
        self.assertIn("espacio", decision.stop_reason or "")

    def test_low_disk_space_warns_without_stopping(self):
        decision = self.watch.evaluate(snapshot(free_disk_gb=1.5))

        self.assertFalse(decision.stops_recording)
        self.assertIn("POCO ESPACIO", decision.popup or "")

    def test_max_duration_warns_then_stops(self):
        watch = CaptureWatch(
            CaptureWatchConfig(max_recording_seconds=7_200, max_recording_warning_seconds=600)
        )

        warning = watch.evaluate(snapshot(elapsed=6_700))
        stop = watch.evaluate(snapshot(elapsed=7_200))

        self.assertIn("LIMITE EN", warning.popup or "")
        self.assertTrue(stop.stops_recording)
        self.assertIn("2 h", stop.stop_reason or "")

    def test_unreadable_disk_skips_the_space_checks(self):
        decision = self.watch.evaluate(snapshot(free_disk_gb=None))

        self.assertIsNone(decision.notice)
        self.assertFalse(decision.stops_recording)


if __name__ == "__main__":
    unittest.main()
