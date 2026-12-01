"""WASAPI loopback capture for Windows render endpoints.

Unlike a Stereo Mix device, which taps a single physical codec, WASAPI loopback
can capture the audio rendered to *any* output endpoint, including Bluetooth
headsets such as AirPods. This is the backend to use when the meeting audio goes
to a device that Stereo Mix cannot see.

Requires ``pyaudiowpatch`` (a PyAudio fork with WASAPI loopback support).
"""

from __future__ import annotations

import importlib.util
import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from core.audio_recorder import AudioChunkWriter, AudioRecorderError, load_resampled_mono
from core.capture_quality import ACTIVITY_RMS, LOOPBACK_STALL_SECONDS, VoiceBandDetector

LOOPBACK_SUFFIX = "[Loopback]"
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LoopbackDevice:
    """A capturable Windows render endpoint exposed as a loopback input."""

    index: int
    name: str
    channels: int
    sample_rate: int
    is_default: bool = False

    @property
    def clean_name(self) -> str:
        """Return the endpoint name without the synthetic loopback suffix."""

        return self.name.replace(LOOPBACK_SUFFIX, "").strip()


def pyaudiowpatch_available() -> bool:
    """Return whether the WASAPI loopback backend can be used."""

    return importlib.util.find_spec("pyaudiowpatch") is not None


def _import_pyaudio():
    try:
        import pyaudiowpatch as pyaudio
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise AudioRecorderError(
            "WASAPI loopback requires the pyaudiowpatch package. Install it with "
            "`pip install pyaudiowpatch`."
        ) from exc
    return pyaudio


def _pyaudio_errors(pyaudio) -> tuple[type[BaseException], ...]:
    """Return the exception types PyAudio raises for device and stream failures.

    PyAudio builds differ in which error classes they expose (pyaudiowpatch does
    not define ``PyAudioError``), so the standard failures are always included
    and the library-specific ones are added when present.
    """

    errors: list[type[BaseException]] = [OSError, RuntimeError, ValueError, KeyError, AttributeError]
    for name in ("PyAudioError", "PyAudioManagerError"):
        candidate = getattr(pyaudio, name, None)
        if isinstance(candidate, type) and issubclass(candidate, BaseException):
            errors.append(candidate)
    return tuple(errors)


def list_loopback_devices() -> list[LoopbackDevice]:
    """Return every loopback-capable render endpoint, marking the system default."""

    pyaudio = _import_pyaudio()
    engine = pyaudio.PyAudio()
    try:
        return _list_loopback_devices(engine, pyaudio)
    finally:
        engine.terminate()


def _list_loopback_devices(engine, pyaudio) -> list[LoopbackDevice]:
    try:
        wasapi = engine.get_host_api_info_by_type(pyaudio.paWASAPI)
        default_name = str(engine.get_device_info_by_index(wasapi["defaultOutputDevice"])["name"])
    except _pyaudio_errors(pyaudio):  # the host API lookup is best-effort
        default_name = ""

    devices: list[LoopbackDevice] = []
    for info in engine.get_loopback_device_info_generator():
        name = str(info["name"])
        devices.append(
            LoopbackDevice(
                index=int(info["index"]),
                name=name,
                channels=int(info["maxInputChannels"]) or 2,
                sample_rate=int(info["defaultSampleRate"]),
                is_default=bool(default_name) and name.startswith(default_name),
            )
        )
    return devices


def format_loopback_devices(devices: list[LoopbackDevice]) -> str:
    """Return a printable list of loopback devices."""

    if not devices:
        return "No se encontraron dispositivos de loopback WASAPI."
    lines = ["Dispositivos WASAPI loopback:"]
    for device in devices:
        marker = " | POR DEFECTO" if device.is_default else ""
        lines.append(
            f"[{device.index}] {device.clean_name} | "
            f"in={device.channels} | sr={device.sample_rate}{marker}"
        )
    return "\n".join(lines)


