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
FIGURE = ACCENT
FIGURE_ACCENT = SIGNAL
FIGURE_BACKDROP = PANEL
# Colores propios del indicador de voz: no dependen de los de la interfaz.
HUD_PANEL = PANEL
HUD_BORDER = BORDER
HUD_TEXT = TEXT
HUD_MUTED = MUTED
HUD_ACCENT = ACCENT
HUD_SIGNAL = SIGNAL
HUD_LISTEN = BLUE
HUD_WARN = YELLOW
HUD_ERROR = ERROR_COLOR
DISPLAY_FONT = "Bahnschrift SemiBold"
MONO_FONT = "Cascadia Mono"

COLOR_FIELDS = {
    "HUD_PANEL": "Panel del indicador", "HUD_BORDER": "Bordes del indicador",
    "HUD_TEXT": "Texto del indicador", "HUD_MUTED": "Texto secundario del indicador",
    "HUD_ACCENT": "Acento del indicador", "HUD_SIGNAL": "Éxito del indicador",
    "HUD_LISTEN": "Escucha del indicador", "HUD_WARN": "Aviso del indicador",
    "HUD_ERROR": "Error del indicador",
    "FIGURE": "Figura reactiva", "FIGURE_ACCENT": "Figura (secundario)", "FIGURE_BACKDROP": "Fondo de la figura",
    "BG": "Fondo", "PANEL": "Panel", "SURFACE": "Controles",
    "BORDER": "Bordes", "SELECT": "Selección", "MUTED": "Texto secundario",
    "ACCENT": "Botón principal", "ACCENT_HOVER": "Botón (hover)", "SIGNAL": "Escucha (interfaz)",
    "BLUE": "Azul de acento", "YELLOW": "Avisos", "ERROR_COLOR": "Errores",
    "TEXT": "Texto", "USER_SURFACE": "Burbuja del usuario", "USER_COLOR": "Texto del usuario",
}
_DEFAULT = {key: globals()[key] for key in COLOR_FIELDS}
# Los perfiles guardados con versiones anteriores no traen estos colores y se derivan del resto.
_DERIVED = {
    "BORDER": lambda palette: palette["SURFACE"],
    "SELECT": lambda palette: palette["PANEL"],
    "MUTED": lambda palette: _DEFAULT["MUTED"],
    "ACCENT_HOVER": lambda palette: palette["ACCENT"],
    "USER_SURFACE": lambda palette: palette["SURFACE"],
    "USER_COLOR": lambda palette: palette["TEXT"],
    "FIGURE": lambda palette: palette["ACCENT"],
    "FIGURE_ACCENT": lambda palette: palette["SIGNAL"],
    "FIGURE_BACKDROP": lambda palette: palette["PANEL"],
    "HUD_PANEL": lambda palette: palette["PANEL"],
    "HUD_BORDER": lambda palette: palette["BORDER"],
    "HUD_TEXT": lambda palette: palette["TEXT"],
    "HUD_MUTED": lambda palette: palette["MUTED"],
    "HUD_ACCENT": lambda palette: palette["ACCENT"],
    "HUD_SIGNAL": lambda palette: palette["SIGNAL"],
    "HUD_LISTEN": lambda palette: palette["BLUE"],
    "HUD_WARN": lambda palette: palette["YELLOW"],
    "HUD_ERROR": lambda palette: palette["ERROR_COLOR"],
}
COLOR_PRESETS = {
    "Cian y coral": _DEFAULT,
    "Azul petróleo": {
        "BG": "#081421", "PANEL": "#112438", "SURFACE": "#19354d",
        "BORDER": "#2a5578", "SELECT": "#24496e", "MUTED": "#93aec7",
        "ACCENT": "#ffd65a", "ACCENT_HOVER": "#ffe58f", "SIGNAL": "#63efa9",
        "BLUE": "#5fc9ff", "YELLOW": "#ffd65a", "ERROR_COLOR": "#ff7c6b",
        "TEXT": "#e8f2fb", "USER_SURFACE": "#16304a", "USER_COLOR": "#dff3ff",
    },
    "Verde nocturno": {
        "BG": "#081713", "PANEL": "#10231e", "SURFACE": "#17332b",
        "BORDER": "#2f5c4a", "SELECT": "#24503f", "MUTED": "#97b9a9",
        "ACCENT": "#bbff66", "ACCENT_HOVER": "#d6ffa1", "SIGNAL": "#63efa9",
        "BLUE": "#6fe3d0", "YELLOW": "#ffe27a", "ERROR_COLOR": "#ff8574",
        "TEXT": "#e9f7ef", "USER_SURFACE": "#14302a", "USER_COLOR": "#e3ffd9",
    },
    "Rosa cuarzo": {
        "BG": "#140a10", "PANEL": "#24121d", "SURFACE": "#331a2a",
        "BORDER": "#70345b", "SELECT": "#54304a", "MUTED": "#c49cb0",
        "ACCENT": "#ff7bb0", "ACCENT_HOVER": "#ffb3d1", "SIGNAL": "#ff9cc6",
        "BLUE": "#b79bff", "YELLOW": "#ffd98a", "ERROR_COLOR": "#ff6f61",
        "TEXT": "#fdeaf3", "USER_SURFACE": "#2d1524", "USER_COLOR": "#ffe6f3",
    },
    "Ámbar cálido": {
        "BG": "#140f08", "PANEL": "#241a0f", "SURFACE": "#33261a",
        "BORDER": "#6b4a22", "SELECT": "#55401f", "MUTED": "#c2a383",
        "ACCENT": "#ffb74d", "ACCENT_HOVER": "#ffd08a", "SIGNAL": "#ffc76b",
        "BLUE": "#7cc8ff", "YELLOW": "#ffe27a", "ERROR_COLOR": "#ff6d5a",
        "TEXT": "#fdf1e0", "USER_SURFACE": "#2e2214", "USER_COLOR": "#ffe9cf",
    },
    "Violeta neón": {
        "BG": "#0d0a16", "PANEL": "#161226", "SURFACE": "#211a38",
        "BORDER": "#4c3578", "SELECT": "#3b2d63", "MUTED": "#a99ac9",
        "ACCENT": "#b388ff", "ACCENT_HOVER": "#d0b7ff", "SIGNAL": "#a06bff",
        "BLUE": "#6fd3ff", "YELLOW": "#ffe07a", "ERROR_COLOR": "#ff6f86",
        "TEXT": "#efe9ff", "USER_SURFACE": "#1e1833", "USER_COLOR": "#f0e6ff",
    },
    "Bosque oliva": {
        "BG": "#0d100a", "PANEL": "#171d12", "SURFACE": "#222b19",
        "BORDER": "#4a5c2f", "SELECT": "#3d4f27", "MUTED": "#acba90",
        "ACCENT": "#b9e05a", "ACCENT_HOVER": "#d0f183", "SIGNAL": "#9fe06a",
        "BLUE": "#6bd3c4", "YELLOW": "#ffe27a", "ERROR_COLOR": "#ff7660",
        "TEXT": "#f0f5e4", "USER_SURFACE": "#1f2717", "USER_COLOR": "#edffd9",
    },
    "Alto contraste": {
        "BG": "#000000", "PANEL": "#0a0a0a", "SURFACE": "#161616",
        "BORDER": "#8a8a8a", "SELECT": "#2e2e2e", "MUTED": "#d0d0d0",
        "ACCENT": "#ffe600", "ACCENT_HOVER": "#fff25c", "SIGNAL": "#4dff88",
        "BLUE": "#4dd2ff", "YELLOW": "#ffe600", "ERROR_COLOR": "#ff4d4d",
        "TEXT": "#ffffff", "USER_SURFACE": "#111111", "USER_COLOR": "#ffffff",
    },
    "Rojo rubí": {
        "BG": "#140608", "PANEL": "#230c10", "SURFACE": "#341319",
        "BORDER": "#6e2a33", "SELECT": "#4e1d24", "MUTED": "#c99aa1",
        "ACCENT": "#ff5d73", "ACCENT_HOVER": "#ff8f9f", "SIGNAL": "#ff8a80",
        "BLUE": "#ffb86b", "YELLOW": "#ffd166", "ERROR_COLOR": "#ff6b35",
        "TEXT": "#fde8ea", "USER_SURFACE": "#2e1116", "USER_COLOR": "#ffe3e7",
    },
    "Turquesa abisal": {
        "BG": "#04120f", "PANEL": "#0a1f1c", "SURFACE": "#11302b",
        "BORDER": "#1f5a50", "SELECT": "#17453d", "MUTED": "#8fb8ae",
        "ACCENT": "#2ee6c5", "ACCENT_HOVER": "#6ff2da", "SIGNAL": "#45f0c8",
        "BLUE": "#4cc9f0", "YELLOW": "#ffe07a", "ERROR_COLOR": "#ff7a6b",
        "TEXT": "#e6fff9", "USER_SURFACE": "#0e2a25", "USER_COLOR": "#d5fff4",
    },
    "Lavanda suave": {
        "BG": "#0f0c17", "PANEL": "#1a1426", "SURFACE": "#261d38",
        "BORDER": "#4b3a6b", "SELECT": "#38294f", "MUTED": "#b3a6cd",
        "ACCENT": "#c5a3ff", "ACCENT_HOVER": "#ddc7ff", "SIGNAL": "#b388ff",
        "BLUE": "#8ec5ff", "YELLOW": "#ffe29a", "ERROR_COLOR": "#ff8fa3",
        "TEXT": "#f1eaff", "USER_SURFACE": "#211933", "USER_COLOR": "#f3e8ff",
    },
    "Grafito y lima": {
        "BG": "#0c0d0e", "PANEL": "#16181a", "SURFACE": "#202326",
        "BORDER": "#3c4348", "SELECT": "#2b3034", "MUTED": "#9aa3a8",
        "ACCENT": "#c6f432", "ACCENT_HOVER": "#dcff72", "SIGNAL": "#a8e832",
        "BLUE": "#7dd3fc", "YELLOW": "#fde047", "ERROR_COLOR": "#f87171",
        "TEXT": "#eef2f4", "USER_SURFACE": "#1b1f22", "USER_COLOR": "#f1ffd6",
    },
    "Magenta cyber": {
        "BG": "#0b0716", "PANEL": "#160e28", "SURFACE": "#211539",
        "BORDER": "#4a2b74", "SELECT": "#331e55", "MUTED": "#a99bc9",
        "ACCENT": "#ff3df2", "ACCENT_HOVER": "#ff85f7", "SIGNAL": "#22f5c8",
        "BLUE": "#4dd2ff", "YELLOW": "#ffe600", "ERROR_COLOR": "#ff5c7a",
        "TEXT": "#f7ecff", "USER_SURFACE": "#1d1233", "USER_COLOR": "#ffe6fd",
    },
    "Océano glacial": {
        "BG": "#061019", "PANEL": "#0c1c2a", "SURFACE": "#142b3d",
        "BORDER": "#23526f", "SELECT": "#1a3b52", "MUTED": "#90b0c4",
        "ACCENT": "#7fdcff", "ACCENT_HOVER": "#b3ecff", "SIGNAL": "#5cf2d6",
        "BLUE": "#4aa8ff", "YELLOW": "#ffe28a", "ERROR_COLOR": "#ff7d8a",
        "TEXT": "#eaf7ff", "USER_SURFACE": "#102535", "USER_COLOR": "#dff4ff",
    },
    "Solar naranja": {
        "BG": "#140d04", "PANEL": "#221607", "SURFACE": "#30210d",
        "BORDER": "#6b4616", "SELECT": "#4e3311", "MUTED": "#c4a377",
        "ACCENT": "#ff9f1c", "ACCENT_HOVER": "#ffbe5c", "SIGNAL": "#ffc857",
        "BLUE": "#6fd3ff", "YELLOW": "#ffe27a", "ERROR_COLOR": "#ff6b5a",
        "TEXT": "#fff3e0", "USER_SURFACE": "#2b1d0b", "USER_COLOR": "#ffe9c7",
    },
    "Menta oscura": {
        "BG": "#07120e", "PANEL": "#0d1f18", "SURFACE": "#152e24",
        "BORDER": "#265c46", "SELECT": "#1b4534", "MUTED": "#8fb9a6",
        "ACCENT": "#5cf2a0", "ACCENT_HOVER": "#9cffc4", "SIGNAL": "#3df0b0",
        "BLUE": "#58d6ff", "YELLOW": "#ffe28a", "ERROR_COLOR": "#ff7f7f",
        "TEXT": "#e8fff3", "USER_SURFACE": "#102a20", "USER_COLOR": "#d9ffec",
    },
    "Verde neón": {
        "BG": "#050f05", "PANEL": "#0b1a0b", "SURFACE": "#142914",
        "BORDER": "#2f6b2a", "SELECT": "#1d4a1a", "MUTED": "#8fbf86",
        "ACCENT": "#39ff14", "ACCENT_HOVER": "#7cff5e", "SIGNAL": "#b6ff57",
        "BLUE": "#6fe3c4", "YELLOW": "#ffe27a", "ERROR_COLOR": "#ff7466",
        "TEXT": "#e8ffe2", "USER_SURFACE": "#10240e", "USER_COLOR": "#d6ffc7",
    },
    "Neón intenso": {
        "BG": "#071004", "PANEL": "#0d1d07", "SURFACE": "#172e0c",
        "BORDER": "#3a7018", "SELECT": "#234a0f", "MUTED": "#97c27a",
        "ACCENT": "#4dff00", "ACCENT_HOVER": "#8cff4d", "SIGNAL": "#c2ff4a",
        "BLUE": "#6fe3c4", "YELLOW": "#ffe27a", "ERROR_COLOR": "#ff7660",
        "TEXT": "#eaffdd", "USER_SURFACE": "#122709", "USER_COLOR": "#ddffc4",
    },
    "Lima eléctrica": {
        "BG": "#0a1104", "PANEL": "#131f0a", "SURFACE": "#1f3310",
        "BORDER": "#4c7a1a", "SELECT": "#325213", "MUTED": "#a8c68a",
        "ACCENT": "#7cff00", "ACCENT_HOVER": "#aaff4d", "SIGNAL": "#d4ff3d",
        "BLUE": "#6fe3c4", "YELLOW": "#ffe27a", "ERROR_COLOR": "#ff7a60",
        "TEXT": "#f0ffdc", "USER_SURFACE": "#1a2c0b", "USER_COLOR": "#e6ffc9",
    },
    "Lima neón": {
        "BG": "#0d1206", "PANEL": "#18200b", "SURFACE": "#263412",
        "BORDER": "#5a801f", "SELECT": "#3d5a15", "MUTED": "#b3c994",
        "ACCENT": "#a8ff00", "ACCENT_HOVER": "#c6ff4a", "SIGNAL": "#e8ff3d",
        "BLUE": "#6fe3c4", "YELLOW": "#ffe27a", "ERROR_COLOR": "#ff8060",
        "TEXT": "#f5ffdf", "USER_SURFACE": "#21300d", "USER_COLOR": "#eeffcc",
    },
    "Esmeralda neón": {
        "BG": "#04110c", "PANEL": "#0a2018", "SURFACE": "#113226",
        "BORDER": "#1f6b4a", "SELECT": "#164a34", "MUTED": "#8fc4ac",
        "ACCENT": "#00ff88", "ACCENT_HOVER": "#5cffb2", "SIGNAL": "#3dffc4",
        "BLUE": "#4fe3ff", "YELLOW": "#ffe27a", "ERROR_COLOR": "#ff7a6b",
        "TEXT": "#e4fff5", "USER_SURFACE": "#0d2a20", "USER_COLOR": "#ccffe8",
    },
    "Neón Matrix": {
        "BG": "#030f07", "PANEL": "#081b0e", "SURFACE": "#0f2c17",
        "BORDER": "#1d6132", "SELECT": "#144a24", "MUTED": "#8bc4a0",
        "ACCENT": "#00ff41", "ACCENT_HOVER": "#5cff8a", "SIGNAL": "#22ffb2",
        "BLUE": "#4fe3ff", "YELLOW": "#ffe07a", "ERROR_COLOR": "#ff7566",
        "TEXT": "#e2ffea", "USER_SURFACE": "#0b2413", "USER_COLOR": "#c9ffd9",
    },
}
# Cada perfil hereda el color del indicador reactivo de su acento si no lo define.
for _preset in COLOR_PRESETS.values():
    _preset.setdefault("FIGURE", _preset["ACCENT"])
    _preset.setdefault("FIGURE_ACCENT", _preset["SIGNAL"])
    _preset.setdefault("FIGURE_BACKDROP", _preset["PANEL"])
    _preset.setdefault("HUD_PANEL", _preset["PANEL"])
    _preset.setdefault("HUD_BORDER", _preset["BORDER"])
    _preset.setdefault("HUD_TEXT", _preset["TEXT"])
    _preset.setdefault("HUD_MUTED", _preset["MUTED"])
    _preset.setdefault("HUD_ACCENT", _preset["ACCENT"])
    _preset.setdefault("HUD_SIGNAL", _preset["SIGNAL"])
    _preset.setdefault("HUD_LISTEN", _preset["BLUE"])
    _preset.setdefault("HUD_WARN", _preset["YELLOW"])
    _preset.setdefault("HUD_ERROR", _preset["ERROR_COLOR"])
