"""Waypoints recorded by the user for the Discord desktop TAS."""

from __future__ import annotations

import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from core.voice_intent import DISCORD_CHANNELS
from tools import autonomy
from tools.windows_control import foreground_window_state, window_at_point

PATH = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero" / "discord-tas-v1.json"
STEPS = ("servidor", *DISCORD_CHANNELS)
PATCH_SIZE = (20, 10)
PATCH_LENGTH = PATCH_SIZE[0] * PATCH_SIZE[1]


class TASPointChanged(RuntimeError):
    """El punto guardado no coincide con la interfaz visible."""


@contextmanager
def physical_pixels():
    """Unifica la escala de Win32, PIL y el ratón por monitor en este hilo."""
    import ctypes

    set_context = ctypes.windll.user32.SetThreadDpiAwarenessContext
    set_context.argtypes = (ctypes.c_void_p,)
    set_context.restype = ctypes.c_void_p
    previous = set_context(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    if not previous:
        raise RuntimeError("Windows no permitió usar las coordenadas físicas del monitor.")
    try:
        yield
    finally:
        set_context(previous)


def load_points(path: Path = PATH) -> dict:
    try:
        with path.open(encoding="utf-8") as source:
            data = json.load(source)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        key: point for key, point in data.items()
        if key in STEPS and isinstance(point, dict)
        and all(type(point.get(name)) is int for name in ("x", "y", "width", "height"))
        and 24 <= point["x"] < point["width"] - 24
        and 12 <= point["y"] < point["height"] - 12
        and isinstance(point.get("patch"), str) and len(point["patch"]) == PATCH_LENGTH * 2
        and all(char in "0123456789abcdef" for char in point["patch"])
    }


def save_points(points: dict, path: Path = PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as stream:
        json.dump(points, stream, separators=(",", ":"))
        temporary = Path(stream.name)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _patch_at(x: int, y: int) -> bytes:
    from PIL import Image, ImageGrab

    crop = ImageGrab.grab(bbox=(x - 23, y - 11, x + 23, y + 11), all_screens=True)
    return crop.convert("L").resize(PATCH_SIZE, Image.Resampling.BILINEAR).tobytes()


def capture_point(handle: int, bounds: tuple, x: int, y: int, *, application="Discord") -> dict:
    left, top, right, bottom = bounds
    if window_at_point(x, y) != handle or not (left + 24 <= x < right - 24 and top + 12 <= y < bottom - 12):
        raise ValueError(f"Pon el cursor sobre un elemento visible dentro de {application}.")
    patch = _patch_at(x, y)
    if max(patch) - min(patch) < 24:
        raise ValueError("Marca el icono o el texto, no una zona vacía.")
    return {"x": x - left, "y": y - top, "width": right - left, "height": bottom - top,
            "patch": patch.hex()}


def _matches_patch(saved: bytes, current: bytes) -> bool:
    import numpy as np

    a = np.frombuffer(saved, dtype=np.uint8).astype(np.float32)
    b = np.frombuffer(current, dtype=np.uint8).astype(np.float32)
    if np.mean(np.abs(a - b)) <= 10:
        return True
    a -= a.mean()
    b -= b.mean()
    norm = np.linalg.norm(a) * np.linalg.norm(b)
    return bool(norm and np.dot(a, b) / norm >= 0.90)


def replay(points: dict, channel: str, handle: int, bounds: tuple, *, preview=False) -> None:
    import pyautogui
    import win32gui

    def check():
        if autonomy.stopped() or autonomy.budget_exceeded():
            raise RuntimeError("Se detuvo el TAS de Discord.")
        active, _, current = foreground_window_state()
        if active != handle or current != bounds:
            raise RuntimeError("Discord cambió de tamaño o perdió el foco.")

    def locate(label):
        check()
        left, top, right, bottom = bounds
        point = points[label]
        x, y = left + point["x"], top + point["y"]
        saved = bytes.fromhex(point["patch"])
        # El panel izquierdo mantiene sus posiciones al cambiar el ancho.
        # Un borde maximizado/restaurado puede desplazar el origen ocho píxeles.
        offsets = ((0, 0),)
        if (right - left, bottom - top) != (point["width"], point["height"]):
            offsets += ((8, 8), (-8, -8), (8, 0), (-8, 0), (0, 8), (0, -8))
        for dx, dy in offsets:
            px, py = x + dx, y + dy
            if (left + 24 <= px < right - 24 and top + 12 <= py < bottom - 12
                    and window_at_point(px, py) == handle
                    and _matches_patch(saved, _patch_at(px, py))):
                return px, py
        raise TASPointChanged(f"El punto de {label.title()} cambió. Revisa la posición en el editor TAS.")

    # Si Discord ya está en Los Papus, se puede saltar el clic del servidor.
    check()
    if not win32gui.GetWindowText(handle).casefold().endswith("| los papus - discord"):
        x, y = locate("servidor")
        check()
        if preview:
            raise RuntimeError("Abre Los Papus para verificar el punto del canal sin hacer clic.")
        pyautogui.click(x, y)
        until = time.monotonic() + 1.35
        while not win32gui.GetWindowText(handle).casefold().endswith("| los papus - discord"):
            check()
            if time.monotonic() >= until:
                raise RuntimeError("Discord no mostró el servidor Los Papus.")
            time.sleep(0.08)

    x, y = locate(channel)
    check()
    if not preview:
        pyautogui.click(x, y)
