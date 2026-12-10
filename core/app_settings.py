"""Preferencias generales de Zero (registro de actividad de la interfaz)."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

from core.hud_settings import HudSettings
from core.voice_animation import DEFAULT_STYLE, STYLES

PATH = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero" / "settings-v1.json"
_OPACITY = 88
_DEFAULTS = {"log_enabled": True, "voice_style": DEFAULT_STYLE, "voice_hud": asdict(HudSettings()),
             "window_opacity": _OPACITY}


def _window_opacity_percent(value):
    candidates = (value.get("chat"), value.get("panels")) if isinstance(value, dict) else (value,)
    return next((percent for percent in candidates if type(percent) is int and 55 <= percent <= 100), _OPACITY)


@lru_cache(maxsize=4)
def _load(path: Path, mtime: int, size: int):
    try:
        if size > 64_000:
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    value = data.get("log_enabled")
    settings = {"log_enabled": value if type(value) is bool else None}
    visual = data.get("voice_style")
    if isinstance(visual, str) and visual in STYLES:
        settings["voice_style"] = visual
    if isinstance(data.get("voice_hud"), dict):
        settings["voice_hud"] = asdict(HudSettings.from_mapping(data["voice_hud"]))
    if "window_opacity" in data:
        settings["window_opacity"] = _window_opacity_percent(data["window_opacity"])
    return settings


def read_settings() -> dict:
    try:
        info = PATH.stat()
        data = _load(PATH, info.st_mtime_ns, info.st_size)
    except OSError:
        data = {}
    return {"log_enabled": None, **data}


def save_settings(data) -> None:
    current = read_settings()
    current.update({key: value for key, value in data.items() if key in _DEFAULTS})
    if "voice_style" in current and current["voice_style"] not in STYLES:
        raise ValueError("El estilo de voz no existe.")
    if "voice_hud" in current:
        current["voice_hud"] = asdict(HudSettings.from_mapping(current["voice_hud"]))
    if "window_opacity" in current:
        current["window_opacity"] = _window_opacity_percent(current["window_opacity"])
    PATH.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=PATH.parent, mode="w", encoding="utf-8", delete=False,
    ) as file:
        json.dump(current, file, ensure_ascii=False, indent=2)
        temporary = Path(file.name)
    try:
        temporary.replace(PATH)
    finally:
        temporary.unlink(missing_ok=True)
    _load.cache_clear()


def activity_log_enabled() -> bool:
    """True salvo que el usuario haya apagado el registro explícitamente."""
    value = read_settings()["log_enabled"]
    return _DEFAULTS["log_enabled"] if value is None else value


def voice_style() -> str:
    return read_settings().get("voice_style", DEFAULT_STYLE)


def voice_hud_settings() -> HudSettings:
    return HudSettings.from_mapping(read_settings().get("voice_hud"))


def save_voice_hud(settings: HudSettings) -> None:
    save_settings({"voice_hud": asdict(settings)})


def window_opacity():
    return read_settings().get("window_opacity", _OPACITY) / 100


def apply_panel_opacity(window):
    window._zero_panel_opacity = True
    window.attributes("-alpha", window_opacity())