class WasapiLoopbackRecorder:
    """Record the audio rendered to any Windows output endpoint, including Bluetooth."""

    def __init__(
        self,
        output_dir: Path,
        target_sample_rate: int = 16_000,
        device_name_hint: str | None = None,
        device_index: int | None = None,
        blocksize: int = 2048,
        stall_seconds: float = LOOPBACK_STALL_SECONDS,
        max_reconnects: int = 10,
    ) -> None:
        self.output_dir = output_dir
        self.target_sample_rate = target_sample_rate
        self.device_name_hint = device_name_hint
        self.device_index = device_index
        self.blocksize = blocksize
        self.stall_seconds = stall_seconds
        self.max_reconnects = max_reconnects
        self.device: LoopbackDevice | None = None
        self._raw_path = output_dir / "system_loopback_raw.wav"
        self._mono_path = output_dir / "system_loopback.wav"
        self._writer: AudioChunkWriter | None = None
        self._stream: Any = None
        self._engine: Any = None
        self._thread: threading.Thread | None = None
        self._watchdog: threading.Thread | None = None
        self._stream_lock = threading.Lock()
        self._pyaudio: Any = None
        self._reopen_requested = False
        self._reconnect_attempts = 0
        self._reconnects = 0
        self._stop_flag = threading.Event()
        self._started_at: float | None = None
        self._level_lock = threading.Lock()
        self._level = 0.0
        self._session_peak = 0.0
        self._last_activity_at: float | None = None
        self._last_voice_at: float | None = None
        # A loopback stream that stops delivering packets blocks in ``read`` and
        # never returns, so the last delivered block is the only evidence that
        # the meeting audio is still arriving.
        self._last_block_at: float | None = None
        self._voice_detector: VoiceBandDetector | None = None
        self._audio_errors: tuple[type[BaseException], ...] = (OSError, RuntimeError, ValueError)
        self._capture_error: str | None = None

    @staticmethod
    def list_devices() -> str:
        """Return a printable list of loopback devices."""

        return format_loopback_devices(list_loopback_devices())

    def resolve_device(self) -> LoopbackDevice:
        """Return the endpoint to capture, honouring the configured hint or index."""

        return self._select_device(list_loopback_devices())

    def _select_device(self, devices: list[LoopbackDevice]) -> LoopbackDevice:
        if not devices:
            raise AudioRecorderError(
                "No hay dispositivos de loopback WASAPI disponibles. "
                "Verifica que pyaudiowpatch este instalado y que exista una salida activa."
            )

        if self.device_index is not None and self.device_name_hint:
            matches = [
                device for device in devices
                if device.clean_name.casefold() == self.device_name_hint.strip().casefold()
            ]
            for device in matches:
                if device.index == self.device_index:
                    return device
            if len(matches) == 1:
                return matches[0]
            raise AudioRecorderError(
                f"La salida seleccionada '{self.device_name_hint}' ya no esta disponible "
                "o no se puede identificar de forma unica. "
                "Pulsa 'Actualizar dispositivos' y selecciona de nuevo la salida de audio."
            )

        if self.device_index is not None:
            for device in devices:
                if device.index == self.device_index:
                    return device
            raise AudioRecorderError(f"El dispositivo loopback {self.device_index} no existe.")

        if self.device_name_hint:
            hint = self.device_name_hint.casefold()
            for device in devices:
                if hint in device.clean_name.casefold():
                    return device
            raise AudioRecorderError(f"Ningun dispositivo loopback coincide con '{self.device_name_hint}'.")

        for device in devices:
            if device.is_default:
                return device
        return devices[0]

    def start(self) -> LoopbackDevice:
        """Open the loopback stream and begin writing chunks to disk."""

        if self._started_at is not None:
            raise AudioRecorderError("La grabacion ya esta en curso.")
        if self._thread is not None and self._thread.is_alive():
            raise AudioRecorderError(
                "El hilo de captura anterior no ha terminado. Reinicia la aplicacion antes de grabar."
            )

        pyaudio = _import_pyaudio()
        self._audio_errors = _pyaudio_errors(pyaudio)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self._engine = pyaudio.PyAudio()
        try:
            # Resolve and open against the same PortAudio device enumeration.
            self.device = self._select_device(_list_loopback_devices(self._engine, pyaudio))
            self._stream = self._engine.open(
                format=pyaudio.paFloat32,
                channels=self.device.channels,
                rate=self.device.sample_rate,
                input=True,
                input_device_index=self.device.index,
                frames_per_buffer=self.blocksize,
            )
        except AudioRecorderError:
            self._terminate_engine()
            raise
        except self._audio_errors as exc:
            self._terminate_engine()
            name = self.device.clean_name if self.device is not None else self.device_name_hint or "WASAPI"
            raise AudioRecorderError(
                f"No se pudo abrir el loopback de '{name}': {exc}"
            ) from exc

        self._writer = AudioChunkWriter(self._raw_path, self.device.sample_rate, self.device.channels)
        self._writer.start()

        self._stop_flag.clear()
        self._capture_error = None
        self._pyaudio = pyaudio
        self._reopen_requested = False
        self._reconnect_attempts = 0
        self._reconnects = 0
        with self._level_lock:
            self._last_activity_at = None
            self._last_voice_at = None
            self._last_block_at = None
        self._voice_detector = VoiceBandDetector(self.device.sample_rate)
        self._thread = threading.Thread(target=self._pump, daemon=True)
        self._thread.start()
        self._watchdog = threading.Thread(target=self._watch_dog, daemon=True)
        self._watchdog.start()
        self._started_at = time.monotonic()
        return self.device

    def _watch_dog(self) -> None:
        """Reopen the stream when the endpoint stops delivering audio.

        WASAPI loopback blocks in ``read`` once its endpoint stops rendering, and
        it never recovers by itself: the system track stayed frozen for hours on
        real meetings. Reopening is the only way to resume without the user
        noticing after the fact.
        """

        while not self._stop_flag.wait(1.0):
            try:
                self._watchdog_tick()
            except Exception:  # pragma: no cover - defensive thread boundary
                logger.exception("Loopback watchdog failed")

    def _watchdog_tick(self) -> None:
        """Try to reopen the stream once if it has been starved too long."""

        if self._reopen_requested or self.stalled_seconds() < self.stall_seconds:
            return
        if self._reconnect_attempts >= self.max_reconnects:
            return
        self._reconnect_attempts += 1
        logger.warning(
            "Loopback delivered no audio for %.0f s; reopening the capture stream (%d/%d)",
            self.stalled_seconds(),
            self._reconnect_attempts,
            self.max_reconnects,
        )
        try:
            self._reopen_stream()
        except Exception as exc:  # device gone, format change, engine error
            logger.warning("Could not reopen the loopback stream: %s", exc)
            if self._reconnect_attempts >= self.max_reconnects:
                self._capture_error = (
                    "Se interrumpio la captura WASAPI y no se pudo reabrir: "
                    f"{exc}"
                )

    def _reopen_stream(self) -> None:
        """Close the starved stream and open a fresh one for the same endpoint."""

        if self._engine is None or self.device is None or self._pyaudio is None:
            raise AudioRecorderError("La captura WASAPI ya se cerro.")
        with self._stream_lock:
            self._reopen_requested = True
            old_stream = self._stream
            self._stream = None
        if old_stream is not None:
            for stop_step in (old_stream.stop_stream, old_stream.close):
                try:
                    stop_step()
                except Exception:  # closing a blocked stream often raises
                    logger.debug("Ignoring an error while closing the starved stream")
        if self._thread is not None:
            self._thread.join(timeout=5)
        stream = self._engine.open(
            format=self._pyaudio.paFloat32,
            channels=self.device.channels,
            rate=self.device.sample_rate,
            input=True,
            input_device_index=self.device.index,
            frames_per_buffer=self.blocksize,
        )
        with self._stream_lock:
            self._stream = stream
            self._reopen_requested = False
            with self._level_lock:
                self._last_block_at = time.monotonic()
        self._thread = threading.Thread(target=self._pump, daemon=True)
        self._thread.start()
        self._reconnects += 1
        logger.info("Loopback capture resumed on %s", self.device.clean_name)

    @property
    def reconnects(self) -> int:
        """Return how many times the stream had to be reopened."""

        return self._reconnects

    def _pump(self) -> None:
        """Read blocks from the loopback stream and forward them to the writer."""

        assert self._stream is not None and self._writer is not None and self.device is not None
        channels = self.device.channels
        while not self._stop_flag.is_set():
            stream = self._stream
            if stream is None:
                break
            try:
                raw = stream.read(self.blocksize, exception_on_overflow=False)
            except self._audio_errors as exc:
                if not self._stop_flag.is_set() and not self._reopen_requested:
                    self._capture_error = f"Se interrumpio la captura WASAPI: {exc}"
                    logger.exception("WASAPI loopback capture interrupted")
                break
            if self._stop_flag.is_set():
                break
            if not raw:
                # PyAudio can hand back an empty buffer while the endpoint is
                # starved; sleeping keeps this from becoming a busy wait.
                time.sleep(0.01)
                continue
            frames = np.frombuffer(raw, dtype=np.float32)
            audio: np.ndarray = frames.reshape(-1, channels) if channels > 1 else frames
            self._writer.write(audio)

            mono = audio.mean(axis=1) if audio.ndim > 1 else audio
            if mono.size:
                peak = float(np.max(np.abs(mono)))
                rms = float(np.sqrt(np.mean(np.square(mono, dtype=np.float64))))
                detector = self._voice_detector
                now = time.monotonic()
                is_voice = detector.check(mono, now) if detector is not None else False
                with self._level_lock:
                    if peak > self._level:
                        self._level = peak
                    if peak > self._session_peak:
                        self._session_peak = peak
                    if rms >= ACTIVITY_RMS:
                        self._last_activity_at = now
                    if is_voice:
                        self._last_voice_at = now
                    self._last_block_at = now

    def levels(self) -> float:
        """Return the peak amplitude since the last call, then reset it."""

        with self._level_lock:
            value = self._level
            self._level = 0.0
        return value

    def last_activity_at(self) -> float | None:
        """Return when the last block carried real audio, as a monotonic time."""

        with self._level_lock:
            return self._last_activity_at

    def last_voice_at(self) -> float | None:
        """Return when the last block carried human voice, as a monotonic time."""

        with self._level_lock:
            return self._last_voice_at

    def stalled_seconds(self) -> float:
        """Return how long the loopback has gone without delivering audio packets."""

        if self._started_at is None:
            return 0.0
        with self._level_lock:
            last_block = self._last_block_at
        reference = last_block if last_block is not None else self._started_at
        return max(0.0, time.monotonic() - reference)

    def session_peak(self) -> float:
        """Return the highest amplitude seen since the recording started."""

        with self._level_lock:
            return self._session_peak

    def elapsed_seconds(self) -> float:
        """Return how long the recording has been running."""

        if self._started_at is None:
            return 0.0
        return time.monotonic() - self._started_at

    @property
    def raw_path(self) -> Path:
        """Path of the raw capture at the device sample rate."""

        return self._raw_path

    @property
    def mono_path(self) -> Path:
        """Path of the resampled mono capture."""

        return self._mono_path

    def stop(self) -> tuple[Path, Path | None]:
        """Stop recording and return ``(raw_wav, mono_16k_wav)``.

        The mono file is ``None`` when the capture produced no samples, so the
        caller can decide whether silence is fatal (a diagnostic) or acceptable
        (mixing with a microphone track).
        """

        if self._started_at is None:
            raise AudioRecorderError("La grabacion no esta en curso.")

        errors: list[str] = []
        self._stop_flag.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        if self._watchdog is not None:
            self._watchdog.join(timeout=5)
            self._watchdog = None

        with self._stream_lock:
            stream = self._stream
            self._stream = None
        if stream is not None:
            try:
                stream.stop_stream()
            except self._audio_errors as exc:
                errors.append(f"Al detener el stream WASAPI: {exc}")
            try:
                stream.close()
            except self._audio_errors as exc:
                errors.append(f"Al cerrar el stream WASAPI: {exc}")

        if self._thread is not None:
            self._thread.join(timeout=5)
            if self._thread.is_alive():
                errors.append("El hilo de captura WASAPI no termino tras cerrar el stream.")
            else:
                self._thread = None

        try:
            self._terminate_engine()
        except self._audio_errors as exc:
            errors.append(f"Al liberar el motor WASAPI: {exc}")
        if self._writer is not None:
            try:
                self._writer.stop()
            except (AudioRecorderError, OSError, RuntimeError, ValueError) as exc:
                errors.append(f"Al finalizar el WAV del sistema: {exc}")
            finally:
                self._writer = None
        self._started_at = None

        if self._capture_error is not None:
            errors.insert(0, self._capture_error)
        if errors:
            raise AudioRecorderError("\n".join(errors))

        mono = load_resampled_mono(self._raw_path, self.target_sample_rate)
        mono_out: Path | None = None
        if mono.size:
            sf.write(self._mono_path, mono, self.target_sample_rate, subtype="PCM_16")
            mono_out = self._mono_path
        return self._raw_path, mono_out

    def _terminate_engine(self) -> None:
        if self._engine is not None:
            try:
                self._engine.terminate()
            finally:
                self._engine = None
