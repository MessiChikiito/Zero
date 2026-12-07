"""Feedback sonoro de ZERO: tonos cortos generados y cacheados en disco.

No usa sintetizador de voz ni dependencias nuevas: escribe pequeños WAV en la
carpeta temporal la primera vez y los reproduce con winsound de forma
asíncrona, así que no bloquea la interfaz ni ocupa memoria perceptible.
"""

from __future__ import annotations

import math
import os
import struct
import tempfile
import wave
from pathlib import Path
from random import random

RATE = 22050
_VERSION = "v1"

# evento -> (notas (Hz, ms), volumen)
EVENTS: dict[str, tuple[tuple[tuple[int, int], ...], float]] = {
    "wake": (((784, 70), (1175, 110)), 0.20),
    "question": (((659, 75), (988, 120)), 0.20),
    "ack": (((988, 55),), 0.15),
    "start": (((523, 55), (784, 70)), 0.15),
    "done": (((784, 70), (1047, 90)), 0.15),
    "success": (((784, 60), (1047, 60), (1568, 130)), 0.16),
    "error": (((440, 80), (330, 120)), 0.17),
    "open": (((660, 40),), 0.11),
    "close": (((520, 40),), 0.11),
}

_CACHE_DIR = Path(tempfile.gettempdir()) / f"zero-sfx-{_VERSION}"
_SUPERNOVA_ALTERNATE = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero" / "sounds" / "supernova-alternate.wav"
_files: dict[str, Path] = {}


def enabled() -> bool:
    return os.name == "nt" and os.getenv("ZERO_SFX", "1").strip() != "0"


def _envelope(index: int, total: int, attack: int) -> float:
    if index < attack:
        return index / attack
    release = max(1, total - index)
    return min(1.0, release / (total * 0.35))


def render(event: str) -> bytes | None:
    """Devuelve el WAV del evento (bytes), o None si el evento no existe."""
    if event not in EVENTS:
        return None
    notes, volume = EVENTS[event]
    frames = bytearray()
    for frequency, milliseconds in notes:
        total = int(RATE * milliseconds / 1000)
        attack = max(1, int(RATE * 0.006))
        for index in range(total):
            phase = 2 * math.pi * frequency * index / RATE
            sample = math.sin(phase) + 0.22 * math.sin(2 * phase)
            value = sample * volume * _envelope(index, total, attack)
            frames += struct.pack("<h", int(max(-1.0, min(1.0, value)) * 32767))
        frames += b"\x00\x00" * int(RATE * 0.012)

    from io import BytesIO

    buffer = BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(bytes(frames))
    return buffer.getvalue()


def file_for(event: str) -> Path | None:
    """Ruta del WAV cacheado (se escribe una sola vez por sesión)."""
    if event == "supernova":
        # Explosion-LS100155, de Fg2 (dominio público), Wikimedia Commons.
        return Path(__file__).with_name("supernova.wav")
    if event == "supernova-charge":
        return Path(__file__).with_name("supernova-charge.wav")
    if event not in EVENTS:
        return None
    cached = _files.get(event)
    if cached and cached.exists():
        return cached
    target = _CACHE_DIR / f"{event}.wav"
    if not target.exists():
        data = render(event)
        if data is None:
            return None
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(".tmp")
        temporary.write_bytes(data)
        temporary.replace(target)
    _files[event] = target
    return target


def play(event: str) -> bool:
    """Reproduce el evento sin bloquear. Devuelve False si no se pudo."""
    if not enabled():
        return False
    path = file_for(event)
    if event == "supernova" and _SUPERNOVA_ALTERNATE.is_file() and random() < 0.5:
        path = _SUPERNOVA_ALTERNATE
    if path is None:
        return False
    try:
        import winsound

        winsound.PlaySound(
            str(path),
            winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
        )
        return True
    except Exception:
        return False
