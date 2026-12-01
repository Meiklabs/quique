"""Decisions taken while a capture session is running.

Recording problems are timing decisions (did the meeting end? did the audio
channel die? is the disk filling up?), and keeping them here keeps the desktop
window a renderer. Everything in this module is pure Python: no Tk, no audio
device, so the whole policy is testable without mocks.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.capture_quality import LOOPBACK_STALL_SECONDS

# Voice this close to the last detected voice means the meeting is still going;
# it also resets the continuity prompt so a short pause never asks twice.
VOICE_PROMPT_IDLE_SECONDS = 5.0


def _clock(seconds: float) -> str:
    """Format a duration the same way the meeting timer does."""

    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3_600)
    minutes, seconds_part = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds_part:02d}"


@dataclass(frozen=True)
class CaptureWatchConfig:
    """Thresholds that decide when a running capture asks, warns, or stops."""

    silence_autostop_seconds: float = 600.0
    silence_notice_seconds: float = 60.0
    voice_prompt_seconds: float = 120.0
    stall_seconds: float = LOOPBACK_STALL_SECONDS
    # The endpoint can deliver data that carries no voice at all (beeps, noise):
    # the track looks alive while the participants are missing.
    system_voice_notice_seconds: float = 90.0
    max_recording_seconds: float = 8 * 3_600
    max_recording_warning_seconds: float = 3_600
    min_free_disk_gb: float = 2.0
    critical_free_disk_gb: float = 0.5


@dataclass(frozen=True)
class CaptureSnapshot:
    """What the capture knows about itself at one point in time."""

    elapsed_seconds: float
    silence_seconds: float
    voice_silence_seconds: float
    has_audio_activity: bool
    has_voice_activity: bool
    system_stalled_seconds: float
    system_voice_silence_seconds: float = 0.0
    has_system_voice: bool = True
    free_disk_gb: float | None = None


@dataclass(frozen=True)
class CaptureDecision:
    """What the UI must show, ask, or do next."""

    notice: str | None = None
    popup: str | None = None
    prompt_voice: bool = False
    dismiss_voice_prompt: bool = False
    stop_reason: str | None = None

    @property
    def stops_recording(self) -> bool:
        return self.stop_reason is not None


class CaptureWatch:
    """Turn capture snapshots into the notices and stops a session needs.

    The state kept here is only the continuity prompt schedule: after the user
    answers "the meeting continues", the next prompt waits another full window of
    voice silence instead of asking again on the next tick.
    """

    def __init__(self, config: CaptureWatchConfig) -> None:
        self.config = config
        self._next_voice_prompt_at = config.voice_prompt_seconds

    def snooze_voice_prompt(self, voice_silence_seconds: float) -> None:
        """Ask again only after another full window without voice."""

        self._next_voice_prompt_at = voice_silence_seconds + self.config.voice_prompt_seconds

    def evaluate(
        self,
        snapshot: CaptureSnapshot,
        *,
        silence_autostop_enabled: bool = True,
        voice_prompt_enabled: bool = True,
    ) -> CaptureDecision:
        """Return the notice to show and whether to ask or stop."""

        priority = self._priority_decision(snapshot, silence_autostop_enabled)
        voice_back = bool(snapshot.has_voice_activity) and (
            snapshot.voice_silence_seconds < VOICE_PROMPT_IDLE_SECONDS
        )
        prompt = False
        if not priority.stops_recording:
            prompt = self._voice_prompt_due(snapshot, voice_prompt_enabled)
        return CaptureDecision(
            notice=priority.notice,
            popup=priority.popup,
            prompt_voice=prompt,
            dismiss_voice_prompt=voice_back,
            stop_reason=priority.stop_reason,
        )

    def _priority_decision(
        self, snapshot: CaptureSnapshot, silence_autostop_enabled: bool
    ) -> CaptureDecision:
        """Return the most urgent notice, or a request to stop the recording."""

        config = self.config

        def decide(
            notice: str | None = None,
            popup: str | None = None,
            stop_reason: str | None = None,
        ) -> CaptureDecision:
            return CaptureDecision(notice=notice, popup=popup, stop_reason=stop_reason)

        if snapshot.free_disk_gb is not None and config.critical_free_disk_gb > 0:
            if snapshot.free_disk_gb <= config.critical_free_disk_gb:
                return decide(
                    notice=(
                        f"Quedan {snapshot.free_disk_gb:.1f} GB libres en disco: la grabacion se "
                        "detiene para no dejar el audio incompleto."
                    ),
                    popup=f"●  SIN ESPACIO · {snapshot.free_disk_gb:.1f} GB",
                    stop_reason=(
                        "Grabacion detenida automaticamente: se quedo sin espacio en disco."
                    ),
                )

        if config.max_recording_seconds > 0:
            if snapshot.elapsed_seconds >= config.max_recording_seconds:
                limit_hours = config.max_recording_seconds / 3_600.0
                return decide(
                    notice=f"Se alcanzo el limite de {limit_hours:g} h de grabacion.",
                    popup="●  LIMITE DE DURACION",
                    stop_reason=(
                        f"Grabacion detenida automaticamente al alcanzar {limit_hours:g} h."
                    ),
                )

        if snapshot.system_stalled_seconds >= config.stall_seconds:
            stalled = snapshot.system_stalled_seconds
            minute = max(0.0, snapshot.elapsed_seconds - stalled) / 60.0
            return decide(
                notice=(
                    f"El audio de la reunion dejo de llegar en el minuto {minute:.0f} de la "
                    f"grabacion (hace {_clock(stalled)}). Revisa que Teams siga sonando en la "
                    "salida seleccionada o pulsa Actualizar dispositivos."
                ),
                popup=f"●  SIN AUDIO DE REUNION · {_clock(stalled)}",
            )

        if snapshot.free_disk_gb is not None and config.min_free_disk_gb > 0:
            if snapshot.free_disk_gb <= config.min_free_disk_gb:
                return decide(
                    notice=(
                        f"Quedan {snapshot.free_disk_gb:.1f} GB libres en disco. Libera espacio "
                        "antes de que se interrumpa la grabacion."
                    ),
                    popup=f"●  POCO ESPACIO · {snapshot.free_disk_gb:.1f} GB",
                )

        if (
            config.system_voice_notice_seconds > 0
            and snapshot.has_voice_activity  # someone is talking, and it is not the meeting channel
            and snapshot.system_voice_silence_seconds >= config.system_voice_notice_seconds
        ):
            return decide(
                notice=(
                    "No se detecta voz de la reunion por la salida seleccionada desde hace "
                    f"{_clock(snapshot.system_voice_silence_seconds)}: solo se esta grabando tu "
                    "microfono. Revisa la salida de audio de Teams."
                ),
                popup=f"●  SIN VOZ DE REUNION · {_clock(snapshot.system_voice_silence_seconds)}",
            )

        if config.max_recording_seconds > 0 and config.max_recording_warning_seconds > 0:
            remaining = config.max_recording_seconds - snapshot.elapsed_seconds
            if 0 < remaining <= config.max_recording_warning_seconds:
                return decide(
                    notice=(
                        f"La grabacion se detendra automaticamente en {_clock(remaining)} "
                        "por alcanzar el limite de duracion."
                    ),
                    popup=f"●  LIMITE EN {_clock(remaining)}",
                )

        silence = self._silence_decision(snapshot, silence_autostop_enabled)
        if silence is not None:
            return silence
        return decide()

    def _voice_prompt_due(self, snapshot: CaptureSnapshot, enabled: bool) -> bool:
        if not enabled or self.config.voice_prompt_seconds <= 0:
            return False
        if not snapshot.has_voice_activity:
            return False
        silence = snapshot.voice_silence_seconds
        if silence < VOICE_PROMPT_IDLE_SECONDS:
            self._next_voice_prompt_at = self.config.voice_prompt_seconds
            return False
        return silence >= self._next_voice_prompt_at

    def _silence_decision(
        self, snapshot: CaptureSnapshot, enabled: bool
    ) -> CaptureDecision | None:
        config = self.config
        if not snapshot.has_audio_activity:
            return None
        notice_after = config.silence_notice_seconds
        if config.silence_autostop_seconds > 0:
            notice_after = min(notice_after, config.silence_autostop_seconds / 2)
        silence = snapshot.silence_seconds
        if silence < notice_after:
            return None
        popup = f"●  SIN AUDIO · {_clock(silence)}"
        if not enabled or config.silence_autostop_seconds <= 0:
            return CaptureDecision(
                notice=(
                    f"Sin audio detectado desde hace {_clock(silence)}. "
                    "La detencion automatica por silencio esta desactivada."
                ),
                popup=popup,
            )
        if silence >= config.silence_autostop_seconds:
            reason = f"Grabacion detenida automaticamente: {_clock(silence)} sin audio."
            return CaptureDecision(notice=reason, popup=popup, stop_reason=reason)
        remaining = max(0.0, config.silence_autostop_seconds - silence)
        return CaptureDecision(
            notice=(
                f"Sin audio detectado desde hace {_clock(silence)}. "
                f"La grabacion se detendra automaticamente en {_clock(remaining)}."
            ),
            popup=popup,
        )
