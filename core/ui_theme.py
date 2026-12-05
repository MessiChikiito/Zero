"""Paleta y tipografía de las ventanas de escritorio de Zero."""

import json
import os
import re
import tempfile
from pathlib import Path

BG = "#0b0d0d"
PANEL = "#111818"
SURFACE = "#152729"
BORDER = "#286167"
TEXT = "#e9f5eb"
MUTED = "#9cb7a5"
ACCENT = "#64d9e6"
ACCENT_HOVER = "#99edf4"
SIGNAL = "#52d2db"
BLUE = "#55ccd9"
YELLOW = "#ffd65a"
ERROR_COLOR = "#f16f60"
USER_SURFACE = "#172c2e"
USER_COLOR = "#dcf5cd"
SELECT = "#264a4e"
DISPLAY_FONT = "Bahnschrift SemiBold"
MONO_FONT = "Cascadia Mono"

COLOR_FIELDS = {
    "BG": "Fondo", "PANEL": "Panel", "SURFACE": "Controles",
    "ACCENT": "Botón principal", "SIGNAL": "Escucha", "BLUE": "Azul de acento",
    "YELLOW": "Avisos", "ERROR_COLOR": "Errores", "TEXT": "Texto",
}
_DEFAULT = {key: globals()[key] for key in COLOR_FIELDS}
COLOR_PRESETS = {
    "Cian y coral": _DEFAULT,
    "Azul petróleo": {**_DEFAULT, "BG": "#081421", "PANEL": "#112438", "SURFACE": "#19354d",
                      "ACCENT": "#ffd65a", "SIGNAL": "#63efa9"},
    "Verde nocturno": {**_DEFAULT, "BG": "#081713", "PANEL": "#10231e", "SURFACE": "#17332b",
                       "ACCENT": "#bbff66", "SIGNAL": "#63efa9"},
}
COLOR_PATH = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero" / "colors-v1.json"


def valid_palette(colors):
    return isinstance(colors, dict) and all(
        isinstance(colors.get(key), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", colors[key])
        for key in COLOR_FIELDS
    )


def color_profiles():
    try:
        data = json.loads(COLOR_PATH.read_text(encoding="utf-8"))
        custom = {name: colors for name, colors in data["custom"].items()
                  if name not in COLOR_PRESETS and valid_palette(colors)}
        active = data.get("active")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        custom, active = {}, None
    profiles = {**COLOR_PRESETS, **custom}
    return profiles, active if isinstance(active, str) and active in profiles else next(iter(COLOR_PRESETS))


def save_color_profile(name, colors=None):
    if not name.strip() or len(name) > 40:
        raise ValueError("Usa un nombre de 1 a 40 caracteres.")
    profiles, _ = color_profiles()
    custom = {key: value for key, value in profiles.items() if key not in COLOR_PRESETS}
    if colors is not None:
        if name in COLOR_PRESETS or not valid_palette(colors):
            raise ValueError("Usa un nombre propio y colores del tipo #112233.")
        custom[name] = {key: colors[key] for key in COLOR_FIELDS}
    elif name not in profiles:
        raise ValueError("Ese perfil ya no existe.")
    COLOR_PATH.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=COLOR_PATH.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        temporary.write_text(json.dumps({"active": name, "custom": custom}, ensure_ascii=False), encoding="utf-8")
        temporary.replace(COLOR_PATH)
    finally:
        temporary.unlink(missing_ok=True)


_profiles, _active = color_profiles()
globals().update(_profiles[_active])
if _active != next(iter(COLOR_PRESETS)):
    BORDER = SURFACE
    USER_SURFACE = SURFACE
    USER_COLOR = TEXT
    SELECT = PANEL
    ACCENT_HOVER = ACCENT
