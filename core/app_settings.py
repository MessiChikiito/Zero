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
from core.album_backdrop import PATTERNS as _BACKDROP_PATTERNS

PATH = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero" / "settings-v1.json"
_WINDOW_KEYS = {"settings", "calibration", "hud_editor", "tas_editor", "music_picker", "logs", "chat",
                "history", "mini_player", "mini_pip"}
_UI_SCALE_RANGE = (80, 160)
_FONT_SCALE_RANGE = (70, 200)
_OPACITY = 88
_DEFAULTS = {"log_enabled": True, "voice_style": DEFAULT_STYLE, "voice_hud": asdict(HudSettings()),
             "window_opacity": _OPACITY, "ui_scale": 100, "chat_font_scale": 100,
             "chat_compact": False, "windows": {}, "chat_history": True, "handsfree": False,
             "discord_presence": False, "mini_player": False, "mini_player_opacity": 62,
             "mini_player_pattern": "particulas", "mini_player_fps": 0, "mini_player_speed": 0.5,
             "mini_player_width": 620, "mini_player_reactive": True,
             "mini_player_audio_gain": 1.0, "mini_player_monitors": [0],
             "mini_player_patterns": {}, "mini_player_widths": {},
             "mini_player_icons": "fluent"}
_MINI_OPACITY_RANGE = (40, 100)
_MINI_WIDTH_RANGE = (420, 1100)
_MINI_GAIN_RANGE = (0.2, 3.0)
_MINI_PATTERNS = tuple(_BACKDROP_PATTERNS)
_MINI_ICON_THEMES = ("fluent", "cyber", "clasico")
_MINI_FPS = (0, 60, 30)
_MINI_SPEED_RANGE = (0.2, 3.0)


def _window_rects(value):
    if not isinstance(value, dict):
        return {}
    rects = {}
    for name, rect in value.items():
        if name not in _WINDOW_KEYS or not isinstance(rect, (list, tuple)) or len(rect) != 4:
            continue
        if all(type(number) is int for number in rect):
            rects[name] = list(rect)
    return rects


def _bounded(value, bounds, default):
    return value if type(value) is int and bounds[0] <= value <= bounds[1] else default


