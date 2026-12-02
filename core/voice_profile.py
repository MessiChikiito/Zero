"""Compact local templates for the user's wake phrase."""

from __future__ import annotations

import os
import tempfile
import threading
import time
from pathlib import Path

import numpy as np


CALIBRATING = threading.Event()
PROFILE_PATH = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero" / "wake-profile-v1.npy"
MAX_SAMPLES = 8
SHAPE = (32, 20)


class WakeDiagnostic:
    """Una prueba temporal del detector en vivo que conserva solo métricas."""

    def __init__(self):
        self.lock = threading.Lock()
        self.deadline = 0.0
        self.result = None
        self.peak = 0
        self.candidate = False
        self.blocks = 0
        self.overflow = False
        self.last_transcript = ""
        self.mode = "wake"
        self.started = 0.0

    def start(self, mode="wake"):
        with self.lock:
            self.started = time.monotonic()
            self.deadline = self.started + 6.0
            self.mode = mode
            self.result = None
            self.peak = 0
            self.candidate = False
            self.blocks = 0
            self.overflow = False
            self.last_transcript = ""

    def active(self) -> bool:
        with self.lock:
            return self.deadline > time.monotonic()

    def observe(self, audio: bytes, overflow: bool):
        with self.lock:
            if self.deadline <= time.monotonic():
                return
            signal = np.frombuffer(audio, dtype="<i2").astype(np.float32)
            if signal.size:
                signal -= signal.mean()
                self.peak = max(self.peak, round(float(np.sqrt(np.mean(signal ** 2)))))
                self.blocks += 1
            self.overflow |= overflow

    def heard(self, text: str):
        with self.lock:
            if self.deadline > time.monotonic() and text.strip():
                self.last_transcript = " ".join(text.split())[:80]

    def decision(self, confirmed: bool) -> bool:
        with self.lock:
            if self.deadline <= time.monotonic():
                return False
            self.candidate = True
            if confirmed:
                self.result = ("detectada", f"Frase de activación detectada. Nivel máximo: {self.peak}.")
                self.deadline = 0.0
            return True

    def command(self, text, command):
        with self.lock:
            if self.deadline <= time.monotonic() or self.mode != "command":
                return False
            elapsed = time.monotonic() - self.started
            if command:
                self.result = ("detectada", f"Reconocí «{text}» como «{command}» en {elapsed:.1f} s.")
            else:
                self.result = ("no reconocida", f"Escuché «{text}», pero no reconocí la orden.")
            self.deadline = 0.0
            return True

    def poll(self):
        with self.lock:
            if self.deadline > time.monotonic():
                return None
            if self.result is not None:
                return self.result
            if self.blocks == 0:
                code, message = "sin captura", "El detector no recibió bloques del micrófono."
            elif self.overflow:
                code, message = "audio perdido", "El micrófono perdió parte del audio durante la prueba."
            elif self.peak < 35:
                code, message = "señal débil", "La señal llegó muy baja. Prueba más cerca del micrófono."
            elif self.candidate:
                code, message = "segundo filtro", "Llegó una frase parecida, pero el perfil de voz no la confirmó."
            else:
                code, message = "frase no detectada", "Llegó señal, pero Zero no reconoció la frase de activación."
            detail = f" Moonshine oyó «{self.last_transcript}»." if self.last_transcript else ""
            self.result = (code, f"{message}{detail} Nivel máximo: {self.peak}.")
            return self.result


WAKE_DIAGNOSTIC = WakeDiagnostic()


def input_device(audio):
    wanted = os.getenv("ZERO_MIC", "").strip().casefold()
    if wanted:
        for index, info in enumerate(audio.query_devices()):
            if info.get("max_input_channels", 0) and wanted in info["name"].casefold():
                return index, info
    return None, audio.query_devices(kind="input")


