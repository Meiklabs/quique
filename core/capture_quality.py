"""Shared signal-level checks for recorded meeting audio."""

from __future__ import annotations

import numpy as np


SILENCE_PEAK = 0.0005  # -66 dBFS
VERY_LOW_PEAK = 0.01  # -40 dBFS

# RMS above which a block counts as real audio (speech or meeting playback)
# instead of room tone. Digital silence from a loopback stream is exactly 0, and
# a captured room sits around 0.001 or less, so this stays well above that noise
# floor while still catching quiet speech; the 18 h recording that motivated the
# auto-stop measured 0.000-0.001 RMS once the meeting ended.
ACTIVITY_RMS = 0.005  # -46 dBFS

# WASAPI loopback stops delivering packets when the captured endpoint stops
# rendering audio, and the blocking read then parks the capture thread forever.
# Real sessions froze their system track after 24 and 78 minutes, and one never
# received a single packet, so a gap this long is reported as a broken channel.
LOOPBACK_STALL_SECONDS = 15.0

VOICE_BAND_LOW_HZ = 200.0
VOICE_BAND_HIGH_HZ = 3_400.0
# Share of the block energy that has to fall inside the speech band. Speech sits
# near 0.9, broadband room noise and keyboard clicks well below 0.6, and music
# also passes: it is only used to ask the user, never to stop a recording.
VOICE_BAND_RATIO = 0.6


class VoiceBandDetector:
    """Cheap speech-band gate for a single capture source.

    The energy threshold that feeds the silence auto-stop already separates
    speech from room tone, but the "is the meeting still running?" prompt has to
    react to human voice specifically, so it also checks that most of the block
    energy lives in the speech band. The band mask is cached per block size and
    ``check`` analyses at most once per interval, because this runs inside the
    PortAudio callback.
    """

    def __init__(
        self,
        sample_rate: int,
        min_rms: float = ACTIVITY_RMS,
        low_hz: float = VOICE_BAND_LOW_HZ,
        high_hz: float = VOICE_BAND_HIGH_HZ,
        ratio: float = VOICE_BAND_RATIO,
        min_interval_seconds: float = 0.1,
    ) -> None:
        self.sample_rate = sample_rate
        self.min_rms = min_rms
        self.ratio = ratio
        self.low_hz = low_hz
        self.high_hz = min(high_hz, max(low_hz, sample_rate / 2 - 1))
        self.min_interval_seconds = min_interval_seconds
        self._last_check_at: float | None = None
        self._band_masks: dict[int, np.ndarray] = {}

    def check(self, mono: np.ndarray, now: float) -> bool:
        """Return whether the block is voice, analysing at most every interval."""

        if self._last_check_at is not None and (
            now - self._last_check_at < self.min_interval_seconds
        ):
            return False
        self._last_check_at = now
        return self.is_voice(mono)

    def is_voice(self, mono: np.ndarray) -> bool:
        """Return whether a mono block carries speech-band energy."""

        if mono.size < 64:
            return False
        if float(np.sqrt(np.mean(np.square(mono, dtype=np.float64)))) < self.min_rms:
            return False
        spectrum = np.square(np.abs(np.fft.rfft(mono.astype(np.float64, copy=False))))
        total = float(spectrum.sum())
        if total <= 0.0:
            return False
        band = float(spectrum[self._band_mask(mono.size)].sum())
        return band / total >= self.ratio

    def _band_mask(self, size: int) -> np.ndarray:
        mask = self._band_masks.get(size)
        if mask is None:
            frequencies = np.fft.rfftfreq(size, 1.0 / self.sample_rate)
            mask = (frequencies >= self.low_hz) & (frequencies <= self.high_hz)
            if len(self._band_masks) >= 8:  # unexpected block sizes would grow forever
                self._band_masks.clear()
            self._band_masks[size] = mask
        return mask


def loopback_stall_warning(
    stalled_seconds: float, duration_seconds: float, threshold_seconds: float = LOOPBACK_STALL_SECONDS
) -> str | None:
    """Describe a system track that stopped receiving audio mid-recording."""

    if stalled_seconds < threshold_seconds:
        return None
    stalled_minute = max(0.0, duration_seconds - stalled_seconds) / 60.0
    return (
        f"El canal de SISTEMA dejo de recibir audio en el minuto {stalled_minute:.0f} de la "
        f"grabacion y no volvio (hace {stalled_seconds / 60.0:.0f} min). La reunion cambio de "
        "dispositivo de salida o la aplicacion dejo de reproducir audio: la parte posterior "
        "de la reunion no esta en el archivo. Comprueba la salida de audio antes de grabar."
    )


def loopback_reconnect_warning(reconnects: int) -> str | None:
    """Describe a system track that had to be reopened during the recording."""

    if reconnects <= 0:
        return None
    times = "1 vez" if reconnects == 1 else f"{reconnects} veces"
    return (
        f"El audio de SISTEMA se corto y se reanudo {times}: puede faltar audio durante esos "
        "cortes. Comprueba la salida de audio de la reunion."
    )


def audio_drop_warning(dropped_blocks: int, block_seconds: float = 0.0) -> str | None:
    """Describe audio that had to be discarded because the disk fell behind."""

    if dropped_blocks <= 0:
        return None
    detail = f" (~{dropped_blocks * block_seconds:.0f} s)" if block_seconds > 0 else ""
    return (
        f"Se descartaron {dropped_blocks} bloques de audio{detail} porque el disco no seguia "
        "el ritmo de la captura. Revisa el espacio libre y la carga del equipo."
    )


def input_overflow_warning(overflows: int) -> str | None:
    """Describe capture buffers the audio driver reported as overrun."""

    if overflows <= 0:
        return None
    return (
        f"El controlador de audio reporto {overflows} desbordamientos de buffer: puede faltar "
        "audio en la grabacion. Cierra otras aplicaciones que usen el audio o reduce la carga."
    )


def capture_warnings(peaks: dict[str, float], system_only: bool = False) -> list[str]:
    """Describe channels whose recorded signal may be missing or too quiet."""

    warnings: list[str] = []
    system_peak = peaks.get("system", 0.0)
    microphone_peak = peaks.get("microphone", 0.0)

    if system_peak < SILENCE_PEAK:
        warnings.append(
            "El canal de SISTEMA no capturo audio. Causas probables: nadie mas hablo durante "
            "la grabacion, o Teams cambio de dispositivo de salida."
        )
    elif system_peak < VERY_LOW_PEAK:
        warnings.append("El canal de SISTEMA capturo muy bajo. Revisa el volumen de salida.")

    if not system_only:
        if microphone_peak < SILENCE_PEAK:
            warnings.append(
                "El canal de MICROFONO no capturo audio. Revisa el dispositivo de entrada con "
                "`python main.py --check-devices`."
            )
        elif microphone_peak < VERY_LOW_PEAK:
            warnings.append("El canal de MICROFONO capturo muy bajo. Revisa el nivel de entrada.")

    return warnings