def _bounded_float(value, bounds, default):
    """Igual que _bounded pero para valores con decimales: recorta al rango."""
    if type(value) is bool or type(value) not in (int, float):
        return default
    return round(min(bounds[1], max(bounds[0], float(value))), 1)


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
    if "ui_scale" in data:
        settings["ui_scale"] = _bounded(data["ui_scale"], _UI_SCALE_RANGE, 100)
    if "chat_font_scale" in data:
        settings["chat_font_scale"] = _bounded(data["chat_font_scale"], _FONT_SCALE_RANGE, 100)
    if type(data.get("chat_compact")) is bool:
        settings["chat_compact"] = data["chat_compact"]
    if type(data.get("chat_history")) is bool:
        settings["chat_history"] = data["chat_history"]
    if type(data.get("handsfree")) is bool:
        settings["handsfree"] = data["handsfree"]
    if type(data.get("discord_presence")) is bool:
        settings["discord_presence"] = data["discord_presence"]
    if type(data.get("mini_player")) is bool:
        settings["mini_player"] = data["mini_player"]
    if "mini_player_opacity" in data:
        settings["mini_player_opacity"] = _bounded(
            data["mini_player_opacity"], _MINI_OPACITY_RANGE, _DEFAULTS["mini_player_opacity"])
    if data.get("mini_player_pattern") in _MINI_PATTERNS:
        settings["mini_player_pattern"] = data["mini_player_pattern"]
    if data.get("mini_player_fps") in _MINI_FPS:
        settings["mini_player_fps"] = data["mini_player_fps"]
    if "mini_player_speed" in data:
        settings["mini_player_speed"] = _bounded_float(
            data["mini_player_speed"], _MINI_SPEED_RANGE, _DEFAULTS["mini_player_speed"])
    if "mini_player_width" in data:
        settings["mini_player_width"] = _bounded(
            data["mini_player_width"], _MINI_WIDTH_RANGE, _DEFAULTS["mini_player_width"])
    if type(data.get("mini_player_reactive")) is bool:
        settings["mini_player_reactive"] = data["mini_player_reactive"]
    if data.get("mini_player_icons") in _MINI_ICON_THEMES:
        settings["mini_player_icons"] = data["mini_player_icons"]
    if "mini_player_patterns" in data and isinstance(data["mini_player_patterns"], dict):
        settings["mini_player_patterns"] = {
            str(key): value for key, value in data["mini_player_patterns"].items()
            if value in _MINI_PATTERNS and str(key).isdigit()
        }
    if "mini_player_widths" in data and isinstance(data["mini_player_widths"], dict):
        settings["mini_player_widths"] = {
            str(key): _bounded(value, _MINI_WIDTH_RANGE, _DEFAULTS["mini_player_width"])
            for key, value in data["mini_player_widths"].items() if str(key).isdigit()
        }
    if "mini_player_monitors" in data and isinstance(data["mini_player_monitors"], list):
        monitors = []
        for item in data["mini_player_monitors"]:
            if type(item) is int and 0 <= item <= 8 and item not in monitors:
                monitors.append(item)
        settings["mini_player_monitors"] = monitors or [0]
    if "mini_player_audio_gain" in data:
        settings["mini_player_audio_gain"] = _bounded(
            data["mini_player_audio_gain"], _MINI_GAIN_RANGE,
            _DEFAULTS["mini_player_audio_gain"])
    if "windows" in data:
        settings["windows"] = _window_rects(data["windows"])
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
    # Un valor inválido no debe pisar el que ya estaba guardado.
    if "mini_player_icons" in data and data["mini_player_icons"] not in _MINI_ICON_THEMES:
        data = {key: value for key, value in data.items() if key != "mini_player_icons"}
    # Los ajustes por monitor son diccionarios: se funden para no borrar los demás.
    for key in ("mini_player_patterns", "mini_player_widths"):
        if key in data and isinstance(data[key], dict):
            merged = dict(current.get(key) or {})
            merged.update(data[key])
            data = {**data, key: merged}
    current.update({key: value for key, value in data.items() if key in _DEFAULTS})
    if "voice_style" in current and current["voice_style"] not in STYLES:
        raise ValueError("El estilo de voz no existe.")
    if "voice_hud" in current:
        current["voice_hud"] = asdict(HudSettings.from_mapping(current["voice_hud"]))
    if "window_opacity" in current:
        current["window_opacity"] = _window_opacity_percent(current["window_opacity"])
    if "ui_scale" in current:
        current["ui_scale"] = _bounded(current["ui_scale"], _UI_SCALE_RANGE, 100)
    if "chat_font_scale" in current:
        current["chat_font_scale"] = _bounded(current["chat_font_scale"], _FONT_SCALE_RANGE, 100)
    if "windows" in current:
        current["windows"] = _window_rects(current["windows"])
    if "mini_player_opacity" in current:
        current["mini_player_opacity"] = _bounded(
            current["mini_player_opacity"], _MINI_OPACITY_RANGE, _DEFAULTS["mini_player_opacity"])
    if "mini_player_pattern" in current and current["mini_player_pattern"] not in _MINI_PATTERNS:
        current["mini_player_pattern"] = _DEFAULTS["mini_player_pattern"]
    if "mini_player_fps" in current and current["mini_player_fps"] not in _MINI_FPS:
        current["mini_player_fps"] = _DEFAULTS["mini_player_fps"]
    if "mini_player_speed" in current:
        current["mini_player_speed"] = _bounded_float(
            current["mini_player_speed"], _MINI_SPEED_RANGE, _DEFAULTS["mini_player_speed"])
    if "mini_player_icons" in current and current["mini_player_icons"] not in _MINI_ICON_THEMES:
        current["mini_player_icons"] = _DEFAULTS["mini_player_icons"]
    if "mini_player_width" in current:
        current["mini_player_width"] = _bounded(
            current["mini_player_width"], _MINI_WIDTH_RANGE, _DEFAULTS["mini_player_width"])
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


def ui_scale() -> int:
    """Porcentaje de escala de la interfaz elegido por el usuario."""
    return read_settings().get("ui_scale") or 100


def chat_font_scale() -> int:
    return read_settings().get("chat_font_scale") or 100


def chat_compact() -> bool:
    return bool(read_settings().get("chat_compact", False))


def chat_history_enabled() -> bool:
    """Guarda el chat para poder buscarlo después (activado por defecto)."""
    return bool(read_settings().get("chat_history", True))