class WakeAudioGain:
    """Levanta bloques suaves sin subir el silencio ni comprimir los fuertes."""

    def __init__(self):
        self.gain = 1.0

    def apply(self, audio: bytes) -> bytes:
        signal = np.frombuffer(audio, dtype="<i2").astype(np.float32)
        if not len(signal):
            return audio
        centered = signal - signal.mean()
        rms = float(np.sqrt(np.mean(centered ** 2)))
        if rms < 18:
            self.gain = 1.0
            return audio
        peak = float(np.max(np.abs(signal)))
        target = float(np.clip(420 / rms, 1.0, 4.0))
        target = min(target, max(1.0, 32767 / max(1.0, peak)))
        initial = min(self.gain, target)
        self.gain = target
        if initial == target == 1.0:
            return audio
        ramp_samples = max(1, len(signal) // 5)
        signal[:ramp_samples] *= np.linspace(initial, target, ramp_samples, dtype=np.float32)
        signal[ramp_samples:] *= target
        return np.rint(signal).clip(-32768, 32767).astype("<i2").tobytes()


def voice_signature(audio: bytes, rate: int) -> np.ndarray | None:
    signal = np.frombuffer(audio, dtype="<i2").astype(np.float32)
    hop = rate // 100
    size = (rate * 25) // 1000
    if len(signal) < size:
        return None
    frames = np.lib.stride_tricks.sliding_window_view(signal, size)[::hop]
    energy = np.sqrt(np.mean(frames ** 2, axis=1))
    peak = float(np.max(energy))
    background = float(np.percentile(energy, 20))
    if peak < max(35, background * 2.5):
        return None
    voiced = np.flatnonzero(energy >= max(24, peak * 0.10, background * 1.6))
    if voiced.size < 12 or not 22 <= voiced[-1] - voiced[0] <= 260:
        return None

    start, end = voiced[0], voiced[-1]
    indexes = np.rint(np.linspace(start, end, SHAPE[0])).astype(int)
    windowed = frames[indexes] * np.hanning(size)
    fft_size = 1 << (rate // 12).bit_length()
    spectra = np.abs(np.fft.rfft(windowed, n=fft_size)) ** 2
    frequencies = np.fft.rfftfreq(fft_size, 1 / rate)
    edges = np.geomspace(100, 4200, SHAPE[1] + 1)
    bands = np.stack([
        np.mean(spectra[:, (frequencies >= low) & (frequencies < high)], axis=1)
        for low, high in zip(edges, edges[1:])
    ], axis=1)
    bands = np.log1p(bands)
    bands -= bands.mean(axis=1, keepdims=True)
    bands /= np.maximum(np.linalg.norm(bands, axis=1, keepdims=True), 1e-6)
    return np.rint(bands * 127).astype(np.int8)


def load_profile(path: Path = PROFILE_PATH) -> np.ndarray:
    try:
        if path.stat().st_size > 8192:
            raise ValueError("Perfil demasiado grande.")
        data = np.load(path, allow_pickle=False)
        if data.dtype == np.int8 and data.ndim == 3 and data.shape[1:] == SHAPE and len(data) <= MAX_SAMPLES:
            return data
    except (OSError, ValueError, EOFError):
        pass
    return np.empty((0, *SHAPE), dtype=np.int8)


def save_sample(signature: np.ndarray, path: Path = PROFILE_PATH) -> int:
    samples = np.concatenate((load_profile(path)[-(MAX_SAMPLES - 1):], signature[None]))
    path.parent.mkdir(parents=True, exist_ok=True)
    # La lectura desde el detector debe ver el perfil anterior o el nuevo completo.
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".npy", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        np.save(temporary, samples, allow_pickle=False)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return len(samples)


def matches_profile(audio: bytes, rate: int) -> bool:
    samples = load_profile()
    if len(samples) < 2:
        return False
    candidate = voice_signature(audio, rate)
    if candidate is None:
        return False
    # Compara la evolución espectral de la frase, incluyendo el timbre.
    similarity = np.mean(np.sum(samples.astype(np.float32) * candidate, axis=2), axis=1) / 127 ** 2
    return bool(np.count_nonzero(similarity >= 0.88) >= 2)


def capture_sample(on_recording) -> tuple[bool, str]:
    import sounddevice as sd
    from core.moonshine_asr import load_transcriber, transcribe
    from core.wake_word import wake_candidate

    model = load_transcriber()
    device, info = input_device(sd)
    rate = int(info["default_samplerate"])
    with sd.RawInputStream(samplerate=rate, channels=1, dtype="int16", device=device) as stream:
        on_recording()
        raw, overflow = stream.read(rate * 3)
    if overflow:
        return False, "Se perdió parte del audio. Inténtalo otra vez."
    gain = WakeAudioGain()
    chunk_size = (rate // 10) * 2
    audio = b"".join(gain.apply(raw[i:i + chunk_size]) for i in range(0, len(raw), chunk_size))
    signature = voice_signature(audio, rate)
    if signature is None:
        return False, "No capté una frase clara. Acércate al micrófono e inténtalo otra vez."

    if wake_candidate(transcribe(model, audio, rate)) != "literal":
        return False, "No pude confirmar «Oye Zero». Presiona e inténtalo otra vez."
    count = save_sample(signature)
    detail = "El perfil ya está activo." if count >= 2 else "Guarda otra muestra para activar el perfil."
    return True, f"Muestra guardada ({count}/{MAX_SAMPLES}). {detail}"
