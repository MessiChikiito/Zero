"""Transcripción local y segmentación de audio para Moonshine."""

from __future__ import annotations

import json
import math
import unicodedata
from collections import deque

import numpy as np


MODEL_LABEL = "Moonshine Tiny (es)"
_MODELS = {
    "tiny": ("es", "TINY_STREAMING"),
    "small": ("es", "SMALL_STREAMING"),
    "base": ("es", "BASE"),
    "medium_en": ("en", "MEDIUM_STREAMING"),
}


def load_transcriber(quality: str = "tiny"):
    from moonshine_voice import ModelArch, Transcriber, get_model_for_language

    language, arch = _MODELS[quality]
    directory, architecture = get_model_for_language(language, getattr(ModelArch, arch))
    return Transcriber(directory, architecture)


def transcribe(transcriber, pcm: bytes, rate: int, *, raw=False) -> str:
    signal = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    if rate != 16000:
        spectrum = np.fft.rfft(signal)
        spectrum[np.fft.rfftfreq(len(signal), 1 / rate) >= 7900] = 0
        signal = np.fft.irfft(spectrum, len(signal))
        count = round(len(signal) * 16000 / rate)
        signal = np.interp(np.arange(count) * rate / 16000, np.arange(len(signal)), signal)
    normalized = np.pad(signal / 32768, (800, 3200))
    lines = transcriber.transcribe_without_streaming(normalized.tolist(), 16000).lines
    if raw:
        return "\n".join(line.text for line in lines)
    return " ".join(line.text.strip() for line in lines if line.text.strip())


def wake_transcription_detail(text: str) -> str:
    excerpt = json.dumps(text[:120], ensure_ascii=False)
    escaped = "".join(ascii(char)[1:-1] if unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"} else char
                      for char in excerpt)
    clipped = " [texto recortado]" if len(text) > 120 else ""
    return f"Moonshine={escaped}{clipped}"


def prepare_wake_retry(pcm: bytes, rate: int) -> bytes | None:
    """Recorta el fondo al principio y al final, y realza la frase completa."""
    if len(pcm) < rate // 2 or len(pcm) % 2:
        return None
    signal = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    signal -= signal.mean()
    window = max(1, rate // 50)
    frames = signal[:len(signal) // window * window].reshape(-1, window)
    levels = np.sqrt(np.mean(frames**2, axis=1))
    voiced = np.flatnonzero(levels >= max(30, np.percentile(levels, 20) * 2, levels.max() * 0.08))
    if len(voiced) < 5:
        return None
    start = max(0, int(voiced[0]) * window - round(0.08 * rate))
    end = min(len(signal), (int(voiced[-1]) + 1) * window + round(0.12 * rate))
    phrase = signal[start:end]
    peak = float(np.max(np.abs(phrase)))
    if peak <= 0:
        return None
    gain = min(4.0, 24576.0 / peak)
    return np.rint(phrase * gain).astype("<i2").tobytes()


class SpeechChunks:
    """Cierra una frase tras aproximadamente 350 ms de silencio.

    Un fragmento demasiado corto puede ser la mitad de la frase («audio a» +
    «audífonos»): se espera más silencio antes de darlo por terminado.
    """

    CLOSE_SILENCE = 0.35
    SHORT_VOICED = 0.45
    SHORT_CLOSE_SILENCE = 0.75
    MAX_PHRASE = 5.0

    def __init__(self, rate: int, block: int, *, minimum_onset: float = 75.0):
        self.seconds_per_block = block / rate
        self.minimum_onset = minimum_onset
        self.leading = deque(maxlen=math.ceil(0.18 / self.seconds_per_block))
        self.levels = deque(maxlen=math.ceil(1.5 / self.seconds_per_block))
        self.noise = 20.0
        self.reset()

    def reset(self):
        self.leading.clear()
        self.parts = []
        self.voiced = 0
        self.quiet = 0
        self.onset = 0

    def feed(self, prepared: bytes, rms: float) -> bytes | None:
        self.levels.append(rms)
        # Sigue el nivel de fondo incluso si el ruido sostenido abrió un fragmento.
        if len(self.levels) == self.levels.maxlen:
            ordered = sorted(self.levels)
            self.noise = 0.85 * self.noise + 0.15 * ordered[len(ordered) // 5]
        speaking = rms >= max(48.0, self.noise * 2.2)
        if not self.parts:
            onset_level = max(self.minimum_onset, self.noise * 2.2, self.noise + 0.55 * self.minimum_onset)
            if rms < onset_level:
                self.onset = 0
                self.noise = 0.95 * self.noise + 0.05 * rms
                self.leading.append(prepared)
                return None
            self.onset += 1
            if self.onset * self.seconds_per_block < 0.10:
                self.leading.append(prepared)
                return None
            self.parts.extend(self.leading)
            self.leading.clear()
            self.voiced = self.onset - 1
        self.parts.append(prepared)
        if speaking:
            self.voiced += 1
            self.quiet = 0
        else:
            self.quiet += 1
        duration = len(self.parts) * self.seconds_per_block
        silence = self.quiet * self.seconds_per_block
        if silence < self.CLOSE_SILENCE and duration < self.MAX_PHRASE:
            return None
        if (self.voiced * self.seconds_per_block < self.SHORT_VOICED
                and silence < self.SHORT_CLOSE_SILENCE and duration < self.MAX_PHRASE):
            return None
        clip = b"".join(self.parts) if self.voiced * self.seconds_per_block >= 0.10 else None
        self.reset()
        return clip