def handsfree() -> bool:
    """Escucha continua sin decir «Oye Zero» en cada orden (desactivado por defecto)."""
    return bool(read_settings().get("handsfree", False))


def discord_presence() -> bool:
    """Publica en Discord lo que Zero detecta que suena (desactivado por defecto)."""
    return bool(read_settings().get("discord_presence", False))


def mini_player() -> bool:
    """Deja el mini reproductor abierto mientras Zero esté en marcha."""
    return bool(read_settings().get("mini_player", False))


def mini_player_opacity() -> int:
    """Transparencia del mini reproductor, en porcentaje (100 = opaco)."""
    return read_settings().get("mini_player_opacity", _DEFAULTS["mini_player_opacity"])


def mini_player_pattern(monitor=None) -> str:
    """Patrón de movimiento del fondo, con posibilidad de uno por monitor."""
    settings = read_settings()
    if monitor is not None:
        override = (settings.get("mini_player_patterns") or {}).get(str(int(monitor)))
        if override in _MINI_PATTERNS:
            return override
    value = settings.get("mini_player_pattern")
    return value if value in _MINI_PATTERNS else _DEFAULTS["mini_player_pattern"]


def mini_player_patterns() -> dict:
    """Patrones elegidos por monitor (claves en texto)."""
    return dict(read_settings().get("mini_player_patterns") or {})


def mini_player_widths() -> dict:
    """Anchos elegidos por monitor (claves en texto)."""
    return dict(read_settings().get("mini_player_widths") or {})


def mini_player_monitors() -> list:
    """Monitores donde se dibuja la barra (0 = principal)."""
    value = read_settings().get("mini_player_monitors")
    if not isinstance(value, list):
        return list(_DEFAULTS["mini_player_monitors"])
    clean = []
    for item in value:
        if type(item) is int and item >= 0 and item not in clean:
            clean.append(item)
    return clean or list(_DEFAULTS["mini_player_monitors"])


def mini_player_fps() -> int:
    """Fotogramas por segundo del fondo: 0 usa la frecuencia del monitor."""
    value = read_settings().get("mini_player_fps")
    return value if value in _MINI_FPS else _DEFAULTS["mini_player_fps"]


def mini_player_speed() -> float:
    """Velocidad del bucle del fondo (0,2 = muy lenta, 3 = rápida)."""
    return _bounded_float(read_settings().get("mini_player_speed"), _MINI_SPEED_RANGE,
                          _DEFAULTS["mini_player_speed"])


def mini_player_width(monitor=None) -> int:
    """Ancho de la barra en píxeles lógicos, con posibilidad de uno por monitor."""
    settings = read_settings()
    if monitor is not None:
        override = (settings.get("mini_player_widths") or {}).get(str(int(monitor)))
        if type(override) is int and _MINI_WIDTH_RANGE[0] <= override <= _MINI_WIDTH_RANGE[1]:
            return override
    return settings.get("mini_player_width", _DEFAULTS["mini_player_width"])


def mini_player_reactive() -> bool:
    """El fondo responde al volumen de la música."""
    return bool(read_settings().get("mini_player_reactive", True))


def mini_player_icons() -> str:
    """Juego de símbolos del reproductor (fluent, cyber o clasico)."""
    value = read_settings().get("mini_player_icons")
    return value if value in _MINI_ICON_THEMES else _DEFAULTS["mini_player_icons"]


def mini_player_audio_gain() -> float:
    """Sensibilidad del sonido: cuánto aceleran y respiran los patrones."""
    return _bounded(read_settings().get("mini_player_audio_gain"), _MINI_GAIN_RANGE,
                    _DEFAULTS["mini_player_audio_gain"])


def window_geometry(key):
    """Último tamaño y posición guardados de una ventana, si sigue siendo válido."""
    return read_settings().get("windows", {}).get(key)


def save_window_geometry(key, width, height, x, y) -> None:
    if key not in _WINDOW_KEYS or min(width, height) < 80:
        return
    windows = dict(read_settings().get("windows", {}))
    windows[key] = [int(width), int(height), int(x), int(y)]
    save_settings({"windows": windows})


def apply_panel_opacity(window):
    window._zero_panel_opacity = True
    window.attributes("-alpha", window_opacity())
