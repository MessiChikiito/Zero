"""Transcripción local y segmentación de audio para Moonshine."""

from __future__ import annotations

import math
from collections import deque

import numpy as np


MODEL_LABEL = "Moonshine Tiny (es)"


def load_transcriber():
    from moonshine_voice import ModelArch, Transcriber, get_model_for_language

    directory, architecture = get_model_for_language("es", ModelArch.TINY_STREAMING)
    return Transcriber(directory, architecture)


def transcribe(transcriber, pcm: bytes, rate: int) -> str:
    signal = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    if rate != 16000:
        spectrum = np.fft.rfft(signal)
        spectrum[np.fft.rfftfreq(len(signal), 1 / rate) >= 7900] = 0
        signal = np.fft.irfft(spectrum, len(signal))
        count = round(len(signal) * 16000 / rate)
        signal = np.interp(np.arange(count) * rate / 16000, np.arange(len(signal)), signal)
    normalized = np.pad(signal / 32768, (800, 3200))
    return " ".join(
        line.text.strip()
        for line in transcriber.transcribe_without_streaming(normalized.tolist(), 16000).lines
        if line.text.strip()
    )


class SpeechChunks:
    """Cierra una frase tras aproximadamente 350 ms de silencio."""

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
        if self.quiet * self.seconds_per_block < 0.35 and len(self.parts) * self.seconds_per_block < 5:
            return None
        clip = b"".join(self.parts) if self.voiced * self.seconds_per_block >= 0.10 else None
        self.reset()
        return clip