del _preset
COLOR_PATH = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero" / "colors-v1.json"


_HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def _clean_palette(colors):
    if not isinstance(colors, dict):
        return None
    palette = {}
    for key in COLOR_FIELDS:
        if key in _DERIVED:
            continue
        value = colors.get(key, _DEFAULT[key])
        if not isinstance(value, str) or not _HEX_COLOR.fullmatch(value):
            return None
        palette[key] = value
    for key, derive in _DERIVED.items():
        value = colors.get(key)
        if value is None:
            palette[key] = derive(palette)
        elif isinstance(value, str) and _HEX_COLOR.fullmatch(value):
            palette[key] = value
        else:
            return None
    return {key: palette[key] for key in COLOR_FIELDS}


def valid_palette(colors):
    return _clean_palette(colors) is not None


_HUD_FALLBACKS = {
    "HUD_PANEL": "PANEL", "HUD_BORDER": "BORDER", "HUD_TEXT": "TEXT", "HUD_MUTED": "MUTED",
    "HUD_ACCENT": "ACCENT", "HUD_SIGNAL": "SIGNAL", "HUD_LISTEN": "BLUE",
    "HUD_WARN": "YELLOW", "HUD_ERROR": "ERROR_COLOR",
}


def hud_color(palette, key):
    """Color del indicador; los perfiles antiguos heredan el equivalente de la interfaz."""
    value = palette.get(key)
    if value:
        return value
    interface = _HUD_FALLBACKS[key]
    return palette.get(interface) or globals()[interface]


def hud_state(color):
    """Traduce un color de estado de la interfaz al equivalente del indicador."""
    return {
        ACCENT: HUD_ACCENT, ACCENT_HOVER: HUD_ACCENT, SIGNAL: HUD_SIGNAL,
        BLUE: HUD_LISTEN, YELLOW: HUD_WARN, ERROR_COLOR: HUD_ERROR,
    }.get(color, color)


def color_profiles():
    try:
        data = json.loads(COLOR_PATH.read_text(encoding="utf-8"))
        raw = data.get("custom", {})
        if not isinstance(raw, dict):
            raise TypeError
        custom = {}
        for name, colors in raw.items():
            palette = _clean_palette(colors)
            if name not in COLOR_PRESETS and palette is not None:
                custom[name] = palette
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
        palette = _clean_palette(colors)
        if name in COLOR_PRESETS or palette is None:
            raise ValueError("Usa un nombre propio y colores del tipo #112233.")
        custom[name] = palette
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
