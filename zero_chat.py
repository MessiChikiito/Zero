"""Overlay flotante de chat para ZERO.

Se lanza con `zero.bat`. Habla con la API local (http://127.0.0.1:8000) y, si el
servidor no está arriba, lo arranca él mismo.
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import json
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import uuid
import urllib.error
import urllib.request
from collections import deque
from urllib.parse import quote, urlsplit
from pathlib import Path
from tkinter import font as tkfont, ttk

from core.settings_migration import migrate_store_settings

# Antes de importar cualquier módulo que lea ajustes del disco.
migrate_store_settings()

from core.app_settings import (
    apply_panel_opacity, chat_compact, chat_font_scale, save_settings, window_opacity,
)
from core.editor_style import apply_dropdown_opacity, editor_theme, style_caption
from core import crash_log
from core.hud_settings import PANEL_HEIGHT, PANEL_WIDTH, panel_position
from core.scroll_frame import ScrollablePage
from core.ui_layout import (
    Debouncer, apply_tk_scaling, enable_dpi_awareness, fit, mark_tool_window, place, scale,
    ui_factor, work_area,
)
from core.window_state import follow_dpi, remember, restore
from core.ui_theme import (
    ACCENT, ACCENT_HOVER, BG, BLUE, BORDER, DISPLAY_FONT, ERROR_COLOR, HUD_BORDER, HUD_MUTED,
    HUD_PANEL, HUD_SIGNAL, HUD_TEXT, MONO_FONT, MUTED, PANEL, SELECT, SIGNAL, SURFACE, TEXT,
    USER_COLOR, USER_SURFACE, YELLOW, hud_color, hud_state,
)
from core.voice_hud import (
    PLAYBACK_BAR_COUNT, TRANSPARENT, VoiceEdges, VoicePanelView, monitor_bounds, passive_window, place_window,
)
from core.voice_profile import WAKE_PROFILE_LABELS, WAKE_RECOMMENDED_SAMPLES, minimum_wake_samples, wake_profile_path
from core.window_icon import APP_ID, apply_tk_icon, set_app_user_model_id
from core.window_motion import animate_frames, chat_window_painter, display_refresh_rate

BASE_DIR = Path(__file__).resolve().parent
BASE_URL = os.getenv("ZERO_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
SESSION_ID = os.getenv("ZERO_SESSION_ID", "overlay")
# Ancho con el que se diseñó el chat: por debajo, la letra se reduce en proporción.
CHAT_BASE_WIDTH = 492
LOGS_DIR = BASE_DIR / "logs"

PLACEHOLDER = "Pregúntame o pídeme una acción…"

# La lista muestra tantas canciones como opciones de voz («opción uno»…).
MUSIC_PAGE_SIZE = 6
MUSIC_SEARCH_LIMIT = MUSIC_PAGE_SIZE * 5

PHASE_LABELS = {
    "planning": "Interpretando la orden",
    "navigating": "Abriendo el navegador",
    "observing": "Consultando lo que hay en pantalla",
    "acting": "Ejecutando la acción",
    "discord_focus": "Cambia a Discord con Alt+Tab para continuar",
    "tas_focus": "Activa la ventana guardada con Alt+Tab",
    "verifying": "Comprobando el resultado",
    "stopping": "Deteniendo la tarea",
}
TASK_COLORS = {
    "verified": SIGNAL, "unverified": ACCENT, "blocked": ERROR_COLOR, "stopped": MUTED,
}

TASK_LABELS = {
    "verified": "Verificado", "unverified": "Sin verificar",
    "blocked": "Bloqueado", "stopped": "Detenido",
}
FEEDBACK_LABELS = {
    "fulfilled": "Cumplió", "partial": "Parcial", "failed": "Falló",
}


def cut_panel(canvas, x1, y1, x2, y2, cut=7, **kwargs):
    return canvas.create_polygon(
        x1, y1, x2 - cut, y1, x2, y1 + cut, x2, y2, x1 + cut, y2, x1, y2 - cut,
        **kwargs,
    )


def _canvas_size(canvas):
    try:
        return float(canvas["width"]), float(canvas["height"])
    except (tk.TclError, ValueError):
        return 28.0, 28.0


def paint_mark(canvas):
    width, height = _canvas_size(canvas)
    cut_panel(canvas, 0, 1, width, height - 1, round(min(width, height) * 0.18),
              fill=SURFACE, outline=BORDER)
    canvas.create_polygon(width * 0.23, height * 0.25, width * 0.75, height * 0.25,
                          width * 0.75, height * 0.34, width * 0.39, height * 0.68,
                          width * 0.77, height * 0.68, width * 0.77, height * 0.77,
                          width * 0.23, height * 0.77, width * 0.23, height * 0.68,
                          width * 0.59, height * 0.34, width * 0.23, height * 0.34,
                          fill=ACCENT)
    canvas.create_line(width * 0.11, height * 0.07, width * 0.39, height * 0.07, fill=SIGNAL)
    canvas.create_line(width * 0.68, height * 0.91, width * 0.89, height * 0.91, fill=SIGNAL)


def paint_chat_banner(event):
    canvas = event.widget
    width, height = event.width, event.height
    ui = ui_factor(canvas)
    canvas.delete("all")
    cut_panel(canvas, 1, 1, width - 1, height - 1, round(18 * ui), fill=PANEL, outline=BORDER)
    center_x, center_y = width * 0.77, height * 0.54
    unit = min(width * 0.164, height * 0.37, 79 * ui)
    for factor, color in ((1.16, "#122124"), (0.98, "#15292d"), (0.76, "#193337"), (0.53, "#204144")):
        radius = unit * factor
        canvas.create_oval(center_x - radius, center_y - radius, center_x + radius, center_y + radius,
                           fill=color, outline="")
    for index in range(-3, 4):
        offset = index * unit / 4
        canvas.create_line(center_x - unit, center_y + offset, center_x + unit, center_y + offset, fill="#2b5357")
        canvas.create_line(center_x + offset, center_y - unit, center_x + offset, center_y + unit, fill="#2b5357")
    for factor in (1.0, 0.83, 0.62):
        radius = unit * factor
        canvas.create_oval(center_x - radius, center_y - radius, center_x + radius, center_y + radius,
                           outline=BORDER, dash=(3, 4) if factor == 0.83 else ())
    for angle, color in ((-0.58, BLUE), (2.38, YELLOW)):
        x = center_x + math.cos(angle) * unit
        y = center_y + math.sin(angle) * unit
        dot = 2 * ui
        canvas.create_oval(x - dot, y - dot, x + dot, y + dot, fill=color, outline="")
        dx = 18 * ui if x > center_x else -18 * ui
        canvas.create_line(x, y, x + dx, y - 9 * ui, x + dx * 1.5, y - 9 * ui, fill=BORDER)
    peak, bottom = center_y - unit * 0.69, center_y + unit * 0.65
    left, right = center_x - unit * 0.46, center_x + unit * 0.46
    canvas.create_polygon(center_x, peak, left, center_y, center_x, bottom,
                          fill="#17454b", outline=BLUE, width=1)
    canvas.create_polygon(center_x, peak, right, center_y, center_x, bottom,
                          fill="#482422", outline=ERROR_COLOR, width=1)
    canvas.create_line(left, center_y, center_x, center_y + unit * 0.15, right, center_y, fill=ERROR_COLOR, width=1)
    canvas.create_line(width * 0.043, height * 0.24, width * 0.124, height * 0.24, fill=ACCENT, width=2)
    canvas.create_text(width * 0.043, height * 0.53, text="¿Qué quieres\nhacer?", anchor="w", fill=TEXT,
                       justify="left",
                       font=(DISPLAY_FONT, -max(16, round((33 if width >= 390 else 26) * 4 / 3 * ui))))
    canvas.create_line(width * 0.047, height * 0.81, width * 0.069, height * 0.81,
                       width * 0.079, height * 0.78, width * 0.207, height * 0.78, fill=BORDER)


def paint_close(canvas, color):
    width, _ = _canvas_size(canvas)
    start, end = width * 0.36, width * 0.64
    canvas.create_line(start, start, end, end, fill=color, width=2, capstyle="round")
    canvas.create_line(end, start, start, end, fill=color, width=2, capstyle="round")


def paint_options(canvas, color):
    width, height = _canvas_size(canvas)
    size = min(width, height)
    for x in (size * 0.29, size * 0.5, size * 0.71):
        y = height * 0.46
        canvas.create_oval(x - size * 0.04, y - size * 0.04, x + size * 0.04, y + size * 0.04,
                           fill=color, outline=color)


def paint_settings(canvas, color):
    width, height = _canvas_size(canvas)
    size = min(width, height)
    center = width * 0.5
    middle = height * 0.5
    canvas.create_oval(center - size * 0.21, middle - size * 0.21,
                       center + size * 0.21, middle + size * 0.21, outline=color, width=2)
    canvas.create_oval(center - size * 0.07, middle - size * 0.07,
                       center + size * 0.07, middle + size * 0.07, outline=color, width=1)
    for index in range(8):
        angle = index * math.tau / 8
        dx, dy = math.cos(angle), math.sin(angle)
        canvas.create_line(center + size * 0.21 * dx, middle + size * 0.21 * dy,
                           center + size * 0.32 * dx, middle + size * 0.32 * dy, fill=color, width=2)


def paint_chevron(canvas, color, up=False):
    """Flecha para plegar o desplegar la cabecera del chat."""
    width, height = _canvas_size(canvas)
    middle = height * 0.5
    spread = width * 0.2
    if up:
        points = (width * 0.5 - spread, middle + spread * 0.35,
                  width * 0.5, middle - spread * 0.35,
                  width * 0.5 + spread, middle + spread * 0.35)
    else:
        points = (width * 0.5 - spread, middle - spread * 0.35,
                  width * 0.5, middle + spread * 0.35,
                  width * 0.5 + spread, middle - spread * 0.35)
    canvas.create_line(*points, fill=color, width=2, capstyle="round", joinstyle="round")


def paint_grip(canvas, color):
    width, height = _canvas_size(canvas)
    for offset in (0, width * 0.25, width * 0.5):
        canvas.create_line(width - offset, height, width, height - offset, fill=color, width=1)


FRAME_MS = 16
CHAT_ENTER_MS = 340
CHAT_ENTER_OFFSET = 60


def show_menu_dropdown(anchor, menu, *, selected=None):
    previous = getattr(anchor, "_zero_menu_popup", None)
    if previous is not None and previous.winfo_exists():
        previous.destroy()
        return
    last = menu.index("end")
    if last is None:
        return
    parent = anchor.winfo_toplevel()
    popup = anchor._zero_menu_popup = tk.Toplevel(parent, bg=BORDER, padx=1, pady=1)
    popup.withdraw()
    popup.title("Zero · Opciones")
    popup.overrideredirect(True)
    popup.attributes("-topmost", True)
    mark_tool_window(popup)
    apply_panel_opacity(popup)
    body = tk.Frame(popup, bg=PANEL, padx=4, pady=4)
    body.pack(fill="both", expand=True)
    enabled = []

    def invoke(index):
        popup.destroy()
        menu.invoke(index)

    for index in range(last + 1):
        kind = menu.type(index)
        if kind == "separator":
            tk.Frame(body, bg=BORDER, height=1).pack(fill="x", pady=3)
            continue
        state = menu.entrycget(index, "state")
        label = menu.entrycget(index, "label")
        if kind == "radiobutton":
            mark = "●" if menu.entrycget(index, "value") == selected else "○"
            label = f"{mark}  {label}"
        button = tk.Button(
            body, text=label, state=state,
            command=lambda i=index: invoke(i), relief="flat", anchor="w", padx=11, pady=4,
            bg=PANEL, fg=TEXT, activebackground=SURFACE, activeforeground=TEXT,
            disabledforeground=MUTED, font=("Segoe UI", 10),
        )
        button.pack(fill="x")
        if state != "disabled":
            enabled.append(button)

    def dismiss_if_unfocused():
        if popup.winfo_exists() and popup.focus_get() not in (popup, *enabled):
            popup.destroy()

    def move_focus(direction):
        current = popup.focus_get()
        if current in enabled:
            enabled[(enabled.index(current) + direction) % len(enabled)].focus_set()
        return "break"

    popup.bind("<FocusOut>", lambda _event: popup.after_idle(dismiss_if_unfocused))
    popup.bind("<Escape>", lambda _event: popup.destroy())
    popup.bind("<Up>", lambda _event: move_focus(-1))
    popup.bind("<Down>", lambda _event: move_focus(1))
    popup.bind("<Return>", lambda _event: popup.focus_get().invoke() if popup.focus_get() in enabled else None)
    popup.update_idletasks()
    left, top, right, bottom = monitor_bounds(anchor)
    width, height = popup.winfo_reqwidth(), popup.winfo_reqheight()
    anchor_x, anchor_y = anchor.winfo_rootx(), anchor.winfo_rooty()
    x = max(left, min(anchor_x, right - width))
    y = max(top, min(anchor_y + anchor.winfo_height(), bottom - height))
    popup.geometry(f"{x:+d}{y:+d}")
    popup.deiconify()
    (enabled[0] if enabled else popup).focus_force()


def motion_enabled():
    return os.getenv("ZERO_ANIM", "1").strip() != "0"


# Los perfiles por app pueden silenciar los avisos de Zero mientras esa app está activa.
QUIET = {"on": False}

_PATTERN_TITLES = {
    "particulas": "Partículas", "burbujas": "Burbujas", "estrellas": "Estrellas",
    "constelacion": "Constelación", "meteoros": "Meteoros", "orbitas": "Órbitas",
    "confeti": "Confeti", "bokeh": "Bokeh", "malla": "Malla", "tunel_luz": "Túnel de luz",
    "anillos": "Anillos", "olas_2d": "Olas 2D", "cuadros": "Cuadros",
    "torbellino": "Torbellino", "lluvia": "Lluvia", "ondas_sonoras": "Ondas sonoras",
    "rejilla": "Rejilla", "chispas_viajeras": "Chispas viajeras", "petalos": "Pétalos",
    "hexagonos": "Hexágonos", "plasma": "Plasma", "destellos": "Destellos",
    "cintas": "Cintas", "rayos": "Rayos", "cubos": "Cubos", "espectro": "Espectro",
    "tunel_cuadros": "Túnel de cuadros", "nodos": "Nodos",
    "triangulos": "Triángulos", "rombos": "Rombos", "hexagonos_huecos": "Hexágonos huecos",
    "estrellas_forma": "Estrellas de formas", "cruces": "Cruces", "engranajes": "Engranajes",
    "arcos": "Arcos", "espirales": "Espirales", "cuadrados_huecos": "Cuadrados huecos",
    "pentagonos": "Pentágonos", "octogonos": "Octógonos", "flechas": "Flechas",
    "zigzag": "Zigzag", "corazones": "Corazones", "hojas": "Hojas",
    "ondas_cuadradas": "Ondas cuadradas", "ladrillos": "Ladrillos", "mosaico": "Mosaico",
    "piramides": "Pirámides", "orbes": "Orbes",
    "aurora": "Aurora", "onda": "Onda", "barrido": "Barrido", "pulso": "Pulso",
    "diagonal": "Diagonal", "latido": "Latido", "marea": "Marea", "cometa": "Cometa",
    "destello": "Destello", "espiral": "Espiral", "rebote": "Rebote", "olas": "Olas",
    "chispas": "Chispas", "neon": "Neón", "cortina": "Cortina", "tunel": "Túnel",
    "vapor": "Vapor", "pendulo": "Péndulo", "cascada": "Cascada", "giro": "Giro",
    "eco": "Eco", "velo": "Velo", "parpadeo": "Parpadeo", "serpiente": "Serpiente",
    "orbita": "Órbita", "fijo": "Fijo",
}
_PATTERN_KEYS = tuple(_PATTERN_TITLES)
_PATTERN_KEYS_BY_TITLE = {title: key for key, title in _PATTERN_TITLES.items()}
_ICON_THEME_TITLES = {"fluent": "Fluent (Windows)", "cyber": "Cyberpunk",
                      "clasico": "Clásico"}
_ICON_THEME_KEYS = tuple(_ICON_THEME_TITLES)
_ICON_THEME_BY_TITLE = {title: key for key, title in _ICON_THEME_TITLES.items()}


def raise_then_normal(window, *, delay=600):
    """Trae la ventana al frente al abrirse y suelta el «siempre encima».

    Si se queda topmost, tapa el resto de programas y estorba para trabajar.
    """
    try:
        window.attributes("-topmost", True)
        window.lift()
    except tk.TclError:
        return

    def release():
        try:
            window.attributes("-topmost", False)
            window.lift()
        except tk.TclError:
            pass

    def cancel(job):
        try:
            window.after_cancel(job)
        except tk.TclError:
            pass

    try:
        job = window.after(delay, release)
    except tk.TclError:
        return
    # Si la ventana se cierra antes, no se deja un temporizador suelto.
    try:
        window.bind("<Destroy>", lambda _event, pending=job: cancel(pending), add="+")
    except tk.TclError:
        pass
_FPS_TITLES = {0: "Monitor", 60: "60 fps", 30: "30 fps"}
_FPS_KEYS = tuple(_FPS_TITLES)
_FPS_KEYS_BY_TITLE = {title: key for key, title in _FPS_TITLES.items()}
PREVIEW_WIDTH, PREVIEW_HEIGHT = 430, 52
PREVIEW_MS = 55
PREVIEW_FRAME_MS = 16
_PREVIEW_PALETTE = [(150, 60, 90), (40, 110, 170), (220, 160, 60)]


def _player_hint(fps):
    if fps == 0:
        return "A la frecuencia del monitor (≈10 % de un núcleo en un equipo a 100 Hz)."
    if fps == 60:
        return "60 fps: movimiento fluido y unos 6–7 % de un núcleo."
    return "30 fps: suficiente para un degradado lento y unos 4 % de un núcleo."


def sound(event: str) -> None:
    if QUIET["on"]:
        return
    try:
        from core.feedback import play

        play(event)
    except Exception:
        pass


class IconButton(tk.Canvas):
    """Botón con icono vectorial: los emojis se ven irregulares en Tk."""

    def __init__(self, parent, painter, command, size=None, fg=MUTED, hover=ACCENT, bg=PANEL):
        size = size or scale(28, parent)
        super().__init__(
            parent, width=size, height=size, bg=bg,
            highlightthickness=0, bd=0, cursor="hand2", takefocus=True,
        )
        self._painter = painter
        self._command = command
        self._fg = fg
        self._hover = hover
        self._paint(fg)
        self.bind("<Button-1>", lambda _event: self._command())
        self.bind("<Return>", lambda _event: self._command())
        self.bind("<space>", lambda _event: self._command())
        self.bind("<FocusIn>", lambda _event: self._paint(self._hover))
        self.bind("<FocusOut>", lambda _event: self._paint(self._fg))
        self.bind("<Enter>", lambda _event: self._paint(self._hover))
        self.bind("<Leave>", lambda _event: self._paint(self._fg))

    def _paint(self, color):
        self.delete("all")
        self._painter(self, color)
        if self.focus_get() == self:
            width, height = int(self["width"]), int(self["height"])
            self.create_rectangle(1, 1, width - 1, height - 1, outline=SIGNAL, width=1)


class PillButton(tk.Canvas):
    def __init__(self, parent, text, command, width=99, height=34):
        super().__init__(
            parent, width=width, height=height, bg=PANEL,
            highlightthickness=0, bd=0, cursor="hand2", takefocus=True,
        )
        self._text = text
        self._command = command
        self._enabled = True
        self._paint()
        self.bind("<Button-1>", self._on_click)
        self.bind("<Return>", self._on_click)
        self.bind("<space>", self._on_click)
        self.bind("<FocusIn>", lambda _event: self._paint())
        self.bind("<FocusOut>", lambda _event: self._paint())
        self.bind("<Enter>", lambda _event: self._paint(hover=True))
        self.bind("<Leave>", lambda _event: self._paint())

    def _paint(self, hover=False):
        self.delete("all")
        fill = ACCENT_HOVER if hover else ACCENT
        if not self._enabled:
            fill = SURFACE
        width, height = int(self["width"]), int(self["height"])
        cut_panel(self, 1, 1, width - 1, height - 1, fill=fill,
                  outline=SIGNAL if self.focus_get() == self else fill)
        self.create_text(
            width // 2, height // 2, text="Enviar  →" if self._text == "Enviar" else self._text,
            fill=BG if self._enabled else MUTED,
            font=("Segoe UI", 9, "bold"),
        )

    def _on_click(self, _event):
        if self._enabled:
            self._command()

    def set_enabled(self, enabled: bool, text: str | None = None) -> None:
        self._enabled = enabled
        if text is not None:
            self._text = text
        self._paint()


class VoicePopup:
    """Estado de la escucha y de la orden de voz."""

    WIDTH = PANEL_WIDTH
    HEIGHT = PANEL_HEIGHT
    BACKGROUND = HUD_PANEL

    def __init__(self, root, on_close=None, input_level=None):
        from core.app_settings import voice_hud_settings, voice_style

        self.window = tk.Toplevel(root)
        self.window.withdraw()
        self.window.title("Zero · Voz")
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        mark_tool_window(self.window)
        self.window.attributes("-alpha", 0.0)
        self._pulse_job = None
        self._explosion = None
        self._supernova_seconds = 16.0
        self._supernova_ignition = 6.5
        self._dismiss_job = None
        self._on_close = on_close
        self._input_level = 0.0
        self._read_input_level = input_level
        self._level = 0.0
        self._style = voice_style()
        self._phase = 0.0
        self._last_frame = time.monotonic()
        self._glyph_mix = 0.0
        self._glyph_color = HUD_SIGNAL
        self._media_card = None
        self._media_active = False
        self._media_reveal = 0.0
        self._cancel_media = lambda: None
        self._playback_meter = None
        self._playback_job = None
        self._playback_color = None
        self._playback_peak = 0.0
        self._playback_peaks = deque([0.0] * PLAYBACK_BAR_COUNT, maxlen=PLAYBACK_BAR_COUNT)
        self._offset = 0
        self._alpha = 0.0
        self._base_opacity = window_opacity()
        self._cancel_transition = lambda: None
        self._cancel_accent = lambda: None
        self._accent = HUD_SIGNAL
        self._leaving = False
        self._allow_motion = motion_enabled()
        self._layout = voice_hud_settings()
        self._motion = self._allow_motion and self._layout.motion
        self._frame_ms = FRAME_MS

        transparent = TRANSPARENT if os.name == "nt" else self.BACKGROUND
        self.canvas = tk.Canvas(self.window, width=self.WIDTH, height=self.HEIGHT,
                                bg=transparent, highlightthickness=0, bd=0)
        self.canvas.pack()
        self._view = VoicePanelView(self.canvas)
        self._frame_handle = passive_window(self.window)
        self._side_edges = VoiceEdges(self.window)
        self._window_size = None
        self._configure_layout(self._layout, {
            "HUD_PANEL": HUD_PANEL, "HUD_BORDER": HUD_BORDER, "HUD_TEXT": HUD_TEXT,
            "HUD_MUTED": HUD_MUTED, "HUD_SIGNAL": HUD_SIGNAL,
        })
        self.window.bind("<Destroy>", self._on_destroy, add="+")

    def _on_destroy(self, event):
        if event.widget is self.window:
            self._cancel_jobs()
            self._cancel_dismiss()
            self._cancel_media()
            self._stop_playback_meter()
            self._close_explosion()

    def set_style(self, style):
        self._style = style
        if self.window.state() != "withdrawn" and not self._leaving:
            self._cancel_jobs()
            self._paint_motion()

    def _configure_layout(self, layout, palette):
        self._layout = layout
        self._palette = palette
        self._motion = self._allow_motion and layout.motion
        self._monitor = monitor_bounds(self.window, layout.monitor)
        self._placement = panel_position(self._monitor, layout)
        _, _, width, height, scale = self._placement
        self._resize_canvas(width, height)
        self._view.configure(layout, palette, scale)
        self.edge = self._view.edge
        self.canvas.itemconfigure(self.edge, fill=self._accent)

    def _resize_canvas(self, width, height):
        if self._window_size != (width, height):
            self._window_size = (width, height)
            self.canvas.configure(width=width, height=height)
            self.window.geometry(f"{width}x{height}")

    def show(self, layout=None):
        from core.app_settings import voice_hud_settings, voice_style
        from core.ui_theme import color_profiles

        self._style = voice_style()
        self._base_opacity = window_opacity()
        profiles, selected = color_profiles()
        palette = profiles[selected]
        self._cancel_accent()
        self._configure_layout(layout if layout is not None else voice_hud_settings(), palette)
        self._side_edges.show(self._monitor, self._layout.edge_color or hud_color(palette, "HUD_SIGNAL"),
                             self._layout)
        if self.window.state() == "withdrawn":
            self._offset, self._alpha = (self._layout.slide_px, 0.0) if self._motion else (0, 1.0)
            self._paint_position(self._offset, self._alpha)
            self.window.deiconify()
            self.window.lift()
            self._transition(0, 1.0, self._layout.enter_ms)
        elif self._leaving:
            self._transition(0, 1.0, self._layout.enter_ms)
        else:
            self._paint_position(self._offset, self._alpha)
        self._frame_ms = max(1, round(1000 / display_refresh_rate(self.window)))
        self._leaving = False
        self._listen_color = hud_color(palette, "HUD_LISTEN")
        self._show_listening()

    def _show_listening(self):
        from core.voice_settings import read_settings

        hint = ("Di una frase entrenada." if read_settings()["acoustic_only"]
                else "Di una orden o «cerrar» para salir.")
        self.update("Escuchando", hint, self._listen_color, mode="listen")

    def play_explosion(self):
        from core.supernova import DURATION, IGNITION
        from core.supernova_overlay import SupernovaOverlay

        self._supernova_seconds = DURATION
        self._supernova_ignition = IGNITION
        if self.window.state() == "withdrawn" or self._leaving:
            self.show()
        if not self._motion:
            sound("supernova")
            self.update("Supernova", "", YELLOW, mode="result")
            return
        self._close_explosion()
        try:
            self._explosion = SupernovaOverlay(self.window, self._monitor)
            if self._explosion.fallback_reason:
                log(f"Supernova en modo software: {self._explosion.fallback_reason}")
        except Exception as exc:
            log(f"Supernova: {exc}")
            self.update("Supernova", "El efecto visual no está disponible.", YELLOW, mode="result")
            return
        self._explosion_period = 1.0 / display_refresh_rate(self.window)
        self._explosion_started = time.monotonic()
        self._impact_played = False
        sound("supernova-charge")
        self.update("Supernova", "", YELLOW, mode="explosion")

    def _close_explosion(self):
        if self._explosion is not None:
            self._explosion.close()
            self._explosion = None

    @property
    def explosion_active(self):
        return self._explosion is not None

    def set_input_level(self, value):
        self._input_level = value
        if (value > 0.10 and self._pulse_job is None and self._motion
                and self.window.state() != "withdrawn" and not self._leaving):
            self._paint_motion()

    def update(self, status, message, color=HUD_SIGNAL, *, mode="working"):
        color = hud_state(color)
        self._cancel_jobs()
        self._cancel_dismiss()
        self._clear_media_card()
        if self._mode_for_symbol() and mode != getattr(self, "_mode", None) and self._motion:
            self._glyph_mix = 0.0
        if mode != "explosion":
            self._close_explosion()
        self._mode = mode
        self._last_frame = time.monotonic()
        self._view.set_state(status, message, mode)
        self._transition_accent(color)
        if self._mode_for_symbol():
            self._glyph_color = color
        if self.window.state() != "withdrawn" and not self._leaving:
            self._paint_motion()
            if mode in {"success", "error", "result"}:
                self.dismiss_after(self._layout.result_ms)

    def show_media(self, title, details, cover, *, error=False, source=""):
        from core.media_card import HEIGHT, MediaCard
        from core.windows_media import PlaybackPeak

        color = hud_color(self._palette, "HUD_ERROR" if error else "HUD_SIGNAL")
        self.update("Multimedia", "", color, mode="error" if error else "result")
        self._playback_color = color
        self._view.set_playback_peaks(self._playback_peaks, color)
        if source:
            self._playback_meter = PlaybackPeak(source)
            self._playback_job = self.window.after(50, self._sample_playback_meter)
        if self._media_card is None:
            self._media_card = MediaCard(self.canvas)
        _, _, width, height, scale = self._placement
        _, top, _, bottom = self._monitor
        _, seam, card_width = self._view.media_join
        card_height = min(round(HEIGHT * scale), bottom - top - seam)
        if card_height < 2:
            return
        self._media_card.prepare(title, details, cover, color, hud_color(self._palette, "HUD_TEXT"),
                                 (card_width, card_height), view=self._view)
        self._media_active = True
        self._resize_canvas(width, max(height, seam + card_height))
        self._cancel_dismiss()
        hold_ms = max(self._layout.result_ms, 8500)
        self._animate_media_card(1.0, 580, on_done=lambda: self.dismiss_after(hold_ms))

    def _sample_playback_meter(self):
        peak = self._playback_meter.sample()
        if peak >= 0.003:
            smoothing = 0.7 if peak > self._playback_peak else 0.35
            self._playback_peak += (peak - self._playback_peak) * smoothing
            self._playback_peaks.append(min(1.0, self._playback_peak))
            self._view.set_playback_peaks(self._playback_peaks, self._playback_color)
        elif self._playback_peak:
            self._reset_playback_peaks()
            self._view.set_playback_peaks(self._playback_peaks, self._playback_color)
        self._playback_job = self.window.after(50, self._sample_playback_meter)

    def _reset_playback_peaks(self):
        self._playback_peak = 0.0
        self._playback_peaks.extend([0.0] * PLAYBACK_BAR_COUNT)

    def _stop_playback_meter(self):
        if self._playback_job is not None:
            self.window.after_cancel(self._playback_job)
            self._playback_job = None
        if self._playback_meter is not None:
            self._playback_meter.close()
            self._playback_meter = None
        self._reset_playback_peaks()

    def _animate_media_card(self, end, duration, on_done=None):
        self._cancel_media()
        start = self._media_reveal

        def paint(progress):
            self._media_reveal = start + (end - start) * progress
            self._paint_position(self._offset, self._alpha)

        self._cancel_media = animate_frames(self.window, duration, paint, motion=self._motion, on_done=on_done)

    def _clear_media_card(self):
        self._cancel_media()
        if self._playback_color is not None:
            self._stop_playback_meter()
            self._view.set_playback_peaks(None)
            self._playback_color = None
        active = self._media_active
        self._media_active = False
        self._media_reveal = 0.0
        if self._media_card is not None:
            self._media_card.hide()
        if active:
            self._view.set_media_attached(False)
            self._resize_canvas(*self._placement[2:4])
            self._paint_position(self._offset, self._alpha)

    def panel_rect(self):
        """Rectángulo del panel en pantalla (None si está oculto)."""
        if self.window.state() == "withdrawn":
            return None
        x, y, width, height, _ = self._placement
        return x, y, width, height

    def monitor(self):
        return self._monitor

    def dismiss_after(self, duration_ms):
        self._cancel_dismiss()
        self._dismiss_job = self.window.after(duration_ms, self._dismiss)

    def _mode_for_symbol(self):
        return getattr(self, "_mode", None) in {"question", "success", "error", "result"}

    def _cancel_dismiss(self):
        if self._dismiss_job is not None:
            self.window.after_cancel(self._dismiss_job)
            self._dismiss_job = None

    def _dismiss(self):
        self._dismiss_job = None
        self.hide()

    def _paint_motion(self):
        now = time.monotonic()
        self._pulse_job = None
        if self._mode == "explosion":
            elapsed = now - self._explosion_started
            if elapsed >= self._supernova_seconds:
                self._show_listening()
            else:
                try:
                    self._explosion.draw(elapsed)
                    if elapsed >= self._supernova_ignition and not self._impact_played:
                        self._impact_played = True
                        sound("supernova")
                except Exception as exc:
                    log(f"Supernova: {exc}")
                    self._show_listening()
                    return
                period = self._explosion_period
                next_tick = (round(elapsed / period) + 1) * period
                spent = time.monotonic() - self._explosion_started
                delay = max(1, round(1000 * (next_tick - spent)))
                self._pulse_job = self.window.after(delay, self._paint_motion)
            return

        delta = min(0.05, max(0.001, now - self._last_frame))
        self._last_frame = now
        if self._motion:
            if self._read_input_level is not None:
                self._input_level = self._read_input_level()
            level = min(1.0, max(0.0, self._input_level))
            response = 1 - math.exp(-delta / (0.065 if level > self._level else 0.23))
            self._level += (level - self._level) * response
            self._phase += delta * (0.85 + self._level * 1.15)
        target = 1.0 if self._mode_for_symbol() else 0.0
        if self._motion:
            self._glyph_mix += (target - self._glyph_mix) * (1 - math.exp(-delta / 0.09))
        else:
            self._glyph_mix = target
        if abs(target - self._glyph_mix) < 0.005:
            self._glyph_mix = target

        self._view.paint_figure(self._style, self._phase, self._level, self._glyph_mix, self._glyph_color)
        active = (self._mode in {"listen", "working"} or self._level >= 0.07
                  or self._glyph_mix != target)
        if self._motion and active and self._layout.show_figure:
            self._pulse_job = self.window.after(self._frame_ms, self._paint_motion)

    def suspend(self):
        self._close_explosion()
        self._clear_media_card()
        if getattr(self, "_mode", None) == "explosion":
            self._mode = "listen"
        self._cancel_dismiss()
        self._cancel_transition()
        self._cancel_accent()
        self._cancel_jobs()
        self._leaving = False
        self._withdraw()

    def hide(self):
        self._close_explosion()
        if getattr(self, "_mode", None) == "explosion":
            self._mode = "listen"
        self._cancel_dismiss()
        if self._on_close is not None:
            self._on_close()
        self._input_level = self._level = 0.0
        self._cancel_accent()
        self._cancel_jobs()
        if self._leaving or self.window.state() == "withdrawn":
            return
        self._leaving = True
        if self._playback_color is not None:
            self._stop_playback_meter()
            self._view.set_playback_peaks(self._playback_peaks, self._playback_color)

        def leave():
            self._transition(self._layout.slide_px * 0.75, 0.0, self._layout.exit_ms)

        if self._media_reveal > 0:
            self._animate_media_card(0.0, 230, on_done=leave)
        else:
            self._clear_media_card()
            leave()

    def _transition_accent(self, color):
        self._cancel_accent()
        if self._accent == color:
            return
        start = self.canvas.winfo_rgb(self._accent)
        end = self.canvas.winfo_rgb(color)

        def paint(progress):
            self._accent = color if progress == 1 else "#" + "".join(
                f"{round((a + (b - a) * progress) / 257):02x}" for a, b in zip(start, end)
            )
            self.canvas.itemconfigure(self.edge, fill=self._accent)

        visible = self.window.state() != "withdrawn" and not self._leaving
        self._cancel_accent = animate_frames(self.window, 180, paint, motion=self._motion and visible)

    def refresh_opacity(self):
        self._base_opacity = window_opacity()
        if self.window.state() != "withdrawn":
            self._paint_position(self._offset, self._alpha)

    def _paint_position(self, offset, alpha):
        self._offset, self._alpha = offset, alpha
        x, y, _, _, scale = self._placement
        dx, dy = {
            "left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1), "fade": (0, 0),
        }[self._layout.slide_direction]
        x, y = round(x + dx * offset * scale), round(y + dy * offset * scale)
        opacity = round(alpha * self._base_opacity, 3)
        if self._media_active:
            visible = round(self._media_card.size[1] * self._media_reveal)
            _, top, _, bottom = self._monitor
            y = max(top, min(y, bottom - self._window_size[1]))
            self._view.set_media_attached(visible > 1)
            self._media_card.reveal(visible)
        place_window(self.window, self._frame_handle, x, y)
        self.window.attributes("-alpha", opacity)
        self._side_edges.opacity(alpha)

    def _withdraw(self):
        self._clear_media_card()
        self.window.withdraw()
        self._side_edges.hide()

    def _transition(self, end_offset, end_alpha, duration):
        self._cancel_transition()
        offset, alpha = self._offset, self._alpha

        def paint(progress):
            self._paint_position(offset + (end_offset - offset) * progress,
                                 alpha + (end_alpha - alpha) * progress)

        self._cancel_transition = animate_frames(
            self.window, duration, paint, motion=self._motion,
            on_done=self._withdraw if end_alpha == 0 else None,
        )

    def _cancel_jobs(self):
        if self._pulse_job is not None:
            self.window.after_cancel(self._pulse_job)
            self._pulse_job = None


class LogViewer:
    """Lee los registros de `logs/` sin salir de Zero."""

    MAX_LINES = 600

    def __init__(self, root, initial: str = "zero_ui.log"):
        from tkinter import ttk

        self.window = tk.Toplevel(root)
        self.window.title("Zero · Registros")
        restore(self.window, "logs", 900, 600, anchor="center", min_width=520, min_height=360)
        remember(self.window, "logs")
        follow_dpi(self.window)
        raise_then_normal(self.window)
        self._refresh_job = None
        self._source = tk.StringVar(value=initial)

        panel = ttk.Frame(self.window, padding=14)
        panel.pack(fill="both", expand=True)

        toolbar = ttk.Frame(panel)
        toolbar.pack(fill="x")
        ttk.Label(toolbar, text="Archivo").pack(side="left")
        self.files = ttk.Combobox(
            toolbar, textvariable=self._source, values=self._log_files(), state="readonly", width=24,
        )
        self.files.pack(side="left", padx=(6, 12))
        self.files.bind("<<ComboboxSelected>>", lambda _event: self.refresh())
        ttk.Label(toolbar, text="Filtrar").pack(side="left")
        self.filter = tk.StringVar()
        entry = ttk.Entry(toolbar, textvariable=self.filter, width=22)
        entry.pack(side="left", padx=(6, 6))
        entry.bind("<Return>", lambda _event: self.refresh())
        self.auto = tk.BooleanVar(value=True)
        ttk.Checkbutton(toolbar, text="Auto", variable=self.auto,
                        command=self._schedule).pack(side="left")
        refresh = ttk.Button(toolbar, text="Actualizar", command=self.refresh)
        refresh.pack(side="left", padx=(8, 0))

        wrapper = ttk.Frame(panel)
        wrapper.pack(fill="both", expand=True, pady=(10, 8))
        self.text = tk.Text(
            wrapper, width=104, height=26, wrap="word", font=("Consolas", 10),
            bg=BG, fg=TEXT, insertbackground=SIGNAL, relief="flat",
        )
        vertical = ttk.Scrollbar(wrapper, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=vertical.set)
        wrapper.rowconfigure(0, weight=1)
        wrapper.columnconfigure(0, weight=1)
        self.text.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")

        actions = ttk.Frame(panel)
        actions.pack(fill="x")
        self.status = tk.StringVar()
        ttk.Label(actions, textvariable=self.status).pack(side="left")
        ttk.Button(actions, text="Vaciar archivo", command=self._clear).pack(side="right")
        ttk.Button(actions, text="Abrir carpeta", command=self._open_folder).pack(side="right", padx=(0, 8))

        from core.editor_style import style_editor

        style_editor(self.window, refresh)
        self.window.protocol("WM_DELETE_WINDOW", self._close)
        self.refresh()
        self._schedule()
        self.window.lift()

    @staticmethod
    def _log_files() -> list[str]:
        try:
            return sorted(path.name for path in LOGS_DIR.glob("*.log"))
        except OSError:
            return ["zero_ui.log"]

    def _path(self) -> Path:
        return LOGS_DIR / (self._source.get() or "zero_ui.log")

    def refresh(self):
        path = self._path()
        needle = self.filter.get().strip().casefold()
        try:
            from core.log_files import tail_lines

            lines = tail_lines(path, limit=self.MAX_LINES)
        except OSError as exc:
            self.text.delete("1.0", "end")
            self.text.insert("1.0", f"No pude leer {path.name}: {exc}")
            self.status.set("Sin archivo")
            return
        if needle:
            lines = [line for line in lines if needle in line.casefold()]
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", "".join(lines))
        self.text.see("end")
        self.status.set(f"{path.name} · {len(lines)} líneas")

    def _schedule(self):
        if self._refresh_job is not None:
            try:
                self.window.after_cancel(self._refresh_job)
            except tk.TclError:
                pass
            self._refresh_job = None
        if self.auto.get():
            self._refresh_job = self.window.after(1500, self._tick)

    def _tick(self):
        self._refresh_job = None
        if not self.window.winfo_exists():
            return
        self.refresh()
        self._schedule()

    def _clear(self):
        from tkinter import messagebox

        path = self._path()
        if not messagebox.askyesno("Zero", f"¿Vaciar {path.name}?", parent=self.window):
            return
        try:
            path.write_text("", encoding="utf-8")
        except OSError as exc:
            self.status.set(f"No pude vaciar: {exc}")
            return
        self.refresh()

    def _open_folder(self):
        try:
            LOGS_DIR.mkdir(exist_ok=True)
            os.startfile(str(LOGS_DIR))  # type: ignore[attr-defined]
        except OSError as exc:
            self.status.set(str(exc))

    def _close(self):
        if self._refresh_job is not None:
            try:
                self.window.after_cancel(self._refresh_job)
            except tk.TclError:
                pass
            self._refresh_job = None
        self.window.destroy()


def voice_tas_actions():
    from core.tas_sequences import load_sequences, sequence_command

    try:
        return {
            f"TAS · {sequence['name']}": sequence_command(key)
            for key, sequence in load_sequences().items()
        }
    except ValueError:
        return {}


class ChatHistoryWindow:
    """Busca en las conversaciones guardadas y muestra el mensaje completo."""

    def __init__(self, parent):
        from tkinter import ttk

        from core import chat_history
        from core.editor_style import style_editor

        self.history = chat_history
        self.entries = []
        self.window = tk.Toplevel(parent)
        self.window.title("Zero · historial de conversaciones")
        self.window.configure(bg=PANEL)
        apply_panel_opacity(self.window)
        style_editor(self.window)
        width, height = restore(self.window, "history", 620, 560)
        follow_dpi(self.window)
        remember(self.window, "history")

        outer = tk.Frame(self.window, bg=PANEL, padx=14, pady=12)
        outer.pack(fill="both", expand=True)
        search_row = tk.Frame(outer, bg=PANEL)
        search_row.pack(fill="x")
        ttk.Label(search_row, text="Buscar").pack(side="left")
        self.query = tk.StringVar()
        entry = ttk.Entry(search_row, textvariable=self.query)
        entry.pack(side="left", fill="x", expand=True, padx=(8, 0))
        entry.bind("<Return>", lambda _event: self.refresh())
        entry.focus_set()
        ttk.Button(search_row, text="Buscar", command=self.refresh).pack(side="left", padx=(6, 0))

        body = tk.Frame(outer, bg=PANEL)
        body.pack(fill="both", expand=True, pady=(10, 0))
        list_frame = tk.Frame(body, bg=PANEL)
        list_frame.pack(side="left", fill="y")
        self.list = tk.Listbox(
            list_frame, width=34, height=18, bg=SURFACE, fg=TEXT, selectbackground=SELECT,
            selectforeground=TEXT, highlightthickness=0, borderwidth=0, activestyle="none",
            font=("Segoe UI", 9),
        )
        self.list.pack(fill="y", expand=True)
        self.list.bind("<<ListboxSelect>>", lambda _event: self.show_selected())
        detail_frame = tk.Frame(body, bg=PANEL)
        detail_frame.pack(side="left", fill="both", expand=True, padx=(10, 0))
        self.detail = tk.Text(
            detail_frame, wrap="word", bg=SURFACE, fg=TEXT, insertbackground=SIGNAL,
            highlightthickness=0, borderwidth=0, padx=10, pady=8, height=18, font=("Segoe UI", 9),
        )
        self.detail.pack(fill="both", expand=True)
        self.detail.configure(state="disabled")

        self.status = tk.StringVar(value="")
        ttk.Label(outer, textvariable=self.status, wraplength=560, justify="left").pack(
            fill="x", anchor="w", pady=(8, 0),
        )
        buttons = tk.Frame(outer, bg=PANEL)
        buttons.pack(fill="x", pady=(8, 0))
        ttk.Button(buttons, text="Borrar historial", command=self.clear).pack(side="left")
        ttk.Button(buttons, text="Cerrar", command=self.close).pack(side="right")
        self.window.bind("<Escape>", lambda _event: self.close())
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()

    def refresh(self):
        self.entries = self.history.search(self.query.get(), limit=120)
        self.list.delete(0, "end")
        for entry in self.entries:
            preview = " ".join(entry["text"].split())[:44]
            self.list.insert("end", f"{entry['when']} · {entry['role']} · {preview}")
        total = self.history.count()
        self.status.set(f"{len(self.entries)} mensajes encontrados de {total} guardados.")
        if self.entries:
            self.list.selection_set("end")
            self.list.see("end")
            self.show_selected()
        else:
            self._show_text("No hay mensajes que coincidan.")

    def _show_text(self, text):
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", text)
        self.detail.configure(state="disabled")

    def show_selected(self):
        selection = self.list.curselection()
        if not selection or selection[0] >= len(self.entries):
            return
        entry = self.entries[selection[0]]
        self._show_text(f"{entry['role']} · {entry['when']}\n\n{entry['text']}")

    def clear(self):
        from tkinter import messagebox

        if not messagebox.askyesno("Borrar historial", "¿Eliminar todas las conversaciones guardadas?",
                                   parent=self.window):
            return
        self.history.clear()
        self.refresh()
        self.status.set("Historial borrado.")

    def close(self):
        try:
            if self.window.winfo_exists():
                remember(self.window, "history")
        except tk.TclError:
            pass
        self.window.destroy()


class SettingsWindow:
    """Registro de actividad y frases de voz, en una sola ventana."""

    def __init__(self, root, open_tas=None, on_visual=None, open_calibration=None, on_opacity=None, *,
                 on_push_to_talk=None, on_restart=None, on_handsfree=None, on_discord_presence=None,
                 on_mini_player=None, on_mini_monitors=None, open_channels=None):
        from tkinter import ttk

        from core.app_settings import activity_log_enabled
        from core.editor_style import style_editor
        from core.voice_settings import read_settings

        self.root = root
        self.window = tk.Toplevel(root)
        # Se construye oculta y transparente: así el primer pintado ya usa el tema
        # oscuro completo y no se ve el destello blanco del fondo por defecto.
        self.window.withdraw()
        self.window.attributes("-alpha", 0.0)
        self.window.title("Zero · Configuración")
        self.window.configure(bg=BG)
        apply_tk_icon(self.window)
        # Se trae al frente al abrir, pero no se queda «siempre encima»: molesta
        # para trabajar con otras ventanas.
        raise_then_normal(self.window)
        width, height = restore(self.window, "settings", 980, 860, anchor="top-left", margin=30,
                                min_width=820, min_height=600)
        if width < 900 or height < 720:
            # Ventanas guardadas por versiones anteriores se abren ya grandes.
            self.window.update_idletasks()
            self.window.geometry(f"980x860+{self.window.winfo_x()}+{self.window.winfo_y()}")
        remember(self.window, "settings")
        follow_dpi(self.window)
        self._viewer = None
        self._hud_editor = None
        self._hud_demo = None
        self._on_visual = on_visual
        self._on_opacity = on_opacity
        self._on_restart = on_restart
        self._open_tas = open_tas
        self._open_calibration = open_calibration
        self._open_channels = open_channels
        self._on_push_to_talk = on_push_to_talk
        self._on_handsfree = on_handsfree
        self._on_discord_presence = on_discord_presence
        self._on_mini_player = on_mini_player
        self._on_mini_monitors = on_mini_monitors
        self._edit_monitor = 0
        self._monitor_boxes = {}
        self._tab_pages = {}
        self._tab_order = []
        self._tab_built = set()
        self._autostart_checked = False
        self._activity_checked = False
        self.status = tk.StringVar()

        outer = ttk.Frame(self.window, padding=18)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Configuración", font=(DISPLAY_FONT, 23)).pack(anchor="w", pady=(0, 10))
        self.tabs = ttk.Notebook(outer)
        self.tabs.pack(fill="both", expand=True)
        self.voice_tab = self._add_tab("voice", "Comandos de voz")
        self._add_tab("appearance", "Panel de voz")
        self._add_tab("colors", "Colores")
        self._add_tab("general", "General")
        self._add_tab("player", "Reproductor")
        self._add_tab("data", "Datos")
        self._add_tab("calibration", "Calibración de voz")
        self._add_tab("windows", "Ventanas")
        self.tabs.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        self.window.bind("<MouseWheel>", self._wheel_page, add="+")
        for key in ("voice", "general", "calibration"):
            self._ensure_tab(key)

        ttk.Label(outer, textvariable=self.status, wraplength=595, justify="left").pack(
            fill="x", anchor="w", pady=(8, 0),
        )
        style_editor(self.window, self.save_phrases_button)
        self.target = None
        self._refresh_actions()
        self._load()
        self.window.update_idletasks()
        self.window.attributes("-alpha", 0.0)
        self.window.deiconify()
        self.window.update()
        apply_panel_opacity(self.window)
        self.window.lift()
        self._prebuild_job = self.window.after(900, self._prebuild_visual_tabs)
        self.window.bind("<Destroy>", self._on_destroyed, add="+")
        self.window.protocol("WM_DELETE_WINDOW", self.close)

    def _cancel_prebuild_job(self):
        job, self._prebuild_job = self.__dict__.get("_prebuild_job"), None
        if job is not None:
            try:
                self.window.after_cancel(job)
            except tk.TclError:
                pass

    def _on_destroyed(self, event):
        if event.widget is self.window:
            self._cancel_prebuild_job()
            self._stop_preview()

    def close(self):
        """Cierra la ventana cancelando el trabajo pendiente de preconstrucción."""
        self._cancel_prebuild_job()
        self._stop_preview()
        try:
            if self.window.winfo_exists():
                self.window.destroy()
        except tk.TclError:
            pass

    _LAZY_ATTRIBUTES = {
        "visual_choice": "appearance", "visual_picker": "appearance",
        "hud_editor_button": "appearance", "_visual_preview": "appearance",
        "_fit_preview": "appearance",
        "save_color_button": "colors", "apply_color_button": "colors",
    }

    def __getattr__(self, name):
        """Construye la pestaña de colores la primera vez que se pide un control suyo."""
        key = SettingsWindow._LAZY_ATTRIBUTES.get(name)
        if key is None or "_tab_pages" not in self.__dict__:
            raise AttributeError(name)
        self._ensure_tab(key)
        if name in self.__dict__:
            return self.__dict__[name]
        raise AttributeError(name)

    def _add_tab(self, key, title):
        page = ScrollablePage(self.tabs)
        self.tabs.add(page, text=title)
        self._tab_pages[key] = page
        self._tab_order.append(key)
        return page

    def _ensure_tab(self, key):
        if key not in self._tab_pages or key in self._tab_built:
            return
        from core.editor_style import style_widgets

        self._tab_built.add(key)
        page = self._tab_pages[key]
        pages = [page]
        if key in {"appearance", "colors"}:
            pages = [self._tab_pages["appearance"], self._tab_pages["colors"]]
        # Se construye con el contenido oculto para que nunca se vea el tema claro.
        for item in pages:
            item.set_content_visible(False)
        try:
            if key == "voice":
                self._build_voice_tab(page.content)
            elif key == "general":
                self._build_general_tab(page.content)
            elif key == "player":
                self._build_player_tab(page.content)
            elif key == "data":
                self._build_data_tab(page.content)
            elif key == "calibration":
                self._build_calibration_tab(page.content)
            elif key == "windows":
                self._build_opacity_tab(page.content, self._on_opacity)
            elif key in {"appearance", "colors"}:
                self._tab_built.update({"appearance", "colors"})
                self._build_animation_tab(
                    self._tab_pages["appearance"].content, self._tab_pages["colors"].content, self._on_visual,
                )
        finally:
            for item in pages:
                style_widgets(item)
                item.set_content_visible(True)
        for item in pages:
            self._make_responsive(item)
        if "appearance" in pages:
            fit_preview = getattr(self, "_fit_preview", None)
            if fit_preview is not None:
                fit_preview()

    def _make_responsive(self, page):
        """Reajusta el ancho de los textos cuando cambia el tamaño de la ventana."""
        container = page.content
        if getattr(page, "_zero_responsive", False):
            return
        page._zero_responsive = True

        def columns_of(widget):
            """2 si el texto vive en una de las dos columnas del reproductor."""
            columns = getattr(self, "_player_columns", None)
            node = widget
            while node is not None:
                if node is columns:
                    return 2
                node = getattr(node, "master", None)
            return 1

        def fit():
            # El ancho bueno es el del canvas visible; si aún no está mapeado, se
            # deja para el primer <Configure> de verdad.
            visible = page.canvas.winfo_width()
            if visible <= 1:
                return
            total = max(300, visible - 24)
            pending = [container]
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if widget.winfo_class() not in {"TLabel", "Label"}:
                    continue
                try:
                    if int(widget.cget("wraplength") or 0) <= 0:
                        continue
                    divisor = columns_of(widget)
                    width = total if divisor == 1 else max(160, total // 2 - 24)
                    widget.configure(wraplength=width)
                except (tk.TclError, ValueError):
                    continue

        debouncer = Debouncer(container, 120, fit)
        page.canvas.bind("<Configure>", lambda _event: debouncer.schedule(), add="+")
        container.bind(
            "<Configure>",
            lambda event: debouncer.schedule() if event.widget is container else None,
            add="+",
        )
        fit()

    def _prebuild_visual_tabs(self):
        """Prepara Panel de voz y Colores tras abrir la ventana, sin bloquear el clic."""
        if "appearance" in self._tab_built:
            return
        try:
            self._ensure_tab("appearance")
        except tk.TclError:
            pass

    def _on_tab_changed(self, _event=None):
        try:
            index = self.tabs.index(self.tabs.select())
        except tk.TclError:
            return
        if 0 <= index < len(self._tab_order):
            key = self._tab_order[index]
            self._ensure_tab(key)
            if key == "general" and not self._autostart_checked:
                self._autostart_checked = True
                self._load_autostart()
            elif key == "data" and not self._activity_checked:
                self._activity_checked = True
                self._load_activity()

    def _wheel_page(self, event):
        try:
            index = self.tabs.index(self.tabs.select())
        except tk.TclError:
            return
        if 0 <= index < len(self._tab_order):
            page = self._tab_pages[self._tab_order[index]]
            page.scroll_by(event.delta, event.widget)

    def _build_voice_tab(self, panel):
        from tkinter import ttk

        panel.columnconfigure(0, weight=1)
        ttk.Label(panel, text="Acción de Zero", font=("Segoe UI", 10, "bold")).grid(row=0, sticky="w")
        picker = ttk.Frame(panel)
        picker.grid(row=1, sticky="ew", pady=(4, 12))
        self.command = ttk.Combobox(picker, width=16)
        self.command.set("abre discord")
        self.command.pack(side="left", fill="x", expand=True)
        self.command.bind("<<ComboboxSelected>>", lambda _event: self._load())
        self.command.bind("<Return>", lambda _event: self._load())
        self.command.bind("<KeyRelease>", self._filter_actions)
        ttk.Button(picker, text="Cargar", command=self._load).pack(side="left", padx=(6, 0))
        if self._open_tas is not None:
            ttk.Button(picker, text="Crear acción TAS…", command=self._open_tas).pack(side="left", padx=(6, 0))

        ttk.Label(panel, text="Frases alternativas · Una por línea").grid(row=2, sticky="w")
        self.phrases = tk.Text(
            panel, width=1, height=7, wrap="word", font=("Segoe UI", 11),
            bg=SURFACE, fg=TEXT, insertbackground=SIGNAL, selectbackground=SELECT, selectforeground=TEXT,
            undo=True, padx=9, pady=7, borderwidth=0, highlightthickness=1, highlightbackground=BORDER,
            highlightcolor=SIGNAL,
        )
        self.phrases.grid(row=3, sticky="ew", pady=(4, 7))

        buttons = ttk.Frame(panel)
        buttons.grid(row=4, sticky="ew", pady=(1, 8))
        self.save_phrases_button = ttk.Button(buttons, text="Guardar frases", command=self._save)
        self.save_phrases_button.pack(side="left")
        ttk.Button(buttons, text="Restaurar originales", command=self._restore).pack(side="left", padx=6)
        ttk.Separator(panel).grid(row=5, sticky="ew", pady=(2, 9))
        ttk.Label(panel, text="Probar una frase sin ejecutar la acción").grid(row=6, sticky="w")
        tester = ttk.Frame(panel)
        tester.grid(row=7, sticky="ew", pady=(4, 1))
        self.probe = tk.StringVar()
        entry = ttk.Entry(tester, textvariable=self.probe)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda _event: self._probe())
        ttk.Button(tester, text="Probar frase", command=self._probe).pack(side="left", padx=(6, 0))

    def _section(self, panel, title, hint=None, *, first=False, wrap=None):
        """Bloque de ajustes con el mismo formato en todas las pestañas."""
        from tkinter import ttk

        if not first:
            ttk.Separator(panel).pack(fill="x", pady=(2, 12))
        ttk.Label(panel, text=title, font=("Segoe UI", 11, "bold")).pack(anchor="w")
        if hint:
            label = ttk.Label(panel, text=hint, wraplength=475, justify="left")
            label.pack(anchor="w", pady=(2, 0))
            if wrap is not None:
                wrap.append(label)
        body = ttk.Frame(panel)
        body.pack(fill="x", anchor="w", pady=(8, 14))
        return body

    def _build_general_tab(self, panel):
        from tkinter import ttk

        from core.app_settings import activity_log_enabled, discord_presence
        from core.voice_settings import read_settings

        body = self._section(panel, "Registro",
                             "Guarda la actividad, las llamadas al modelo y lo que entiende la voz.",
                             first=True)
        self.log_enabled = tk.BooleanVar(value=activity_log_enabled())
        ttk.Checkbutton(
            body, text="Guardar registro de actividad y de llamadas al modelo",
            variable=self.log_enabled, command=self._toggle_log,
        ).pack(anchor="w")
        self.trace = tk.BooleanVar(value=read_settings()["trace"] is not False)
        ttk.Checkbutton(
            body, text="Registrar transcripciones y decisiones de voz",
            variable=self.trace, command=self._toggle_trace,
        ).pack(anchor="w", pady=(4, 0))
        ttk.Button(body, text="Ver registros…", command=self._open_logs).pack(anchor="w", pady=(8, 0))

        body = self._section(panel, "Inicio con Windows",
                             "Arranca en segundo plano y queda en el área de notificación.")
        self.autostart = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            body, text="Iniciar Zero al entrar en Windows (en segundo plano)",
            variable=self.autostart, command=self._toggle_autostart,
        ).pack(anchor="w")
        self.autostart_hint = tk.StringVar(value="Se comprueba al abrir esta pestaña.")
        ttk.Label(body, textvariable=self.autostart_hint, wraplength=475, justify="left").pack(
            anchor="w", pady=(4, 0),
        )

        body = self._section(panel, "Discord",
                             "Publica en tu perfil solo lo que suena en el navegador de Zero; nunca el audio de otros programas.")
        self.discord_link = ttk.Button(body, text="Vincular Discord…", command=self._link_discord)
        self.discord_link.pack(anchor="w")
        self.channels_button = ttk.Button(body, text="Canales de voz…", command=self._open_channels)
        self.channels_button.pack(anchor="w", pady=(6, 0))
        if self._open_channels is None:
            self.channels_button.state(["disabled"])
        self.discord_presence = tk.BooleanVar(value=discord_presence())
        ttk.Checkbutton(
            body, text="Mostrar en Discord lo que suena en el navegador de Zero",
            variable=self.discord_presence, command=self._toggle_discord_presence,
        ).pack(anchor="w", pady=(8, 0))

        body = self._section(panel, "Actualizaciones",
                             "Comprueba si hay una versión nueva de Zero.")
        self.update_summary = tk.StringVar(value="Se comprueba al pulsar el botón.")
        ttk.Label(body, textvariable=self.update_summary, wraplength=475, justify="left").pack(anchor="w")
        updates_row = ttk.Frame(body)
        updates_row.pack(anchor="w", pady=(8, 0))
        self.update_button = ttk.Button(updates_row, text="Buscar actualización", command=self._check_updates)
        self.update_button.pack(side="left")
        self.update_apply_button = ttk.Button(updates_row, text="Actualizar ahora", state="disabled",
                                              command=self._apply_update)
        self.update_apply_button.pack(side="left", padx=(6, 0))

    def _build_player_tab(self, panel):
        from tkinter import ttk

        from core.app_settings import mini_player, mini_player_audio_gain, mini_player_fps
        from core.app_settings import mini_player_monitors, mini_player_opacity
        from core.app_settings import mini_player_pattern, mini_player_reactive
        from core.app_settings import mini_player_icons
        from core.app_settings import mini_player_speed, mini_player_width, save_settings
        from core.app_settings import mini_player_text_scale, mini_player_text_speed
        from core.app_settings import mini_player_pip_scale, mini_player_rounded
        from core.app_settings import mini_player_over_fullscreen
        from core.ui_layout import monitor_rects

        columns = ttk.Frame(panel)
        columns.pack(fill="both", expand=True, anchor="w")
        left = ttk.Frame(columns)
        right = ttk.Frame(columns)
        left.pack(side="left", fill="both", expand=True, padx=(0, 14))
        right.pack(side="left", fill="both", expand=True)
        # Las dos columnas se reparten el ancho: los textos se ajustan a cada una.
        self._player_columns = columns

        body = self._section(left, "Mini reproductor",
                             "Barra pegada a la barra de tareas y ventana flotante con los controles "
                             "de YouTube Music.", first=True)
        self.mini_player = tk.BooleanVar(value=mini_player())
        ttk.Checkbutton(body, text="Mostrar la barra y la ventana PiP",
                        variable=self.mini_player, command=self._toggle_mini_player).pack(anchor="w")

        monitors = monitor_rects()
        self._monitor_titles = [self._monitor_title(index) for index in range(len(monitors))]
        chosen = mini_player_monitors()
        self._monitor_boxes = {}
        ttk.Label(body, text="Monitores (una barra en cada uno)").pack(anchor="w", pady=(10, 2))
        for index, info in enumerate(monitors):
            name = self._monitor_title(index) + (" · principal" if info["primary"] else "")
            box = tk.BooleanVar(value=index in chosen)
            ttk.Checkbutton(body, text=name, variable=box,
                            command=self._save_player_monitors).pack(anchor="w")
            self._monitor_boxes[index] = box

        edit_row = ttk.Frame(body)
        edit_row.pack(fill="x", anchor="w", pady=(10, 0))
        ttk.Label(edit_row, text="Editar", width=13).pack(side="left")
        self.player_monitor = tk.StringVar(value=self._monitor_titles[0])
        monitor_combo = ttk.Combobox(edit_row, textvariable=self.player_monitor,
                                     state="readonly", width=18, values=self._monitor_titles)
        monitor_combo.pack(side="left")
        monitor_combo.bind("<<ComboboxSelected>>", lambda _event: self._on_monitor_changed())
        if len(self._monitor_titles) == 1:
            monitor_combo.configure(state="disabled")

        body = self._section(left, "Fondo",
                             "Cada monitor puede tener su diseño; se pinta con los colores de la "
                             "carátula y se genera al cambiar de canción.")
        pattern_row = ttk.Frame(body)
        pattern_row.pack(fill="x", anchor="w")
        ttk.Label(pattern_row, text="Patrón", width=13).pack(side="left")
        self.player_pattern = tk.StringVar(value=_PATTERN_TITLES[mini_player_pattern(0)])
        pattern = ttk.Combobox(pattern_row, textvariable=self.player_pattern, state="readonly",
                               width=16, values=[_PATTERN_TITLES[key] for key in _PATTERN_KEYS])
        pattern.pack(side="left")
        pattern.bind("<<ComboboxSelected>>", lambda _event: self._on_pattern_change())
        ttk.Button(pattern_row, text="Aplicar", command=self._on_pattern_change).pack(
            side="left", padx=(6, 0))
        ttk.Button(pattern_row, text="Galería…", command=self._open_pattern_gallery).pack(
            side="left", padx=(4, 0))

        fps_row = ttk.Frame(body)
        fps_row.pack(fill="x", anchor="w", pady=(6, 0))
        ttk.Label(fps_row, text="Animación", width=13).pack(side="left")
        self.player_fps = tk.StringVar(value=_FPS_TITLES[mini_player_fps()])
        fps = ttk.Combobox(fps_row, textvariable=self.player_fps, state="readonly", width=16,
                           values=[_FPS_TITLES[key] for key in _FPS_KEYS])
        fps.pack(side="left")
        fps.bind("<<ComboboxSelected>>", lambda _event: self._save_player_backdrop())

        speed_row = ttk.Frame(body)
        speed_row.pack(fill="x", anchor="w", pady=(6, 0))
        ttk.Label(speed_row, text="Velocidad", width=13).pack(side="left")
        self.player_speed = tk.DoubleVar(master=panel, value=mini_player_speed())
        ttk.Scale(speed_row, from_=0.01, to=0.2, value=self.player_speed.get(),
                  style="Zero.Horizontal.TScale",
                  command=lambda value: self.player_speed.set(round(float(value), 2))).pack(
            side="left", fill="x", expand=True,
        )
        ttk.Label(speed_row, textvariable=self.player_speed, width=5, anchor="e").pack(side="left")
        ttk.Label(speed_row, text="x").pack(side="left")
        ttk.Button(body, text="Guardar velocidad", command=self._save_player_speed).pack(
            anchor="w", pady=(6, 0))

        text_row = ttk.Frame(body)
        text_row.pack(fill="x", anchor="w", pady=(10, 0))
        ttk.Label(text_row, text="Texto", width=13).pack(side="left")
        text_body = ttk.Frame(text_row)
        text_body.pack(side="left", fill="x", expand=True)
        speed_line = ttk.Frame(text_body)
        speed_line.pack(fill="x")
        ttk.Label(speed_line, text="Velocidad", width=9).pack(side="left")
        self.text_speed = tk.IntVar(master=panel, value=mini_player_text_speed())
        ttk.Scale(speed_line, from_=25, to=200, value=self.text_speed.get(),
                  style="Zero.Horizontal.TScale",
                  command=lambda value: self.text_speed.set(int(round(float(value))))).pack(
            side="left", fill="x", expand=True)
        ttk.Label(speed_line, textvariable=self.text_speed, width=4, anchor="e").pack(side="left")
        ttk.Label(speed_line, text="%").pack(side="left")
        size_line = ttk.Frame(text_body)
        size_line.pack(fill="x", pady=(4, 0))
        ttk.Label(size_line, text="Tamaño", width=9).pack(side="left")
        self.text_scale = tk.IntVar(master=panel, value=mini_player_text_scale())
        ttk.Scale(size_line, from_=60, to=180, value=self.text_scale.get(),
                  style="Zero.Horizontal.TScale",
                  command=lambda value: self.text_scale.set(int(round(float(value))))).pack(
            side="left", fill="x", expand=True)
        ttk.Label(size_line, textvariable=self.text_scale, width=4, anchor="e").pack(side="left")
        ttk.Label(size_line, text="%").pack(side="left")
        ttk.Button(body, text="Guardar texto", command=self._save_player_text).pack(
            anchor="w", pady=(6, 0))

        # El título va en su propia línea: con la columna de texto se recortaba
        # («Vista previa · 0,2» cuando el factor tiene decimales).
        preview_row = ttk.Frame(body)
        preview_row.pack(fill="x", anchor="w", pady=(10, 0))
        self._preview_caption = tk.StringVar(value="Vista previa")
        ttk.Label(preview_row, textvariable=self._preview_caption).pack(anchor="w")
        # Sin canto: la muestra se ve como una pieza del reproductor.
        self.preview = tk.Canvas(preview_row, width=PREVIEW_WIDTH, height=PREVIEW_HEIGHT,
                                 bg=PANEL, highlightthickness=0, bd=0)
        self.preview.pack(anchor="w", pady=(4, 0))
        self._preview_item = self.preview.create_image(0, 0, anchor="nw")
        self._preview_scene = None
        self._preview_ready = False
        self._preview_phase = 0.0
        self._preview_stamp = None
        self._preview_job = None
        self._preview_queue = queue.Queue()
        self._preview_photo = None
        self._preview_mask = None
        self._refresh_preview()
        self._preview_tick()

        body = self._section(right, "Tamaño",
                             "Ancho de la barra del monitor que estás editando. "
                             "«Redondear» cambia los degradados laterales por "
                             "esquinas redondeadas.", first=True)
        width_row = ttk.Frame(body)
        width_row.pack(fill="x", anchor="w")
        self.player_width = tk.IntVar(master=panel, value=mini_player_width(0))
        ttk.Scale(width_row, from_=420, to=1100, value=self.player_width.get(),
                  style="Zero.Horizontal.TScale",
                  command=lambda value: self.player_width.set(int(round(float(value) / 10) * 10))).pack(
            side="left", fill="x", expand=True,
        )
        ttk.Label(width_row, textvariable=self.player_width, width=5, anchor="e").pack(side="left")
        ttk.Label(width_row, text="px").pack(side="left")
        ttk.Button(body, text="Guardar ancho", command=self._save_player_width).pack(
            anchor="w", pady=(8, 0))

        # Posición horizontal: cuánto se separa del borde del monitor.
        x_row = ttk.Frame(body)
        x_row.pack(fill="x", anchor="w", pady=(10, 0))
        ttk.Label(x_row, text="Posición X", width=13).pack(side="left")
        self.player_x = tk.IntVar(master=panel, value=self._player_x_value())
        ttk.Scale(x_row, from_=0, to=1800, value=self.player_x.get(),
                  style="Zero.Horizontal.TScale",
                  command=lambda value: self.player_x.set(int(round(float(value)) / 2) * 2)).pack(
            side="left", fill="x", expand=True)
        ttk.Label(x_row, textvariable=self.player_x, width=5, anchor="e").pack(side="left")
        ttk.Label(x_row, text="px").pack(side="left")
        x_buttons = ttk.Frame(body)
        x_buttons.pack(fill="x", anchor="w", pady=(6, 0))
        ttk.Button(x_buttons, text="Guardar posición",
                   command=self._save_player_x).pack(side="left")
        ttk.Button(x_buttons, text="Automática",
                   command=self._reset_player_x).pack(side="left", padx=(6, 0))

        pip_row = ttk.Frame(body)
        pip_row.pack(fill="x", anchor="w", pady=(10, 0))
        ttk.Label(pip_row, text="Ventana PiP", width=13).pack(side="left")
        self.pip_scale = tk.IntVar(master=panel, value=mini_player_pip_scale())
        ttk.Scale(pip_row, from_=60, to=160, value=self.pip_scale.get(),
                  style="Zero.Horizontal.TScale",
                  command=lambda value: self.pip_scale.set(int(round(float(value))))).pack(
            side="left", fill="x", expand=True)
        ttk.Label(pip_row, textvariable=self.pip_scale, width=4, anchor="e").pack(side="left")
        ttk.Label(pip_row, text="%").pack(side="left")
        ttk.Button(body, text="Guardar tamaño del PiP", command=self._save_pip_scale).pack(
            anchor="w", pady=(6, 0))

        # Forma de la barra: esquinas redondeadas en vez de degradados laterales.
        self.pip_rounded = tk.BooleanVar(master=panel, value=mini_player_rounded())
        ttk.Checkbutton(body, text="Redondear la barra", variable=self.pip_rounded,
                        command=self._save_player_rounded).pack(anchor="w", pady=(8, 0))
        self.player_over_fullscreen = tk.BooleanVar(
            master=panel, value=mini_player_over_fullscreen())
        ttk.Checkbutton(body, text="Mostrar la barra sobre apps a pantalla completa",
                        variable=self.player_over_fullscreen,
                        command=self._save_player_over_fullscreen).pack(anchor="w", pady=(4, 0))
        ttk.Label(body, text="Fullscreen exclusivo: usa ventana sin bordes (p. ej. RE6).").pack(
            anchor="w", pady=(2, 0))

        body = self._section(right, "Símbolos",
                             "Juego de iconos de la barra y de la PiP; se cambia al "
                             "instante.")
        icons_row = ttk.Frame(body)
        icons_row.pack(fill="x", anchor="w")
        ttk.Label(icons_row, text="Estilo", width=13).pack(side="left")
        self.player_icons = tk.StringVar(
            value=_ICON_THEME_TITLES[mini_player_icons()])
        icons_box = ttk.Combobox(icons_row, textvariable=self.player_icons, state="readonly",
                                 width=18, values=[_ICON_THEME_TITLES[key]
                                                  for key in _ICON_THEME_KEYS])
        icons_box.pack(side="left")
        icons_box.bind("<<ComboboxSelected>>", lambda _event: self._save_player_icons())

        body = self._section(right, "Sonido",
                             "El fondo acelera con el volumen y la tarjeta respira con la música.")
        self.player_reactive = tk.BooleanVar(value=mini_player_reactive())
        ttk.Checkbutton(body, text="Reaccionar al sonido",
                        variable=self.player_reactive,
                        command=self._save_player_reactive).pack(anchor="w")

        gain_row = ttk.Frame(body)
        gain_row.pack(fill="x", anchor="w", pady=(6, 0))
        ttk.Label(gain_row, text="Sensibilidad", width=13).pack(side="left")
        self.player_gain = tk.DoubleVar(master=panel, value=mini_player_audio_gain())
        ttk.Scale(gain_row, from_=0.2, to=1.0, value=self.player_gain.get(),
                  style="Zero.Horizontal.TScale",
                  command=lambda value: self.player_gain.set(round(float(value), 1))).pack(
            side="left", fill="x", expand=True,
        )
        ttk.Label(gain_row, textvariable=self.player_gain, width=5, anchor="e").pack(side="left")
        ttk.Button(body, text="Guardar sensibilidad", command=self._save_player_gain).pack(
            anchor="w", pady=(6, 0))

        self.player_hint = tk.StringVar(value=_player_hint(mini_player_fps()))
        ttk.Label(body, textvariable=self.player_hint, wraplength=380, justify="left").pack(
            anchor="w", pady=(6, 0),
        )

        body = self._section(right, "Transparencia",
                             "Cuanto más baja, más se ve la barra de tareas detrás de la tarjeta.")
        opacity_row = ttk.Frame(body)
        opacity_row.pack(fill="x", anchor="w")
        percent = tk.IntVar(master=panel, value=mini_player_opacity())
        ttk.Scale(opacity_row, from_=40, to=100, value=percent.get(),
                  style="Zero.Horizontal.TScale",
                  command=lambda value: percent.set(round(float(value)))).pack(
            side="left", fill="x", expand=True,
        )
        ttk.Label(opacity_row, textvariable=percent, width=4, anchor="e").pack(side="left")
        ttk.Label(opacity_row, text="%").pack(side="left")

        def save_opacity():
            try:
                save_settings({"mini_player_opacity": percent.get()})
            except OSError as exc:
                self.status.set(str(exc))
                return
            self.status.set("Transparencia del mini reproductor guardada.")

        ttk.Button(body, text="Guardar transparencia", command=save_opacity).pack(
            anchor="w", pady=(8, 0))

    def _toggle_mini_player(self):
        from core.app_settings import save_settings

        wanted = bool(self.mini_player.get())
        try:
            save_settings({"mini_player": wanted})
        except OSError as exc:
            self.mini_player.set(not wanted)
            self.status.set(f"No pude guardar: {exc}")
            return
        if self._on_mini_player is not None:
            self._on_mini_player(wanted)
        self.status.set("Mini reproductor activado." if wanted else "Mini reproductor desactivado.")

    def sync_mini_player(self, value):
        variable = self.__dict__.get("mini_player")
        if variable is not None:
            variable.set(bool(value))

    def _save_player_reactive(self):
        from core.app_settings import save_settings

        wanted = bool(self.player_reactive.get())
        try:
            save_settings({"mini_player_reactive": wanted})
        except OSError as exc:
            self.status.set(str(exc))
            return
        self.player_hint.set(_player_hint(_FPS_KEYS_BY_TITLE.get(self.player_fps.get(), 30)))
        self.status.set("El fondo reaccionará al sonido." if wanted
                        else "El fondo ya no reacciona al sonido.")

    def _save_player_gain(self):
        from core.app_settings import save_settings

        try:
            save_settings({"mini_player_audio_gain": round(float(self.player_gain.get()), 1)})
        except (OSError, ValueError) as exc:
            self.status.set(str(exc))
            return
        self.status.set(f"Sensibilidad del sonido en {self.player_gain.get():.1f}.")

    def _save_player_backdrop(self):
        from core.app_settings import save_settings

        pattern = _PATTERN_KEYS_BY_TITLE.get(self.player_pattern.get(), "particulas")
        fps = _FPS_KEYS_BY_TITLE.get(self.player_fps.get(), 0)
        try:
            save_settings({"mini_player_patterns": {str(self._edit_monitor): pattern},
                           "mini_player_fps": fps})
        except OSError as exc:
            self.status.set(str(exc))
            return
        self.player_hint.set(_player_hint(fps))
        self.status.set(f"Fondo del monitor {self._edit_monitor + 1} guardado.")

    def _on_pattern_change(self):
        self._save_player_backdrop()
        self._refresh_preview()

    def _open_pattern_gallery(self):
        """Galería con vista previa de todos los efectos del monitor que se edita."""
        from core.app_settings import mini_player_pattern
        from core.pattern_gallery import PatternGallery

        gallery = getattr(self, "_pattern_gallery", None)
        if gallery is None or gallery.window is None or not gallery.window.winfo_exists():
            gallery = self._pattern_gallery = PatternGallery(
                self.window, current=mini_player_pattern(self._edit_monitor),
                on_pick=self._pick_gallery_pattern,
            )
        gallery.current = mini_player_pattern(self._edit_monitor)
        gallery.open()

    def _pick_gallery_pattern(self, key):
        self.player_pattern.set(_PATTERN_TITLES.get(key, self.player_pattern.get()))
        self._on_pattern_change()

    def _save_player_icons(self):
        from core.app_settings import save_settings

        theme = _ICON_THEME_BY_TITLE.get(self.player_icons.get(), "fluent")
        try:
            save_settings({"mini_player_icons": theme})
        except OSError as exc:
            self.status.set(str(exc))
            return
        self.status.set(f"Símbolos «{_ICON_THEME_TITLES[theme]}» guardados.")

    def _save_player_width(self):
        from core.app_settings import save_settings

        try:
            save_settings({"mini_player_widths": {
                str(self._edit_monitor): int(self.player_width.get())}})
        except OSError as exc:
            self.status.set(str(exc))
            return
        self.status.set(f"Ancho del monitor {self._edit_monitor + 1} "
                        f"en {self.player_width.get()} px.")

    def _monitor_title(self, index):
        return f"Monitor {index + 1}"

    def _on_monitor_changed(self):
        from core.app_settings import mini_player_pattern, mini_player_width

        title = self.player_monitor.get()
        for index in range(len(self._monitor_titles)):
            if self._monitor_titles[index] == title:
                self._edit_monitor = index
                break
        self.player_pattern.set(_PATTERN_TITLES[mini_player_pattern(self._edit_monitor)])
        self.player_width.set(mini_player_width(self._edit_monitor))
        self._refresh_preview()

    def _save_player_monitors(self):
        from core.app_settings import save_settings

        chosen = sorted(index for index, box in self._monitor_boxes.items() if box.get())
        if not chosen:
            self._monitor_boxes[0].set(True)
            chosen = [0]
        try:
            save_settings({"mini_player_monitors": chosen})
        except OSError as exc:
            self.status.set(str(exc))
            return
        if self._on_mini_monitors is not None:
            self._on_mini_monitors()
        names = ", ".join(self._monitor_title(index) for index in chosen)
        self.status.set(f"Mini reproductor en: {names}.")

    def _save_player_speed(self):
        from core.app_settings import save_settings

        speed = round(float(self.player_speed.get()), 2)
        try:
            save_settings({"mini_player_speed": speed})
        except (OSError, ValueError) as exc:
            self.status.set(str(exc))
            return
        self.status.set(f"Velocidad del fondo en ×{speed:g}.")

    def _save_player_text(self):
        from core.app_settings import save_settings

        try:
            save_settings({"mini_player_text_speed": int(self.text_speed.get()),
                           "mini_player_text_scale": int(self.text_scale.get())})
        except (OSError, ValueError) as exc:
            self.status.set(str(exc))
            return
        self.status.set(f"Texto al {self.text_speed.get()} % de velocidad y "
                        f"{self.text_scale.get()} % de tamaño.")

    def _save_pip_scale(self):
        from core.app_settings import save_settings

        try:
            save_settings({"mini_player_pip_scale": int(self.pip_scale.get())})
        except (OSError, ValueError) as exc:
            self.status.set(str(exc))
            return
        self.status.set(f"Ventana PiP al {self.pip_scale.get()} %.")

    def _save_player_rounded(self):
        from core.app_settings import save_settings

        wanted = bool(self.pip_rounded.get())
        try:
            save_settings({"mini_player_rounded": wanted})
        except OSError as exc:
            self.status.set(str(exc))
            return
        self.status.set("Barra con esquinas redondeadas." if wanted
                        else "Barra con los degradados de siempre.")

    def _save_player_over_fullscreen(self):
        from core.app_settings import save_settings

        wanted = bool(self.player_over_fullscreen.get())
        try:
            save_settings({"mini_player_over_fullscreen": wanted})
        except OSError as exc:
            self.status.set(str(exc))
            return
        self.status.set("La barra se mantendrá sobre apps a pantalla completa." if wanted
                        else "La barra se ocultará con apps a pantalla completa.")

    def _player_x_value(self):
        """Valor del deslizador: el guardado o el automático de un monitor normal."""
        from core.app_settings import mini_player_x

        saved = mini_player_x()
        return saved if saved >= 0 else 96

    def _save_player_x(self):
        from core.app_settings import save_settings

        try:
            save_settings({"mini_player_x": int(self.player_x.get())})
        except (OSError, ValueError) as exc:
            self.status.set(str(exc))
            return
        self.status.set(f"Barra a {self.player_x.get()} px del borde del monitor.")

    def _reset_player_x(self):
        from core.app_settings import save_settings

        try:
            save_settings({"mini_player_x": -1})
        except OSError as exc:
            self.status.set(str(exc))
            return
        self.player_x.set(self._player_x_value())
        self.status.set("Posición automática: la barra deja sitio a su degradado.")

    # ------------------------------------------------------- vista previa ---
    def _preview_speed(self):
        try:
            speed = max(0.01, min(0.2, float(self.player_speed.get())))
        except (tk.TclError, ValueError):
            speed = 1.0
        caption = getattr(self, "_preview_caption", None)
        if caption is not None:
            try:
                caption.set(f"Vista previa · {speed:g}×")
            except tk.TclError:
                pass
        return speed

    def _refresh_preview(self):
        """Prepara la misma escena que dibuja la barra, para la prueba."""
        from core import album_backdrop

        pattern = _PATTERN_KEYS_BY_TITLE.get(self.player_pattern.get(), "aurora")
        stamp = (pattern, PREVIEW_WIDTH, PREVIEW_HEIGHT)
        if stamp == self._preview_stamp:
            return
        self._preview_stamp = stamp
        self._preview_pattern = pattern
        self._preview_ready = False
        self._preview_scene = None

        def work():
            scene = album_backdrop.scene(_PREVIEW_PALETTE, (PREVIEW_WIDTH, PREVIEW_HEIGHT),
                                         pattern, 0.0, False)
            self._preview_queue.put((stamp, scene))

        threading.Thread(target=work, daemon=True, name="zero-preview").start()

    def _preview_image(self, phase):
        """Fotograma de la escena real; si el patrón es degradado, se pinta igual."""
        from core import album_backdrop

        try:
            if self._preview_scene is not None:
                return self._preview_scene.frame(phase)
            return album_backdrop.frame_image(
                _PREVIEW_PALETTE, (PREVIEW_WIDTH, PREVIEW_HEIGHT), phase,
                getattr(self, "_preview_pattern", "aurora"), (28, 28, 28))
        except Exception:
            return None

    def _stop_preview(self):
        job, self._preview_job = getattr(self, "_preview_job", None), None
        if job is None:
            return
        try:
            self.window.after_cancel(job)
        except tk.TclError:
            pass

    def _render_preview(self, frame):
        """Redondea la muestra: se ve como una pieza del reproductor, sin canto."""
        from PIL import Image, ImageDraw

        width, height = frame.size
        radius = max(3, height // 4)
        if self._preview_mask is None or self._preview_mask.size != (width, height):
            mask = Image.new("L", (width, height), 0)
            ImageDraw.Draw(mask).rounded_rectangle(
                (0, 0, width - 1, height - 1), radius=radius, fill=255)
            self._preview_mask = mask
            self._preview_photo = None
        text = str(PANEL).lstrip("#")
        background = tuple(int(text[index:index + 2], 16) for index in (0, 2, 4))
        card = Image.new("RGB", (width, height), background)
        card.paste(frame.convert("RGB"), (0, 0), self._preview_mask)
        return card

    def _paint_preview(self, image):
        from PIL import ImageTk

        if self._preview_photo is None:
            self._preview_photo = ImageTk.PhotoImage(image, master=self.preview)
            self.preview.itemconfigure(self._preview_item, image=self._preview_photo)
        else:
            self._preview_photo.paste(image)

    def _preview_tick(self):
        # Si ya había un turno pendiente (llamada manual o doble planificación),
        # se cancela para no dejar temporizadores huérfanos.
        self._stop_preview()
        try:
            if not self.window.winfo_exists():
                return
            stamp, scene = None, None
            while True:
                try:
                    stamp, scene = self._preview_queue.get_nowait()
                except queue.Empty:
                    break
            if stamp == self._preview_stamp:
                self._preview_scene = scene
                self._preview_phase = 0.0
                self._preview_photo = None
                self._preview_ready = True
            if not self._preview_ready:
                self._preview_job = self.window.after(PREVIEW_MS, self._preview_tick)
                return
            speed = self._preview_speed()
            interval = PREVIEW_FRAME_MS
            self._preview_phase = (self._preview_phase + speed * interval / 1000.0) % 1.0
            frame = self._preview_image(self._preview_phase)
            if frame is not None:
                self._paint_preview(self._render_preview(frame))
            self._preview_job = self.window.after(interval, self._preview_tick)
        except tk.TclError:
            return

    def _build_data_tab(self, panel):
        from tkinter import ttk

        from core.app_settings import chat_history_enabled

        body = self._section(panel, "Copia de seguridad",
                             "Exporta perfiles de color, frases, calibración de voz, secuencias TAS y "
                             "perfiles por app en un único archivo para restaurarlos aquí o en otro equipo.",
                             first=True)
        backup_row = ttk.Frame(body)
        backup_row.pack(anchor="w")
        ttk.Button(backup_row, text="Exportar ajustes…",
                   command=self._export_settings).pack(side="left")
        ttk.Button(backup_row, text="Importar ajustes…",
                   command=self._import_settings).pack(side="left", padx=(6, 0))

        body = self._section(panel, "Conversaciones",
                             "Guarda el chat en este equipo para buscarlo después. Al reiniciar Zero, "
                             "el chat reaparece con la conversación anterior.")
        self.chat_history = tk.BooleanVar(value=chat_history_enabled())
        ttk.Checkbutton(
            body, text="Guardar el chat para poder buscarlo después",
            variable=self.chat_history, command=self._toggle_chat_history,
        ).pack(anchor="w")
        history_row = ttk.Frame(body)
        history_row.pack(anchor="w", pady=(8, 0))
        ttk.Button(history_row, text="Ver historial…", command=self._open_chat_history).pack(side="left")
        ttk.Button(history_row, text="Borrar historial",
                   command=self._clear_chat_history).pack(side="left", padx=(6, 0))

        body = self._section(panel, "Actividad",
                             "Resumen de los últimos 30 días: órdenes, aciertos, latencia y las que "
                             "más fallan.")
        self.activity_summary = tk.StringVar(value="Se calcula al abrir esta pestaña.")
        ttk.Label(body, textvariable=self.activity_summary, wraplength=475, justify="left").pack(anchor="w")
        activity_row = ttk.Frame(body)
        activity_row.pack(anchor="w", pady=(8, 0))
        ttk.Button(activity_row, text="Actualizar resumen", command=self._load_activity).pack(side="left")
        ttk.Button(activity_row, text="Borrar métricas",
                   command=self._clear_activity).pack(side="left", padx=(6, 0))

    def _watch_autostart(self, result):
        def poll():
            try:
                if not self.window.winfo_exists():
                    return
                installed, message = result.get_nowait()
            except queue.Empty:
                try:
                    self.window.after(150, poll)
                except tk.TclError:
                    pass
                return
            except tk.TclError:
                return
            self.autostart.set(installed)
            self.autostart_hint.set(message)

        try:
            self.window.after(150, poll)
        except tk.TclError:
            pass

    def _load_autostart(self):
        from tools import autostart

        result = queue.SimpleQueue()

        def worker():
            try:
                info = autostart.status()
            except Exception:
                result.put((False, "No pude comprobar el inicio con Windows."))
                return
            if not info["installed"]:
                result.put((False, "Zero no se inicia con Windows."))
            elif info["current"]:
                result.put((True, "Zero se inicia solo al entrar en Windows."))
            else:
                result.put((True, "El inicio apunta a otro Python o carpeta. Desmarca y vuelve a "
                                  "marcar para repararlo."))

        threading.Thread(target=worker, daemon=True).start()
        self._watch_autostart(result)

    def _toggle_autostart(self):
        wanted = self.autostart.get()
        result = queue.SimpleQueue()

        def worker():
            from tools import autostart

            try:
                if wanted:
                    autostart.install()
                    autostart.create_shortcuts()
                    message = "Zero se iniciará al entrar en Windows."
                else:
                    autostart.remove()
                    autostart.remove_shortcuts()
                    message = "Zero ya no se inicia con Windows."
            except Exception as exc:
                result.put((not wanted, f"No pude cambiar el inicio con Windows: {exc}"))
                return
            result.put((wanted, message))

        self.autostart_hint.set("Aplicando cambio…")
        threading.Thread(target=worker, daemon=True).start()
        self._watch_autostart(result)

    def _toggle_handsfree(self, variable):
        from core.app_settings import save_settings

        wanted = bool(variable.get())
        try:
            save_settings({"handsfree": wanted})
        except OSError as exc:
            self.status.set(f"No pude guardar: {exc}")
            return
        if self._on_handsfree is not None:
            self._on_handsfree(wanted)
        self.status.set(
            "Manos libres activado: Zero seguirá escuchando; di «cancela» para salir." if wanted
            else "Manos libres desactivado: vuelve a hacer falta «Oye Zero»."
        )

    def sync_handsfree(self, value):
        """Refleja el cambio hecho por voz en la casilla de esta pestaña."""
        variable = self.__dict__.get("handsfree")
        if variable is not None:
            variable.set(bool(value))

    def _toggle_discord_presence(self):
        from core.app_settings import save_settings

        wanted = bool(self.discord_presence.get())
        try:
            save_settings({"discord_presence": wanted})
        except OSError as exc:
            self.discord_presence.set(not wanted)
            self.status.set(f"No pude guardar: {exc}")
            return
        if self._on_discord_presence is not None:
            self._on_discord_presence(wanted)
        if not wanted:
            self.status.set("Tarjeta de Discord desactivada.")
            return
        from core.discord_rpc import linked_client_id

        try:
            linked = bool(linked_client_id())
        except Exception:
            linked = False
        self.status.set(
            "Discord mostrará lo que escuchas mientras Zero esté abierto." if linked
            else "Ajuste guardado. Vincula tu aplicación de Discord para que aparezca la tarjeta."
        )

    def _poll_result(self, result, apply):
        """Espera en la interfaz el resultado de un hilo sin bloquear Tk."""
        def poll():
            try:
                if not self.window.winfo_exists():
                    return
                value = result.get_nowait()
            except queue.Empty:
                try:
                    self.window.after(120, poll)
                except tk.TclError:
                    pass
                return
            except tk.TclError:
                return
            try:
                apply(value)
            except tk.TclError:
                pass

        try:
            self.window.after(120, poll)
        except tk.TclError:
            pass

    def _toggle_chat_history(self):
        from core import chat_history
        from core.app_settings import save_settings

        wanted = self.chat_history.get()
        save_settings({"chat_history": wanted})
        if wanted:
            self.status.set(f"Se guardarán las conversaciones ({chat_history.count()} en el historial).")
        else:
            self.status.set("Zero ya no guarda las conversaciones nuevas.")

    def _open_chat_history(self):
        ChatHistoryWindow(self.window)

    def _clear_chat_history(self):
        from tkinter import messagebox

        from core import chat_history

        if not messagebox.askyesno("Borrar historial", "¿Eliminar todas las conversaciones guardadas?",
                                   parent=self.window):
            return
        chat_history.clear()
        self.status.set("Historial de conversaciones borrado.")

    def _load_activity(self):
        from core import usage_stats

        result = queue.SimpleQueue()

        def worker():
            try:
                result.put(usage_stats.describe(usage_stats.summary()))
            except Exception:
                result.put("No pude leer las métricas.")

        self.activity_summary.set("Calculando…")
        threading.Thread(target=worker, daemon=True).start()
        self._poll_result(result, self.activity_summary.set)

    def _clear_activity(self):
        from core import usage_stats

        usage_stats.clear()
        self.activity_summary.set("Métricas borradas.")
        self.status.set("Métricas de uso borradas.")

    def _check_updates(self):
        from core import update_check

        result = queue.SimpleQueue()

        def worker():
            result.put(update_check.check())

        self.update_summary.set("Buscando cambios en el repositorio…")
        self.update_button.state(["disabled"])
        self.update_apply_button.state(["disabled"])
        threading.Thread(target=worker, daemon=True).start()

        def done(info):
            self.update_button.state(["!disabled"])
            if info["state"] == "nuevos":
                summary = f"{info['behind']} cambios nuevos en {info.get('detail') or 'el remoto'}."
                if info["commits"]:
                    summary += "\n" + "\n".join(f"· {line}" for line in info["commits"][:3])
                if info["dirty"]:
                    summary += "\nTienes cambios sin confirmar: confírmalos antes de actualizar."
                self.update_summary.set(summary)
                self.update_apply_button.state(["!disabled"])
            elif info["state"] == "al-dia":
                summary = f"La copia local está al día con {info.get('detail') or 'el remoto'}."
                if info["ahead"]:
                    summary += f" Tienes {info['ahead']} cambios propios sin publicar."
                self.update_summary.set(summary)
            elif info["state"] == "sin-git":
                self.update_summary.set("Esta carpeta no es un repositorio git.")
            else:
                self.update_summary.set(f"No pude comprobar: {info['detail']}")

        self._poll_result(result, done)

    def _apply_update(self):
        from tkinter import messagebox

        from core import update_check

        result = queue.SimpleQueue()

        def worker():
            result.put(update_check.apply())

        self.update_summary.set("Actualizando…")
        self.update_apply_button.state(["disabled"])
        threading.Thread(target=worker, daemon=True).start()

        def done(payload):
            ok, message = payload
            self.update_summary.set(message if ok else f"No actualicé: {message}")
            if ok and self._on_restart is not None:
                if messagebox.askyesno("Actualizado", "¿Reiniciar Zero ahora para aplicar los cambios?",
                                       parent=self.window):
                    self._on_restart()

        self._poll_result(result, done)

    def _build_calibration_tab(self, panel):
        from tkinter import ttk

        from core.app_settings import handsfree as handsfree_enabled
        from core.voice_settings import read_settings

        ttk.Label(panel, text="Perfiles acústicos", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        ttk.Label(
            panel, text="Graba la activación de Zero y las frases de tus acciones. "
            "Puedes probarlas sin ejecutarlas.",
            wraplength=475, justify="left",
        ).pack(anchor="w", pady=(5, 10))
        if self._open_calibration is not None:
            self.calibration_button = ttk.Button(
                panel, text="Abrir calibración…", command=self._open_calibration,
            )
            self.calibration_button.pack(anchor="w")
        self.acoustic_only = tk.BooleanVar(value=read_settings()["acoustic_only"])
        ttk.Checkbutton(
            panel, text="Usar solo reconocimiento acústico para las órdenes",
            variable=self.acoustic_only, command=self._toggle_acoustic_only,
        ).pack(anchor="w", pady=(16, 4))
        ttk.Label(
            panel, text="«Oye Zero» se comprueba siempre con el patrón acústico y una transcripción. "
            "Para las órdenes, puedes permitir que Moonshine interprete las frases sin coincidencia acústica.",
            wraplength=475, justify="left",
        ).pack(anchor="w")
        self._build_wake_monitor_picker(panel)
        if self._on_push_to_talk is not None:
            self._build_push_to_talk(panel, self._on_push_to_talk)
        handsfree = tk.BooleanVar(value=handsfree_enabled())
        self.handsfree = handsfree
        ttk.Checkbutton(
            panel, text="Manos libres: escuchar sin repetir «Oye Zero»",
            variable=handsfree, command=lambda: self._toggle_handsfree(handsfree),
        ).pack(anchor="w", pady=(12, 2))
        ttk.Label(
            panel, text="Tras la primera activación, Zero sigue escuchando y cierra el cuadro al "
            "quedarse en silencio. Di «cancela» o cierra el cuadro para salir del modo.",
            wraplength=475, justify="left",
        ).pack(anchor="w")
        ttk.Separator(panel).pack(fill="x", pady=(14, 10))
        ttk.Label(panel, text="Importar calibración", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(
            panel, text="Restaura las muestras y perfiles acústicos desde una copia de ajustes.",
            wraplength=475, justify="left",
        ).pack(anchor="w", pady=(4, 6))
        ttk.Button(
            panel, text="Importar calibración de voz…",
            command=lambda: self._import_settings(
                {"calibration"}, title="Importar calibración de voz",
            ),
        ).pack(anchor="w")

    def _export_settings(self):
        from datetime import datetime
        from tkinter import filedialog

        from core import settings_bundle

        path = filedialog.asksaveasfilename(
            parent=self.window, title="Exportar ajustes de Zero",
            initialfile=f"Zero-ajustes-{datetime.now():%Y%m%d}.zip",
            defaultextension=".zip", filetypes=[("Copia de ajustes", "*.zip")],
        )
        if not path:
            return
        try:
            manifest = settings_bundle.export_bundle(path)
        except (OSError, settings_bundle.BundleError) as exc:
            self.status.set(f"No pude exportar los ajustes: {exc}")
            return
        self.status.set(f"Exportados {len(manifest['files'])} archivos de ajustes a {Path(path).name}.")

    def _import_settings(self, sections=None, *, title="Importar ajustes de Zero"):
        from tkinter import filedialog, messagebox

        from core import settings_bundle

        path = filedialog.askopenfilename(
            parent=self.window, title=title, filetypes=[("Copia de ajustes", "*.zip")],
        )
        if not path:
            return
        detail = ("todos los ajustes de Zero" if sections is None else
                  ", ".join(settings_bundle.SECTION_LABELS[name] for name in sorted(sections)))
        if not messagebox.askyesno(
            title,
            f"Se reemplazarán {detail} de este equipo.\n\n"
            "Antes se guarda una copia de los actuales en la carpeta backups.\n\n¿Continuar?",
            parent=self.window,
        ):
            return
        try:
            result = settings_bundle.import_bundle(path, sections=sections)
        except (OSError, settings_bundle.BundleError) as exc:
            self.status.set(f"No pude importar los ajustes: {exc}")
            return
        self.status.set(
            f"Importados {len(result['imported'])} archivos. Reinicia Zero para aplicarlos."
        )
        if self._on_restart is not None and messagebox.askyesno(
            "Ajustes importados", "¿Reiniciar Zero ahora para aplicar los cambios?", parent=self.window,
        ):
            self._on_restart()

    def _build_ui_scale(self, panel):
        from tkinter import ttk

        from core.app_settings import save_settings, ui_scale

        body = self._section(panel, "Escala de la interfaz",
                             "Aumenta textos y controles sin cambiar la resolución de Windows. "
                             "Se aplica al reiniciar Zero.")
        row = ttk.Frame(body)
        row.pack(anchor="w")
        choices = ("100", "110", "125", "140", "150")
        current = str(min(choices, key=lambda value: abs(int(value) - ui_scale())))
        self.ui_scale_choice = tk.StringVar(master=panel, value=current)
        picker = ttk.Combobox(row, state="readonly", width=6, values=choices, textvariable=self.ui_scale_choice)
        picker.pack(side="left")
        ttk.Label(row, text="%").pack(side="left", padx=(4, 10))

        def apply(value):
            try:
                save_settings({"ui_scale": int(value)})
            except (OSError, ValueError) as exc:
                self.status.set(str(exc))
                return
            self.status.set(f"Escala al {value} %. Reinicia Zero para aplicarla.")
            if self._on_restart is not None:
                self._on_restart()

        ttk.Button(row, text="Aplicar y reiniciar", command=lambda: apply(self.ui_scale_choice.get())).pack(
            side="left",
        )

        self.window.deiconify()
        self.window.update()
        apply_panel_opacity(self.window)
        self.window.lift()

    def _build_opacity_tab(self, panel, on_opacity):
        from tkinter import ttk

        from core.app_settings import save_settings

        body = self._section(panel, "Ventanas y desplegables",
                             "Se aplica al chat, al panel de voz, a esta ventana y a los menús.",
                             first=True)
        row = ttk.Frame(body)
        row.pack(fill="x")
        percent = tk.IntVar(master=panel, value=round(window_opacity() * 100))
        ttk.Scale(row, from_=55, to=100, value=percent.get(), style="Zero.Horizontal.TScale",
                  command=lambda value: percent.set(round(float(value)))).pack(side="left", fill="x", expand=True)
        ttk.Label(row, textvariable=percent, width=4, anchor="e").pack(side="left")
        ttk.Label(row, text="%").pack(side="left")

        def save_opacity():
            try:
                save_settings({"window_opacity": percent.get()})
            except OSError as exc:
                self.status.set(str(exc))
                return
            if on_opacity is not None:
                on_opacity()
            else:
                from core.editor_style import refresh_window_opacity
                refresh_window_opacity(self.window)
            if self._hud_editor is not None and self._hud_editor.window.winfo_exists():
                self._hud_editor.refresh_preview()
            if self._hud_demo is not None and self._hud_demo.window.winfo_exists():
                self._hud_demo.refresh_opacity()
            self.status.set("Opacidad guardada.")

        ttk.Button(body, text="Guardar opacidad", command=save_opacity).pack(anchor="w", pady=(8, 0))
        self._build_ui_scale(panel)
        self._build_app_profiles(panel)

    def _build_app_profiles(self, panel):
        from tkinter import ttk

        from core import app_profiles

        body = self._section(panel, "Perfiles por app",
                             "Cuando esa aplicación está en primer plano, Zero ajusta el volumen del "
                             "sistema y puede silenciar sus propios avisos.")
        self.profile_list = tk.Listbox(
            body, height=4, bg=SURFACE, fg=TEXT, selectbackground=SELECT, selectforeground=TEXT,
            highlightthickness=0, borderwidth=0, activestyle="none", font=("Segoe UI", 9),
        )
        self.profile_list.pack(fill="x", pady=(4, 6))
        self.profiles = app_profiles.load()
        self._refresh_profile_list()
        buttons = ttk.Frame(body)
        buttons.pack(anchor="w")
        ttk.Button(buttons, text="Añadir app en primer plano",
                   command=self._add_foreground_profile).pack(side="left")
        ttk.Button(buttons, text="Quitar", command=self._remove_profile).pack(side="left", padx=(6, 0))
        self.profile_hint = tk.StringVar(value="Sin perfiles: Zero no cambia nada.")
        ttk.Label(body, textvariable=self.profile_hint, wraplength=475, justify="left").pack(
            anchor="w", pady=(6, 0),
        )

    def _refresh_profile_list(self):
        self.profile_list.delete(0, "end")
        for profile in self.profiles:
            volume = "volumen sin cambio" if profile["volume"] is None else f"volumen {profile['volume']} %"
            quiet = " · avisos silenciados" if profile["quiet"] else ""
            self.profile_list.insert("end", f"{profile['label']} ({profile['exe']}) · {volume}{quiet}")
        if self.profiles:
            self.profile_hint.set("Se aplica al cambiar de ventana; el volumen se ajusta una sola vez.")

    def _add_foreground_profile(self):
        from tkinter import messagebox, simpledialog

        from core import app_profiles

        exe = app_profiles.foreground_process()
        if not exe:
            self.profile_hint.set("No pude leer la ventana activa: cambia a la app y vuelve a intentarlo.")
            return
        current = app_profiles.read_volume()
        default = "" if current is None else str(current)
        value = simpledialog.askstring(
            "Perfil por app",
            f"Volumen del sistema al usar {exe} (0-100). Vacío = no cambiarlo.",
            initialvalue=default, parent=self.window,
        )
        if value is None:
            return
        text = value.strip()
        volume = None
        if text:
            try:
                volume = max(0, min(100, int(text)))
            except ValueError:
                self.profile_hint.set("El volumen debe ser un número entre 0 y 100.")
                return
        quiet = messagebox.askyesno(
            "Perfil por app", f"¿Silenciar los avisos de Zero mientras {exe} esté en primer plano?",
            parent=self.window,
        )
        profiles = [profile for profile in self.profiles if profile["exe"] != exe]
        profiles.append({"exe": exe, "label": exe.rsplit(".", 1)[0].title(), "volume": volume, "quiet": quiet})
        try:
            app_profiles.save(profiles)
        except OSError as exc:
            self.profile_hint.set(f"No pude guardar el perfil: {exc}")
            return
        self.profiles = app_profiles.load()
        self._refresh_profile_list()
        self.profile_hint.set(f"Perfil de {exe} guardado.")

    def _remove_profile(self):
        selection = self.profile_list.curselection()
        if not selection:
            self.profile_hint.set("Elige un perfil de la lista para quitarlo.")
            return
        from core import app_profiles

        remaining = [profile for index, profile in enumerate(self.profiles) if index != selection[0]]
        try:
            app_profiles.save(remaining)
        except OSError as exc:
            self.profile_hint.set(f"No pude guardar: {exc}")
            return
        self.profiles = app_profiles.load()
        self._refresh_profile_list()
        self.profile_hint.set("Perfil quitado." if self.profiles else "Sin perfiles: Zero no cambia nada.")

    def _build_color_section(self, indicator_panel, interface_panel, controls_panel, on_change):
        from tkinter import colorchooser

        from core.ui_theme import COLOR_FIELDS, COLOR_PRESETS, color_profiles, save_color_profile

        profiles, active = color_profiles()
        selected = tk.StringVar(master=interface_panel, value=active)
        name = tk.StringVar(master=interface_panel)
        values = {key: tk.StringVar(master=interface_panel) for key in COLOR_FIELDS}
        indicator_current = tk.StringVar(master=indicator_panel, value="FIGURE")
        interface_current = tk.StringVar(master=interface_panel, value="BG")
        indicator_text = tk.StringVar(master=indicator_panel)
        interface_text = tk.StringVar(master=interface_panel)
        swatches = {}
        indicator_keys = (
            ("FIGURE", "Figura"), ("FIGURE_ACCENT", "2º"), ("FIGURE_BACKDROP", "Fondo"),
            ("HUD_PANEL", "Panel"), ("HUD_BORDER", "Bordes"), ("HUD_TEXT", "Texto"),
            ("HUD_MUTED", "Texto 2º"), ("HUD_ACCENT", "Acento"), ("HUD_SIGNAL", "Éxito"),
            ("HUD_LISTEN", "Escucha"), ("HUD_WARN", "Aviso"), ("HUD_ERROR", "Error"),
        )
        figure_keys = tuple(key for key, _ in indicator_keys)

        ttk.Label(indicator_panel, text="Colores del indicador",
                  font=("Segoe UI", 10, "bold")).pack(anchor="w")
        indicator_row = ttk.Frame(indicator_panel)
        indicator_row.pack(fill="x", pady=(6, 0))
        indicator_row.columnconfigure(0, weight=1, uniform="indicator")
        indicator_row.columnconfigure(1, weight=1, uniform="indicator")
        for index, (key, label) in enumerate(indicator_keys):
            row, column = divmod(index, 2)
            cell = ttk.Frame(indicator_row)
            cell.grid(row=row, column=column, sticky="w", padx=(0, 12), pady=2)
            swatch = tk.Canvas(cell, width=20, height=20, highlightthickness=2,
                               highlightbackground=BORDER, borderwidth=0, cursor="hand2", takefocus=True)
            swatch.pack(side="left")
            swatch.bind("<Button-1>", lambda _event, target=key: select(indicator_current, target))
            swatch.bind("<Double-Button-1>",
                        lambda _event, target=key: (select(indicator_current, target), choose(target)))
            swatch.bind("<Return>",
                        lambda _event, target=key: (select(indicator_current, target), choose(target)))
            swatches[key] = swatch
            ttk.Label(cell, text=label, font=("Segoe UI", 9)).pack(side="left", padx=(6, 0))
        indicator_chooser = ttk.Frame(indicator_panel)
        indicator_chooser.pack(fill="x", pady=(12, 0))
        ttk.Label(indicator_chooser, textvariable=indicator_text,
                  wraplength=320, justify="left").pack(anchor="w")
        indicator_actions = ttk.Frame(indicator_chooser)
        indicator_actions.pack(anchor="e", pady=(4, 0))
        ttk.Button(indicator_actions, text="Elegir color…",
                   command=lambda: choose(indicator_current.get())).pack(side="left")
        ttk.Button(indicator_actions, text="Reiniciar color",
                   command=lambda: reset(indicator_current.get())).pack(side="left", padx=(6, 0))
        ttk.Label(indicator_panel, text="Solo cambian el indicador de voz. La interfaz y la "
                                        "lista de perfiles están en la pestaña Colores.",
                  wraplength=320, justify="left").pack(anchor="w", pady=(10, 0))

        ttk.Label(interface_panel, text="Colores del perfil",
                  font=("Segoe UI", 10, "bold")).pack(anchor="w")
        picker = ttk.Combobox(interface_panel, state="readonly", values=tuple(profiles),
                              textvariable=selected)
        picker.pack(fill="x", pady=(6, 0))
        ttk.Separator(interface_panel).pack(fill="x", pady=(12, 10))

        ttk.Label(interface_panel, text="Colores de la interfaz",
                  font=("Segoe UI", 9, "bold")).pack(anchor="w")
        strip = ttk.Frame(interface_panel)
        strip.pack(fill="x", pady=(4, 0))
        interface_labels = {
            "BG": "Fondo", "PANEL": "Panel", "SURFACE": "Controles", "BORDER": "Bordes",
            "SELECT": "Selección", "MUTED": "Texto 2º", "ACCENT": "Botón", "ACCENT_HOVER": "Botón hover",
            "SIGNAL": "Escucha", "BLUE": "Azul", "YELLOW": "Avisos", "ERROR_COLOR": "Errores",
            "TEXT": "Texto", "USER_SURFACE": "Burbuja", "USER_COLOR": "Texto usuario",
        }
        strip.columnconfigure(0, weight=1, uniform="interface")
        strip.columnconfigure(1, weight=1, uniform="interface")
        interface_keys = [key for key in COLOR_FIELDS if key not in figure_keys]
        for index, key in enumerate(interface_keys):
            row, column = divmod(index, 2)
            cell = ttk.Frame(strip)
            cell.grid(row=row, column=column, sticky="w", padx=(0, 12), pady=2)
            swatch = tk.Canvas(cell, width=20, height=20, highlightthickness=2,
                               highlightbackground=BORDER, borderwidth=0, cursor="hand2", takefocus=True)
            swatch.pack(side="left")
            swatch.bind("<Button-1>", lambda _event, target=key: select(interface_current, target))
            swatch.bind("<Double-Button-1>",
                        lambda _event, target=key: (select(interface_current, target), choose(target)))
            swatch.bind("<Return>",
                        lambda _event, target=key: (select(interface_current, target), choose(target)))
            swatches[key] = swatch
            ttk.Label(cell, text=interface_labels.get(key, COLOR_FIELDS[key]),
                      font=("Segoe UI", 9)).pack(side="left", padx=(6, 0))

        ttk.Label(interface_panel, text="Haz clic en una muestra: el recuadro discontinuo indica dónde se usa. "
                                        "Doble clic para cambiarla.",
                  wraplength=320, justify="left").pack(anchor="w", pady=(10, 0))
        interface_chooser = ttk.Frame(interface_panel)
        interface_chooser.pack(fill="x", pady=(8, 0))
        ttk.Label(interface_chooser, textvariable=interface_text,
                  wraplength=320, justify="left").pack(anchor="w")
        interface_actions = ttk.Frame(interface_chooser)
        interface_actions.pack(anchor="e", pady=(4, 0))
        ttk.Button(interface_actions, text="Elegir color…",
                   command=lambda: choose(interface_current.get())).pack(side="left")
        ttk.Button(interface_actions, text="Reiniciar color",
                   command=lambda: reset(interface_current.get())).pack(side="left", padx=(6, 0))

        def build_controls(parent, title):
            controls = ttk.Frame(parent)
            controls.pack(fill="x", pady=(8, 0))
            ttk.Label(controls, text=title).pack(anchor="w")
            field = ttk.Entry(controls, textvariable=name)
            field.pack(fill="x", pady=(3, 5))
            field.bind("<Return>", lambda _event: apply(True))
            buttons = ttk.Frame(controls)
            buttons.pack(fill="x")
            save_button = ttk.Button(buttons, text="Guardar perfil", style="Primary.Zero.TButton",
                                     command=lambda: apply(True))
            save_button.pack(fill="x")
            apply_button = None
            if self._on_restart is not None:
                apply_button = ttk.Button(buttons, text="Aplicar y reiniciar",
                                          command=lambda: apply(False, restart=True))
                apply_button.pack(fill="x", pady=(4, 0))
            return save_button, apply_button

        def choose(key):
            color = colorchooser.askcolor(initialcolor=values[key].get(), parent=self.window)[1]
            if color:
                values[key].set(color)

        def reset(key):
            saved = profiles.get(selected.get(), {})
            if key in saved:
                values[key].set(saved[key])
                self.status.set(f"{COLOR_FIELDS[key]} restablecido al color del perfil "
                                f"«{selected.get()}».")

        def select(variable, key):
            variable.set(key)
            draw()

        def draw(*_):
            colors = {key: value.get() for key, value in values.items()}
            if not all(colors.values()):
                return
            chosen = {indicator_current.get(), interface_current.get()}
            for key, swatch in swatches.items():
                swatch.configure(bg=colors[key],
                                 highlightbackground=ACCENT if key in chosen else BORDER)
            indicator_text.set(f"{COLOR_FIELDS[indicator_current.get()]} · "
                               f"{colors[indicator_current.get()]}")
            interface_text.set(f"{COLOR_FIELDS[interface_current.get()]} · "
                               f"{colors[interface_current.get()]}")
            on_change(colors, indicator_current.get(), interface_current.get())

        def load(_event=None):
            for key, value in values.items():
                value.set(profiles[selected.get()][key])
            name.set(selected.get() if selected.get() not in COLOR_PRESETS else "")
            draw()

        def activate(_event=None):
            try:
                save_color_profile(selected.get())
            except (ValueError, OSError) as exc:
                self.status.set(str(exc))
                return
            load()
            self.status.set(f"Perfil «{selected.get()}» cargado. Pulsa «Aplicar y reiniciar» para verlo.")

        def apply(copy, restart=False):
            palette = {key: value.get() for key, value in values.items()}
            saved = profiles.get(selected.get(), {})
            edited = any(palette.get(key) != saved.get(key) for key in COLOR_FIELDS)
            target = name.get().strip()
            if copy and not target:
                self.status.set("Escribe un nombre de 1 a 40 caracteres para guardar el perfil.")
                return
            if copy or edited:
                target = target or (
                    selected.get() if selected.get() not in COLOR_PRESETS else f"{selected.get()} personalizado"
                )
                colors = palette
            else:
                target, colors = selected.get(), None
            try:
                save_color_profile(target, colors)
            except (ValueError, OSError) as exc:
                self.status.set(str(exc))
                return
            latest, _ = color_profiles()
            profiles.update(latest)
            picker.configure(values=tuple(profiles))
            selected.set(target)
            load()
            self.status.set(
                f"Perfil «{target}» guardado. No cambia atajos, voz ni posición del panel; "
                "usa «Aplicar y reiniciar» para verlo."
            )
            if restart and self._on_restart is not None:
                self._on_restart()

        painter = Debouncer(interface_panel, 25, draw)
        for value in values.values():
            value.trace_add("write", lambda *_: painter.schedule())
        picker.bind("<<ComboboxSelected>>", activate)
        build_controls(indicator_panel, "Guardar el perfil")
        self.save_color_button, self.apply_color_button = build_controls(controls_panel, "Perfil")
        load()

    def _build_wake_monitor_picker(self, panel):
        from tkinter import ttk

        from core.voice_hud import monitor_choices
        from core.voice_settings import read_settings, save_settings

        row = ttk.Frame(panel)
        row.pack(fill="x", pady=(18, 4))
        ttk.Label(row, text="Activar «Oye Zero» en").pack(side="left", padx=(0, 10))
        self.wake_monitor_picker = ttk.Combobox(row, state="readonly", width=30)
        self.wake_monitor_picker.pack(side="left")
        ttk.Label(panel, text="Se usa el monitor de la ventana en foco. La ubicación del cuadro se ajusta en Panel de voz.",
                  wraplength=475, justify="left").pack(anchor="w")
        choices = {}

        def refresh():
            current = read_settings()["wake_monitor"]
            choices.clear()
            choices["any"] = "Cualquier pantalla"
            choices.update((key, label) for key, label in monitor_choices().items() if key != "active")
            choices.setdefault(current, "Monitor desconectado")
            self.wake_monitor_picker.configure(values=tuple(choices.values()))
            self.wake_monitor_picker.set(choices[current])

        def choose(_event):
            index = self.wake_monitor_picker.current()
            if index < 0:
                return
            settings = read_settings()
            settings["wake_monitor"] = tuple(choices)[index]
            try:
                save_settings(settings)
            except OSError:
                refresh()
                self.status.set("No pude guardar el monitor de activación.")

        self.wake_monitor_picker.configure(postcommand=refresh)
        self.wake_monitor_picker.bind("<<ComboboxSelected>>", choose)
        refresh()

    def _build_push_to_talk(self, panel, save_hotkey):
        from tkinter import ttk

        from core.tas_hotkeys import PUSH_TO_TALK_KEYS
        from core.voice_settings import read_settings

        ttk.Label(panel, text="Pulsar para hablar", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(12, 4))
        row = ttk.Frame(panel)
        row.pack(anchor="w")
        self.push_to_talk = ttk.Combobox(row, width=18, values=tuple(PUSH_TO_TALK_KEYS))
        self.push_to_talk.set(read_settings()["push_to_talk"])
        self.push_to_talk.pack(side="left")

        def apply(value):
            try:
                hotkey = save_hotkey(value)
            except (OSError, ValueError) as exc:
                self.status.set(str(exc))
                return
            self.push_to_talk.set(hotkey)
            self.status.set(f"Mantén {hotkey}, di una orden entrenada y suelta." if hotkey
                            else "Pulsar para hablar desactivado.")

        ttk.Button(row, text="Guardar", command=lambda: apply(self.push_to_talk.get())).pack(side="left", padx=6)
        ttk.Button(row, text="Desactivar", command=lambda: apply("")).pack(side="left")
        ttk.Label(
            panel, text="Elige Suprimir o una tecla F, o escribe una combinación como Ctrl+Alt+M. "
                        "La tecla sigue funcionando con normalidad en Windows; una combinación evita "
                        "activar el dictado al pulsarla sin querer.",
            wraplength=475, justify="left",
        ).pack(anchor="w", pady=(4, 0))

    def _build_animation_tab(self, panel, colors_panel, on_visual):
        from tkinter import ttk

        from PIL import ImageTk

        from core.app_settings import save_settings, voice_style
        from core.ui_theme import color_profiles
        from core.voice_animation import STYLES, render

        profiles, active = color_profiles()
        figure_colors = dict(profiles[active])
        preview = {"height": 172}
        figure_at = (10, 36)
        indicator_states = (
            ("HUD_LISTEN", "Escucha", "Escuchando", "Di una orden o una frase entrenada.", ""),
            ("HUD_WARN", "Pregunta", "¿Confirmas la orden?", "Di «sí» o «no».", "?"),
            ("HUD_SIGNAL", "Éxito", "Listo", "La orden se completó.", "✓"),
            ("HUD_ERROR", "Error", "Error", "No pude completar la orden.", "!"),
        )
        indicator_state = tk.StringVar(value=indicator_states[0][1])
        last_indicator = {"key": None}
        self.visual_choice = tk.StringVar(value=STYLES[voice_style()])
        ids = {name: key for key, name in STYLES.items()}

        body = ttk.Frame(panel)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=0)
        left = ttk.Frame(body)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 18))
        right = ttk.Frame(body)
        right.grid(row=0, column=1, sticky="nsew")

        header = ttk.Frame(left)
        header.pack(fill="x")
        ttk.Label(header, text="Estilo del indicador de voz", font=("Segoe UI", 10, "bold")).pack(side="left")
        self.hud_editor_button = ttk.Button(header, text="Editar cuadro…", command=self._open_hud_editor)
        self.hud_editor_button.pack(side="right")
        self.visual_picker = ttk.Combobox(left, values=list(ids), state="readonly", textvariable=self.visual_choice)
        self.visual_picker.pack(fill="x", pady=(4, 8))

        ttk.Label(left, text="Indicador de voz", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        state_row = ttk.Frame(left)
        state_row.pack(fill="x", pady=(2, 6))
        ttk.Label(state_row, text="Estado").pack(side="left")
        state_picker = ttk.Combobox(state_row, state="readonly", width=12,
                                    values=[state[1] for state in indicator_states],
                                    textvariable=indicator_state)
        state_picker.pack(side="left", padx=(8, 0))
        state_picker.bind("<<ComboboxSelected>>", lambda _event: draw_indicator(figure_colors))
        ttk.Button(state_row, text="Simular voz", command=lambda: demo()).pack(side="right")

        indicator = tk.Canvas(left, width=300, height=preview["height"],
                              bg=figure_colors.get("HUD_PANEL", PANEL),
                              highlightthickness=1, highlightbackground=figure_colors.get("HUD_BORDER", BORDER))
        indicator.pack(pady=(2, 0))
        art = ImageTk.PhotoImage(render(voice_style(), (280, preview["height"] - 74), 0, 0, figure_colors),
                                 master=indicator)
        self._visual_preview = art
        figure_item = indicator.create_image(*figure_at, image=art, anchor="nw")

        colors_body = ttk.Frame(colors_panel)
        colors_body.pack(fill="both", expand=True)
        colors_body.columnconfigure(0, weight=1)
        colors_body.columnconfigure(1, weight=0)
        colors_left = ttk.Frame(colors_body)
        colors_left.grid(row=0, column=0, sticky="nsew", padx=(0, 18))
        colors_right = ttk.Frame(colors_body)
        colors_right.grid(row=0, column=1, sticky="nsew")

        ttk.Label(colors_left, text="Selección, texto y botones", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        interface = tk.Canvas(colors_left, width=300, height=110, bg=figure_colors.get("BG", BG),
                              highlightthickness=1, highlightbackground=BORDER)
        interface.pack(pady=(2, 0))
        ttk.Label(colors_left, text="Así se verán los paneles, botones y burbujas del chat.",
                  wraplength=300, justify="left").pack(anchor="w", pady=(8, 0))

        phase = 0.0
        last = time.monotonic()
        sample = None
        job = None
        animate = motion_enabled()
        interface_targets = {
            "BG": (1, 1, 299, 109),
            "PANEL": (4, 4, 296, 106),
            "BORDER": (4, 4, 296, 106),
            "SURFACE": (120, 72, 290, 86),
            "SELECT": (118, 11, 290, 29),
            "MUTED": (120, 36, 290, 48),
            "ACCENT": (120, 50, 190, 68),
            "ACCENT_HOVER": (196, 50, 290, 68),
            "SIGNAL": (118, 88, 144, 104),
            "BLUE": (146, 88, 172, 104),
            "YELLOW": (174, 88, 200, 104),
            "ERROR_COLOR": (202, 88, 228, 104),
            "TEXT": (6, 8, 110, 26),
            "USER_SURFACE": (10, 50, 112, 86),
            "USER_COLOR": (16, 60, 108, 80),
        }
        chip_x = {key: 200 + index * 27 for index, (key, *_rest) in enumerate(indicator_states)}

        def indicator_targets(height):
            targets = {
                "FIGURE": (8, 34, 332, height - 38),
                "FIGURE_ACCENT": (8, 34, 332, height - 38),
                "FIGURE_BACKDROP": (8, 34, 332, height - 38),
                "HUD_PANEL": (6, 6, 334, height - 6),
                "HUD_BORDER": (4, 4, 336, height - 4),
                "HUD_TEXT": (6, height - 32, 220, height - 19),
                "HUD_MUTED": (6, height - 20, 300, height - 4),
                "HUD_SIGNAL": (10, 10, 18, 32),
            }
            for _key, _x in chip_x.items():
                targets[_key] = (_x, 12, _x + 24, 30)
            return targets

        def draw_interface(colors, selected=None):
            interface.delete("mock")
            interface.configure(bg=colors.get("BG", BG))
            interface.create_rectangle(4, 4, 296, 106, fill=colors.get("PANEL", PANEL),
                                       outline=colors.get("BORDER", BORDER), width=2, tags="mock")
            interface.create_text(12, 16, anchor="w", text="Texto", fill=colors.get("TEXT", TEXT),
                                  font=("Segoe UI", 8, "bold"), tags="mock")
            interface.create_rectangle(118, 11, 290, 29, fill=colors.get("SELECT", PANEL), outline="", tags="mock")
            interface.create_text(124, 20, anchor="w", text="Selección", fill=colors.get("TEXT", TEXT),
                                  font=("Segoe UI", 8), tags="mock")
            interface.create_text(120, 42, anchor="w", text="Texto secundario", fill=colors.get("MUTED", MUTED),
                                  font=("Segoe UI", 8), tags="mock")
            interface.create_rectangle(120, 50, 190, 68, fill=colors.get("ACCENT", ACCENT), outline="", tags="mock")
            interface.create_text(155, 59, text="Botón", fill=colors.get("BG", BG),
                                  font=("Segoe UI", 8, "bold"), tags="mock")
            interface.create_rectangle(196, 50, 290, 68, fill=colors.get("ACCENT_HOVER", ACCENT_HOVER),
                                       outline="", tags="mock")
            interface.create_rectangle(120, 72, 290, 86, fill=colors.get("SURFACE", SURFACE),
                                       outline="", tags="mock")
            interface.create_rectangle(10, 50, 112, 86, fill=colors.get("USER_SURFACE", USER_SURFACE),
                                       outline="", tags="mock")
            interface.create_text(16, 68, anchor="w", text="Usuario", fill=colors.get("USER_COLOR", USER_COLOR),
                                  font=("Segoe UI", 8), tags="mock")
            for key, x in (("SIGNAL", 118), ("BLUE", 146), ("YELLOW", 174), ("ERROR_COLOR", 202)):
                interface.create_rectangle(x, 88, x + 26, 104, fill=colors.get(key, PANEL),
                                           outline="", tags="mock")
            if selected in interface_targets:
                interface.create_rectangle(*interface_targets[selected], outline=colors.get("TEXT", TEXT),
                                           width=2, dash=(3, 2), tags="mock")

        def draw_indicator(colors, selected=None):
            if selected is not None:
                last_indicator["key"] = selected
            selected = last_indicator["key"]
            panel = colors.get("HUD_PANEL", PANEL)
            border = colors.get("HUD_BORDER", BORDER)
            state = next((item for item in indicator_states if item[1] == indicator_state.get()),
                         indicator_states[0])
            state_key, _, status, message, symbol = state
            state_color = colors.get(state_key, SIGNAL)
            height = preview["height"]
            indicator.configure(bg=panel)
            indicator.delete("chrome")
            if symbol:
                indicator.itemconfigure(figure_item, state="hidden")
                backdrop = colors.get("FIGURE_BACKDROP", PANEL)
                indicator.create_rectangle(10, 36, 330, height - 38, fill=backdrop, outline="", tags="chrome")
                indicator.create_text(170, (height - 2) / 2, text=symbol, fill=state_color,
                                      font=("Segoe UI", max(24, min(72, round((height - 74) * 0.3))), "bold"),
                                      tags="chrome")
            else:
                indicator.itemconfigure(figure_item, state="normal")
            indicator.create_rectangle(4, 4, 336, height - 4, fill="", outline=border, width=2, tags="chrome")
            indicator.create_rectangle(6, 6, 334, 34, fill=panel, outline="", tags="chrome")
            indicator.create_rectangle(6, height - 34, 334, height - 6, fill=panel, outline="", tags="chrome")
            indicator.create_rectangle(12, 12, 16, 30, fill=state_color, outline="", tags="chrome")
            indicator.create_text(24, 20, anchor="w", text="ZERO / VOZ", fill=colors.get("HUD_TEXT", TEXT),
                                  font=("Segoe UI", 8, "bold"), tags="chrome")
            indicator.create_line(12, 34, 328, 34, fill=border, tags="chrome")
            for key, x in chip_x.items():
                indicator.create_rectangle(
                    x, 12, x + 24, 30, fill=colors.get(key, PANEL),
                    outline=colors.get("HUD_TEXT", TEXT) if key == state_key else "", width=2, tags="chrome")
            indicator.create_text(12, height - 22, anchor="w", text=status, fill=colors.get("HUD_TEXT", TEXT),
                                  font=("Segoe UI", 8, "bold"), tags="chrome")
            indicator.create_text(12, height - 11, anchor="w", text=message,
                                  fill=colors.get("HUD_MUTED", MUTED), font=("Segoe UI", 8), tags="chrome")
            targets = indicator_targets(height)
            if selected in targets:
                indicator.create_rectangle(*targets[selected], outline=colors.get("HUD_TEXT", TEXT),
                                           width=2, dash=(3, 2), tags="chrome")

        def paint():
            nonlocal phase, last, job
            job = None
            now = time.monotonic()
            elapsed = now - sample if sample is not None else 0
            level = (0.35 + 0.55 * abs(math.sin(elapsed * 9))) * math.sin(math.pi * elapsed / 2.8)
            level = level if 0 < elapsed < 2.8 else 0
            phase += min(0.05, now - last) * (0.9 + level)
            last = now
            art.paste(render(ids[self.visual_choice.get()], (280, preview["height"] - 74),
                             phase if animate else 0, level, figure_colors))
            if indicator.winfo_exists():
                indicator.itemconfigure(figure_item, image=art)
            if indicator.winfo_ismapped() and animate:
                job = indicator.after(25, paint)

        def start(_event=None):
            nonlocal last
            if job is None:
                last = time.monotonic()
                paint()

        def stop(_event=None):
            nonlocal job, sample
            sample = None
            if job is not None:
                indicator.after_cancel(job)
                job = None

        def choose(_event=None):
            visual = ids[self.visual_choice.get()]
            try:
                save_settings({"voice_style": visual})
            except OSError:
                self.visual_choice.set(STYLES[voice_style()])
                self.status.set("No pude guardar el estilo de voz.")
                return
            if on_visual:
                on_visual(visual)
            start()
            self.status.set(f"Estilo guardado · {STYLES[visual]}")

        def demo():
            nonlocal sample
            sample = time.monotonic() - (0 if animate else 0.65)
            start()

        indicator.bind("<Map>", start)
        indicator.bind("<Unmap>", stop)
        indicator.bind("<Destroy>", stop)
        self.visual_picker.bind("<<ComboboxSelected>>", choose)

        def refresh_colors(colors, indicator_key=None, interface_key=None):
            figure_colors.clear()
            figure_colors.update(colors)
            draw_indicator(colors, indicator_key)
            draw_interface(colors, interface_key)
            start()

        self._build_color_section(right, colors_right, colors_left, refresh_colors)

        def fit_preview():
            nonlocal art
            self.window.update_idletasks()
            delta = right.winfo_reqheight() - left.winfo_reqheight()
            if delta <= 0:
                return
            preview["height"] += delta
            indicator.configure(height=preview["height"])
            art = ImageTk.PhotoImage(render(voice_style(), (280, preview["height"] - 74), 0, 0,
                                            figure_colors), master=indicator)
            self._visual_preview = art
            indicator.itemconfigure(figure_item, image=art)
            draw_indicator(figure_colors, last_indicator["key"])
            start()

        self._fit_preview = fit_preview

    def _open_hud_editor(self):
        from core.voice_hud_editor import VoiceHudEditor

        if self._hud_editor is not None and self._hud_editor.window.winfo_exists():
            self._hud_editor.show()
        else:
            self._hud_editor = VoiceHudEditor(self.window, self._demo_hud)

    def _demo_hud(self, layout, choice):
        from core.ui_theme import color_profiles
        from core.voice_hud_editor import preview_state

        popup = self._hud_demo
        if popup is None or not popup.window.winfo_exists():
            popup = self._hud_demo = VoicePopup(self._hud_editor.window)
        profiles, active = color_profiles()
        status, _, mode, color = preview_state(choice, profiles[active])
        popup.show(layout)
        popup.update(status, "Vista previa del cuadro.", color, mode=mode)
        if mode in {"listen", "question"}:
            popup.dismiss_after(3200)

    def _refresh_actions(self):
        from core.wake_word import editable_commands

        self.tas_actions = voice_tas_actions()
        self.action_choices = (*sorted(self.tas_actions, key=str.casefold), *editable_commands())
        self.command.configure(values=self.action_choices)

    def _filter_actions(self, event):
        if event.keysym not in {"Return", "Up", "Down", "Escape"}:
            query = self.command.get().strip().casefold()
            self.command.configure(values=[label for label in self.action_choices if query in label.casefold()])

    def _action_label(self, command):
        return next((label for label, key in self.tas_actions.items() if key == command), command)

    def show_voice_action(self, command):
        self.tabs.select(self.voice_tab)
        self._refresh_actions()
        if command:
            self.command.set(self._action_label(command))
            self._load()
        self.window.deiconify()
        self.window.lift()
        self.window.focus_force()

    def _link_discord(self):
        from tkinter import simpledialog

        from core.discord_rpc import DiscordRPCError, link_discord, linked_client_id

        client_id = simpledialog.askstring(
            "Vincular Discord",
            "Application ID de tu aplicación de Discord\n"
            "(en el portal: Public Client activo y redirect http://127.0.0.1:8766/callback)",
            parent=self.window, initialvalue=linked_client_id(),
        )
        if not client_id:
            return
        self.discord_link.configure(state="disabled")
        self.status.set("Autoriza el acceso RPC en el navegador. Deja Discord de escritorio abierto.")
        result = queue.SimpleQueue()

        def worker():
            try:
                link_discord(client_id.strip())
            except DiscordRPCError as exc:
                result.put(str(exc))
            except (OSError, RuntimeError):
                result.put("No pude vincular Discord. Revisa que la aplicación de Discord de escritorio esté abierta.")
            else:
                result.put("Discord vinculado. Ya puedes pedir Hablar o Juegos sin cambiar de ventana.")

        def poll():
            try:
                message = result.get_nowait()
            except queue.Empty:
                self.window.after(150, poll)
                return
            self.status.set(message)
            self.discord_link.configure(state="normal")
            if self._on_discord_presence is not None:
                self._on_discord_presence(bool(self.discord_presence.get()))

        threading.Thread(target=worker, daemon=True).start()
        self.window.after(150, poll)

    def _toggle_log(self):
        from core.app_settings import save_settings

        try:
            save_settings({"log_enabled": self.log_enabled.get()})
        except OSError as exc:
            self.log_enabled.set(not self.log_enabled.get())
            self.status.set(f"No pude guardar el registro: {exc}")
            return
        self.status.set("Registro activado." if self.log_enabled.get() else "Registro desactivado.")

    def _toggle_acoustic_only(self):
        from core.voice_settings import read_settings, save_settings

        settings = read_settings()
        enabled = self.acoustic_only.get()
        try:
            save_settings({**settings, "acoustic_only": enabled})
        except OSError as exc:
            self.acoustic_only.set(settings["acoustic_only"])
            self.status.set(f"No pude guardar el modo de voz: {exc}")
            return
        self.status.set("Modo acústico activado." if enabled else "Respaldo por transcripción activado.")

    def _toggle_trace(self):
        from core.voice_settings import read_settings, save_settings

        settings = read_settings()
        settings["trace"] = self.trace.get()
        try:
            save_settings(settings)
        except OSError as exc:
            self.trace.set(not self.trace.get())
            self.status.set(f"No pude guardar la traza: {exc}")
            return
        self.status.set("Traza de voz activada." if settings["trace"] else "Traza de voz desactivada.")

    def _open_logs(self):
        if self._viewer is not None and self._viewer.window.winfo_exists():
            self._viewer.window.lift()
            return
        self._viewer = LogViewer(self.root)

    def _load(self):
        from tkinter import messagebox

        from core.voice_settings import read_settings
        from core.wake_word import default_aliases, resolve_voice_action

        selected = self.command.get()
        self._refresh_actions()
        target = resolve_voice_action(self.tas_actions.get(selected, selected))
        if (self.target and self.phrases.edit_modified()
                and not messagebox.askyesno("Frases sin guardar", "¿Descartar el borrador?", parent=self.window)):
            self.command.set(self._action_label(self.target))
            return
        self.target = target
        self.phrases.delete("1.0", "end")
        if self.target is None:
            self.status.set("Escribe un comando que Zero ya pueda ejecutar y pulsa Cargar.")
            return
        label = self._action_label(self.target)
        self.command.set(label)
        entries = read_settings()["aliases"].get(self.target, default_aliases(self.target))
        self.phrases.insert("1.0", "\n".join(entries))
        self.phrases.edit_reset()
        self.phrases.edit_modified(False)
        self.status.set(f"Editando «{label}».")

    def _show_voice_error(self, error):
        message = str(error)
        for label, canonical in self.tas_actions.items():
            message = message.replace(f"«{canonical}»", f"«{label}»")
        self.status.set(message)

    def _store(self, lines):
        from core.wake_word import save_command_aliases

        if self.target is None or self.command.get().strip() != self._action_label(self.target):
            self.status.set("Pulsa Cargar antes de guardar o restaurar este comando.")
            return False
        try:
            save_command_aliases(self.target, lines)
        except (OSError, ValueError) as exc:
            self._show_voice_error(exc)
            return False
        return True

    def _save(self):
        if self._store(self.phrases.get("1.0", "end").splitlines()):
            self.phrases.edit_modified(False)
            self._load()
            self.status.set("Frases guardadas. Ya puedes probarlas.")

    def _restore(self):
        if self._store(None):
            self.phrases.edit_modified(False)
            self._load()
            self.status.set("Frases originales restauradas.")

    def _probe(self):
        from core.voice_intent import FOLLOWUP_CHOICES, normalize
        from core.wake_word import spoken_command, validate_command_aliases

        self._refresh_actions()

        text = self.probe.get().strip()
        if not text:
            self.status.set("Escribe la frase que dirías, por ejemplo «aurel discord».")
            return
        command = spoken_command(text)
        if command is None:
            draft = self.phrases.get("1.0", "end").splitlines()
            if self.target and self.command.get() == self._action_label(self.target) and any(
                normalize(line).strip(" .") == normalize(text).strip(" .") for line in draft
            ):
                try:
                    validate_command_aliases(self.target, draft)
                except ValueError as exc:
                    self._show_voice_error(exc)
                    return
                self.status.set(f"Con el borrador guardado, «{text}» ejecutará «{self._action_label(self.target)}».")
            else:
                self.status.set(f"«{text}» todavía no ejecuta nada. Añádela como frase alternativa y guarda.")
        elif command in FOLLOWUP_CHOICES:
            self.status.set(f"«{text}» abre una pregunta: {FOLLOWUP_CHOICES[command][0]}")
        else:
            self.status.set(f"«{text}» ejecuta «{self._action_label(command)}».")


VoiceSettingsWindow = SettingsWindow


class VoiceCalibration:
    """Administra y prueba la voz de Zero desde el perfil seleccionado."""

    def __init__(self, root, *, open_music=None):
        from tkinter import ttk

        self.window = tk.Toplevel(root)
        self.window.title("Zero · Calibrar voz")
        restore(self.window, "calibration", 980, 640, min_width=760, min_height=520)
        remember(self.window, "calibration")
        follow_dpi(self.window)
        raise_then_normal(self.window)
        apply_panel_opacity(self.window)
        self.window.configure(bg=BG)
        self.selected = None
        self.profiles = {}
        from core.voice_intent import OPEN_ZERO_CHAT, OPEN_ZERO_LOG, OPEN_ZERO_SETTINGS

        self.pending_profiles = {OPEN_ZERO_CHAT, OPEN_ZERO_LOG, OPEN_ZERO_SETTINGS}
        self.profile_rows = {}
        self.all_commands = ()
        self.busy = False
        self.sample_index = 0
        self.chart_mode = tk.StringVar(master=self.window, value="Mapa de calor")

        sidebar = tk.Frame(self.window, bg=PANEL, width=312)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Label(sidebar, text="Calibrar voz", bg=PANEL, fg=TEXT,
                 font=(DISPLAY_FONT, 19)).pack(anchor="w", padx=20, pady=(18, 6))
        self.list_summary = tk.Label(sidebar, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 9))
        self.list_summary.pack(anchor="w", padx=20, pady=(0, 12))
        search_box = tk.Frame(sidebar, bg=SURFACE, highlightthickness=1,
                              highlightbackground=BORDER, highlightcolor=SIGNAL)
        search_box.pack(fill="x", padx=16, pady=(0, 8))
        self.search = tk.Entry(
            search_box, bg=SURFACE, fg=TEXT, insertbackground=SIGNAL, relief="flat",
            bd=0, font=("Segoe UI", 10), highlightthickness=0,
        )
        self.search.pack(fill="x", padx=9, pady=7)
        self.search.insert(0, "Buscar orden…")
        self.search.configure(fg=MUTED)
        self._search_placeholder = True
        self.search.bind("<FocusIn>", self._search_focus)
        self.search.bind("<FocusOut>", self._search_blur)
        self.search.bind("<KeyRelease>", self._search_changed)
        self.search.bind("<Escape>", lambda _event: self._clear_search())
        self.pending_only = tk.BooleanVar(master=self.window, value=False)
        tk.Checkbutton(
            sidebar, text="Solo pendientes", variable=self.pending_only, command=self._populate,
            bg=PANEL, fg=TEXT, selectcolor=SURFACE, activebackground=PANEL, activeforeground=TEXT,
            font=("Segoe UI", 9), anchor="w", highlightthickness=0, bd=0,
        ).pack(fill="x", padx=12, pady=(0, 8))
        style = editor_theme(self.window)
        style_caption(self.window)
        if "VoiceProfiles.field" not in style.element_names():
            style.element_create("VoiceProfiles.field", "from", "clam", "Treeview.field")
        style.layout("VoiceProfiles.Treeview", [("VoiceProfiles.field", {
            "sticky": "nswe",
            "children": [("Treeview.treearea", {"sticky": "nswe"})],
        })])
        style.configure("VoiceProfiles.Treeview", background=PANEL, fieldbackground=PANEL,
                        foreground=TEXT, rowheight=32, font=("Segoe UI", 10), borderwidth=0,
                        bordercolor=PANEL, lightcolor=PANEL, darkcolor=PANEL)
        style.map("VoiceProfiles.Treeview", background=[("selected", SURFACE)],
                  foreground=[("selected", SIGNAL)])
        profile_items = tk.Frame(sidebar, bg=PANEL)
        self.profile_list = ttk.Treeview(
            profile_items, style="VoiceProfiles.Treeview", show="tree", selectmode="browse",
        )
        self.profile_list.column("#0", width=286, minwidth=0)
        self.profile_list.tag_configure("pending", foreground=MUTED)
        self.profile_list.bind("<<TreeviewSelect>>", self._select_profile)
        self.profile_list.bind("<Return>", lambda _event: self._record_selected())
        self.add_button = self._button(sidebar, "+ Añadir orden", self._add_profile)
        self.add_button.pack(side="bottom", fill="x", padx=16, pady=18)
        if open_music is not None:
            self._button(sidebar, "Abrir YouTube Music", open_music).pack(side="bottom", fill="x", padx=16)
        profile_items.pack(fill="both", expand=True, padx=10)
        self.profile_scroll = ttk.Scrollbar(profile_items, style="Zero.Vertical.TScrollbar", command=self.profile_list.yview)
        self.profile_list.configure(yscrollcommand=self._scroll_profiles)
        self.profile_list.pack(side="left", fill="both", expand=True)

        detail = tk.Frame(self.window, bg=BG, padx=26, pady=22)
        detail.pack(side="left", fill="both", expand=True)
        self.profile_kind = tk.Label(detail, bg=BG, fg=SIGNAL, font=("Segoe UI", 9, "bold"))
        self.profile_kind.pack(anchor="w")
        self.title = tk.Label(detail, bg=BG, fg=TEXT, font=(DISPLAY_FONT, 27), anchor="w")
        self.title.pack(fill="x", pady=(2, 2))
        self.detail = tk.Label(detail, bg=BG, fg=MUTED, wraplength=465, justify="left", anchor="w")
        self.detail.pack(fill="x", pady=(0, 12))

        actions = tk.Frame(detail, bg=BG)
        actions.pack(fill="x")
        self.record_button = self._button(actions, "Grabar muestra", self._record_selected, primary=True)
        self.record_button.pack(side="left")
        self.test_button = self._button(actions, "Probar reconocimiento", self._test_selected)
        self.test_button.pack(side="left", padx=(8, 0))
        self.more_button = tk.Button(
            actions, text="Más ▾", bg=SURFACE, fg=TEXT, activebackground=BORDER,
            activeforeground=TEXT, font=("Segoe UI", 10), relief="flat", padx=12, pady=8,
            command=lambda: show_menu_dropdown(self.more_button, self.more_menu),
        )
        self.more_button.pack(side="left", padx=(8, 0))
        self.more_menu = tk.Menu(self.more_button, tearoff=False)

        feedback = tk.Frame(detail, bg=PANEL, padx=12, pady=4)
        feedback.pack(fill="x", pady=(10, 14))
        self.status = tk.Label(feedback, bg=PANEL, fg=MUTED, height=2, wraplength=445,
                               justify="left", anchor="w")
        self.status.pack(fill="x")

        preview = tk.Frame(detail, bg=PANEL, padx=14, pady=12)
        preview.pack(fill="both", expand=True)
        chart_header = tk.Frame(preview, bg=PANEL)
        chart_header.pack(fill="x", pady=(0, 8))
        tk.Label(chart_header, text="Muestras guardadas", bg=PANEL, fg=TEXT,
                 font=("Segoe UI", 11, "bold")).pack(side="left")
        self.sample_picker = tk.Button(
            chart_header, bg=SURFACE, fg=TEXT, disabledforeground=MUTED,
            activebackground=BORDER, activeforeground=TEXT,
            font=("Segoe UI", 9), relief="flat", padx=10, pady=5,
            command=lambda: show_menu_dropdown(self.sample_picker, self.sample_menu),
        )
        self.sample_picker.pack(side="right")
        mode_picker = tk.Button(chart_header, textvariable=self.chart_mode, bg=SURFACE, fg=TEXT,
                                activebackground=BORDER, activeforeground=TEXT, relief="flat",
                                font=("Segoe UI", 9), padx=10, pady=5,
                                command=lambda: show_menu_dropdown(mode_picker, mode_menu, selected=self.chart_mode.get()))
        mode_menu = tk.Menu(mode_picker, tearoff=False)
        for mode in ("Mapa de calor", "Onda del perfil"):
            mode_menu.add_radiobutton(label=mode, variable=self.chart_mode, value=mode,
                                     command=lambda: self._set_sample(self.sample_index))
        mode_picker.pack(side="right", padx=(0, 8))
        self.remove_sample_button = self._button(chart_header, "Eliminar toma…", self._delete_sample)
        self.remove_sample_button.pack(side="right", padx=(0, 8))
        self.sample_menu = tk.Menu(self.sample_picker, tearoff=False)
        self.chart = tk.Canvas(preview, height=147, bg=BG, highlightthickness=0)
        self.chart.pack(fill="both", expand=True)
        self.chart.bind("<Configure>", lambda _event: self._draw_sample())
        chart_axis = tk.Frame(preview, bg=PANEL)
        chart_axis.pack(fill="x", pady=(5, 0))
        tk.Label(chart_axis, text="Inicio", bg=PANEL, fg=MUTED).pack(side="left")
        self.sample_axis = tk.Label(chart_axis, bg=PANEL, fg=MUTED)
        self.sample_axis.pack(side="left", expand=True)
        tk.Label(chart_axis, text="Fin", bg=PANEL, fg=MUTED).pack(side="right")

        self._reload_profiles()
        self._show_profile(next(iter(self.profile_rows.values()), None))
        self.profile_list.yview_moveto(0)
        self.window.lift()
        self.profile_list.focus_set()

    @staticmethod
    def _button(parent, text, command, *, primary=False):
        return tk.Button(
            parent, text=text, command=command, bg=ACCENT if primary else SURFACE,
            fg=BG if primary else TEXT, activebackground=TEXT if primary else BORDER,
            activeforeground=BG if primary else TEXT, disabledforeground=MUTED,
            font=("Segoe UI", 10, "bold" if primary else "normal"),
            relief="flat", padx=13, pady=7, takefocus=True,
        )

    @staticmethod
    def _profile_name(command):
        from core.voice_intent import (
            DISCORD_CALL, DISCORD_CHANNEL_PICKER, DISCORD_MUSIC_PROMPT, MUSIC_MORE, MUSIC_OPTIONS, NEXT_OPERA_TRACK,
            OPEN_NETFLIX_MESSI, OPEN_ZERO_LOG, PAUSE_OPERA_TRACK, PLAY_OPERA_MUSIC,
            PREVIOUS_OPERA_TRACK, RESUME_OPERA_TRACK, SHOW_OPERA_TRACK, SHUTDOWN_CANCEL, SHUTDOWN_CONFIRM,
            STOP_DISCORD_SHARE, VOLUME_DOWN_MUSIC, VOLUME_UP_MUSIC, WINDOWS_SHUTDOWN, display_name,
        )

        if command in WAKE_PROFILE_LABELS:
            return WAKE_PROFILE_LABELS[command]
        if command == "configuracion":
            return "Configuración"
        if command == OPEN_ZERO_LOG:
            return "Ver registros"
        if command == DISCORD_CALL:
            return "Llamada disco"
        if command == DISCORD_CHANNEL_PICKER:
            return "Canales de voz de Discord"
        if command == OPEN_NETFLIX_MESSI:
            return "Abrir Netflix · Messi"
        if command == PLAY_OPERA_MUSIC:
            return "Pon música"
        if command == DISCORD_MUSIC_PROMPT:
            return "Pon en Discord la canción"
        if command in MUSIC_OPTIONS:
            return f"Opción {MUSIC_OPTIONS.index(command) + 1}"
        if command == MUSIC_MORE:
            return "Siguiente (más resultados)"
        music_names = {
            PAUSE_OPERA_TRACK: "Pausa la música",
            RESUME_OPERA_TRACK: "Reproduce la música",
            NEXT_OPERA_TRACK: "Siguiente canción",
            PREVIOUS_OPERA_TRACK: "Canción anterior",
            SHOW_OPERA_TRACK: "Abre reproductor de música (maximizado)",
            VOLUME_UP_MUSIC: "Sube el volumen de la música",
            VOLUME_DOWN_MUSIC: "Baja el volumen de la música",
        }
        if command in music_names:
            return music_names[command]
        if command == STOP_DISCORD_SHARE:
            return "Corta directo (muestras anteriores)"
        if command in {WINDOWS_SHUTDOWN, SHUTDOWN_CONFIRM, SHUTDOWN_CANCEL}:
            return {WINDOWS_SHUTDOWN: "Apagar la PC", SHUTDOWN_CONFIRM: "Sí", SHUTDOWN_CANCEL: "No"}[command]
        if command.startswith(f"{DISCORD_CALL} en "):
            return f"Llamada a {command.split()[-1].title()}"
        if command.startswith("ejecuta tas "):
            return next((label for label, action in voice_tas_actions().items() if action == command),
                        "Secuencia TAS eliminada")
        if command.startswith("abre "):
            target = command.removeprefix("abre ")
            label = display_name(target)
            if label == target and not target.startswith(("http://", "https://")):
                label = " ".join(word.upper() if word in {"obs", "vlc"} else word.capitalize()
                                 for word in target.split())
            return f"Abrir {label}"
        return command[:1].upper() + command[1:]

    @staticmethod
    def _profile_group(command):
        from core.voice_intent import (
            AUDIO_OUTPUT_COMMANDS, NOW_PLAYING, DISCORD_CALL, DISCORD_CALL_CONTROLS, DISCORD_CHANNEL_PICKER,
            DISCORD_MUSIC_PROMPT, DISCORD_STOP_SHARE_PHRASES, FOLLOWUP_CHOICES, OPEN_DISCORD_SHARE,
            DISCORD_LEGACY_MIC, MUSIC_MORE, MUSIC_OPTIONS, OPEN_NETFLIX_MESSI, OPEN_ZERO_LOG, OPERA_TRACK_ACTIONS, PLAY_EXPLOSION, PLAY_OPERA_MUSIC,
            TOGGLE_PRESENCE, SHUTDOWN_ANSWERS, WINDOWS_DEVICE_COMMANDS, WINDOWS_SHUTDOWN,
        )

        if command in WAKE_PROFILE_LABELS:
            return ("Zero", "Oye Zero")
        if command == TOGGLE_PRESENCE:
            return ("Zero", "Presencia")
        if command == DISCORD_CHANNEL_PICKER:
            return ("Discord", "Elegir canal")
        if command in DISCORD_STOP_SHARE_PHRASES:
            return ("Discord", "Detener directo")
        if command in DISCORD_CALL_CONTROLS:
            return ("Discord",) if DISCORD_CALL_CONTROLS[command] == "leave" else ("Discord", "Micrófono")
        if command in DISCORD_LEGACY_MIC:
            return ("Discord", "Micrófono")
        if command == DISCORD_MUSIC_PROMPT:
            return ("Discord", "Música")
        if command in WINDOWS_DEVICE_COMMANDS:
            device, _ = WINDOWS_DEVICE_COMMANDS[command]
            return ("Windows", "Webcam externa" if device == "camera" else "Micrófono")
        if command in AUDIO_OUTPUT_COMMANDS:
            return ("Windows", "Salida de audio")
        if command == NOW_PLAYING:
            return ("Windows", "Multimedia")
        if command == WINDOWS_SHUTDOWN or command in SHUTDOWN_ANSWERS:
            return ("Windows", "Apagado")
        if command.startswith(f"{DISCORD_CALL} en "):
            return ("Discord", "Elegir canal")
        if command in {DISCORD_CALL, OPEN_DISCORD_SHARE, "abre discord"}:
            return ("Discord",)
        if command in {"chat", "configuracion", OPEN_ZERO_LOG, "cerrar", PLAY_EXPLOSION, "que hora es", "que dia es hoy"}:
            return ("Zero",)
        if command == OPEN_NETFLIX_MESSI:
            return ("Opera",)
        if command in OPERA_TRACK_ACTIONS or command == PLAY_OPERA_MUSIC:
            return ("Música", "YouTube Music")
        if command in MUSIC_OPTIONS:
            return ("Música", "Elegir canción")
        if command == MUSIC_MORE:
            return ("Música", "Elegir canción")
        followups = {
            "abre una herramienta": "Herramientas",
            "abre un sitio": "Sitios web",
            "abre un navegador": "Navegadores",
        }
        for parent, group in followups.items():
            if command == parent or command in FOLLOWUP_CHOICES[parent][1].values():
                return (group,)
        if command.startswith("ejecuta tas "):
            return ("Secuencias TAS",)
        if command == "abre steam" or command.startswith("juega a "):
            return ("Steam",)
        if command in {"abre descargas", "abre documentos", "abre escritorio",
                       "abre imagenes", "abre videos", "abre capturas"}:
            return ("Carpetas",)
        if command.startswith("abre "):
            return ("Aplicaciones",)
        return ("Otras órdenes",)

    def _reload_profiles(self):
        from core.voice_acoustic import load_profiles
        from core.voice_intent import (
            AI_EXPLAIN_WINDOW, AI_MODE_OFF, AI_MODE_ON, AUDIO_OUTPUT_COMMANDS, NOW_PLAYING,
            CLOSE_POPUP, DISCORD_CALL, DISCORD_CALL_CONTROLS, DISCORD_MUSIC_PROMPT,
            DISCORD_STOP_SHARE_PHRASES, FOLLOWUP_CHOICES, STOP_DISCORD_SHARE,
            MUSIC_MORE, MUSIC_OPTIONS, OPEN_NETFLIX_MESSI, OPERA_TRACK_ACTIONS, PLAY_EXPLOSION, PLAY_OPERA_MUSIC, SHUTDOWN_ANSWERS,
            TOGGLE_PRESENCE, WINDOWS_DEVICE_COMMANDS, WINDOWS_SHUTDOWN,
        )
        from core.voice_profile import load_profile

        self.profiles = load_profiles()
        self.wake_samples = {profile: load_profile(wake_profile_path(profile)) for profile in WAKE_PROFILE_LABELS}
        stop_profiles = DISCORD_STOP_SHARE_PHRASES - {STOP_DISCORD_SHARE}
        choices = (self.profiles.keys() | self.pending_profiles | stop_profiles
                   | WAKE_PROFILE_LABELS.keys() | {CLOSE_POPUP, PLAY_EXPLOSION})
        choices.update({PLAY_OPERA_MUSIC, OPEN_NETFLIX_MESSI, DISCORD_MUSIC_PROMPT})
        choices.update(OPERA_TRACK_ACTIONS)
        choices.update(MUSIC_OPTIONS)
        choices.add(MUSIC_MORE)
        choices.update(DISCORD_CALL_CONTROLS)
        choices.update(WINDOWS_DEVICE_COMMANDS)
        choices.add(TOGGLE_PRESENCE)
        choices.update(AUDIO_OUTPUT_COMMANDS)
        choices.add(NOW_PLAYING)
        choices.update({AI_MODE_ON, AI_MODE_OFF, AI_EXPLAIN_WINDOW})
        choices.update(SHUTDOWN_ANSWERS | {WINDOWS_SHUTDOWN})
        choices.update(FOLLOWUP_CHOICES[DISCORD_CALL][1].values())
        commands = tuple(choices)
        if set(self.all_commands) == choices and self.profile_rows:
            self._populate(keep_view=True)
            return
        self.all_commands = commands
        self._populate(keep_view=True)

    def _search_focus(self, _event=None):
        if self._search_placeholder:
            self.search.delete(0, "end")
            self.search.configure(fg=TEXT)
            self._search_placeholder = False

    def _search_blur(self, _event=None):
        if not self.search.get().strip():
            self.search.delete(0, "end")
            self.search.insert(0, "Buscar orden…")
            self.search.configure(fg=MUTED)
            self._search_placeholder = True

    def _search_changed(self, _event=None):
        if getattr(self, "_search_job", None) is not None:
            self.window.after_cancel(self._search_job)
        self._search_job = self.window.after(140, self._populate)

    def _search_text(self):
        return "" if self._search_placeholder else self.search.get().strip()

    def _clear_search(self):
        self.search.delete(0, "end")
        self._search_placeholder = False
        self._search_blur()
        self._populate()
        self.profile_list.focus_set()
        return "break"

    def _sample_state(self, command):
        """(muestras guardadas, mínimo necesario) de una orden o perfil de activación."""
        from core.voice_acoustic import REQUIRED_SAMPLES

        if command in WAKE_PROFILE_LABELS:
            samples = self.wake_samples.get(command)
            return (0 if samples is None else len(samples)), minimum_wake_samples(command)
        samples = self.profiles.get(command)
        return (0 if samples is None else len(samples["bands"])), REQUIRED_SAMPLES

    def _visible_commands(self):
        from core.voice_intent import normalize

        query = normalize(self._search_text())
        only_pending = self.pending_only.get()
        visible = []
        for command in self.all_commands:
            if query and query not in normalize(
                f"{self._profile_name(command)} {command} {' '.join(self._profile_group(command))}"
            ):
                continue
            if only_pending and self._sample_state(command)[0] >= self._sample_state(command)[1]:
                continue
            visible.append(command)
        return visible

    def _populate(self, *, keep_view=False):
        self._search_job = None
        if not self.window.winfo_exists():
            return
        position = self.profile_list.yview()[0]
        self.profile_list.delete(*self.profile_list.get_children())
        self.profile_rows.clear()
        visible = self._visible_commands()
        branches = {(): ""}
        for command in sorted(visible, key=lambda item: (
                self._profile_group(item), self._profile_name(item).casefold())):
            path = self._profile_group(command)
            for depth in range(1, len(path) + 1):
                branch = path[:depth]
                if branch not in branches:
                    branches[branch] = self.profile_list.insert(
                        branches[branch[:-1]], "end", text=branch[-1], open=True,
                    )
            count, minimum = self._sample_state(command)
            marker = "✓" if count >= minimum else "·"
            row = self.profile_list.insert(
                branches[path], "end", text=f"{marker} {self._profile_name(command)}",
                tags=() if count >= minimum else ("pending",),
            )
            self.profile_rows[row] = command
        pending = sum(1 for command in self.all_commands
                      if self._sample_state(command)[0] < self._sample_state(command)[1])
        self.list_summary.configure(text=f"{len(visible)} de {len(self.all_commands)} órdenes · "
                                         f"{pending} pendientes de calibrar")
        target = self._row_for(self.selected)
        if target is not None:
            self.profile_list.selection_set(target)
        self.profile_list.yview_moveto(position if keep_view else 0)

    def _scroll_profiles(self, start, end):
        self.profile_scroll.set(start, end)
        if float(start) > 0 or float(end) < 1:
            self.profile_scroll.pack(side="right", fill="y")
        else:
            self.profile_scroll.pack_forget()

    def _select_profile(self, _event=None):
        rows = self.profile_list.selection()
        if not rows or rows[0] not in self.profile_rows:
            return
        selected = self.profile_rows[rows[0]]
        if selected == self.selected:
            return
        if self.busy:
            row = self._row_for(self.selected)
            if row is not None:
                self.profile_list.selection_set(row)
        else:
            self._show_profile(selected)

    def open_command(self, command):
        if self.busy:
            return
        self.pending_profiles.add(command)
        self._reload_profiles()
        self._show_profile(command)

    def _row_for(self, command):
        return next((row for row, value in self.profile_rows.items() if value == command), None)

    def _show_profile(self, command):
        row = self._row_for(command)
        if row is None:
            # El filtro de búsqueda o «Solo pendientes» ocultaba esta orden.
            self.search.delete(0, "end")
            self._search_placeholder = False
            self._search_blur()
            self.pending_only.set(False)
            self._populate()
            row = self._row_for(command)
        self.selected = command
        if row is not None:
            self.profile_list.selection_set(row)
            self.profile_list.focus(row)
            self.profile_list.see(row)
        self.title.configure(text=self._profile_name(command))
        self.profile_kind.configure(text="ACTIVACIÓN · OYE ZERO" if command in WAKE_PROFILE_LABELS else "ORDEN ACÚSTICA")
        self.status.configure(
            text="La prueba compara tu voz sin ejecutar ninguna acción.",
            fg=MUTED, height=2,
        )
        self.sample_index = 0
        self._refresh()

    def _refresh(self):
        from core.voice_acoustic import REQUIRED_SAMPLES
        from core.voice_intent import (
            DISCORD_CALL, DISCORD_MUSIC_PROMPT, DISCORD_STOP_SHARE_PHRASES, SHUTDOWN_ANSWERS, WINDOWS_SHUTDOWN,
        )
        from core.wake_word import LISTENER_STATUS

        selected = self.selected
        wake = selected in WAKE_PROFILE_LABELS
        if wake:
            samples = self.wake_samples[selected]
            minimum = minimum_wake_samples(selected)
        else:
            profile = self.profiles.get(selected)
            samples = profile["bands"] if profile is not None else ()
            minimum = REQUIRED_SAMPLES
        self.displayed_samples = samples
        count = len(samples)
        ready = count >= minimum
        if selected is None:
            hint = "Tu calibración anterior de «Oye Zero» se conserva y sigue disponible."
        elif wake:
            hint = (f"Di «Oye Zero» en {WAKE_PROFILE_LABELS[selected].lower()}. "
                    f"Graba entre {WAKE_RECOMMENDED_SAMPLES} y 10 tomas. Los perfiles listos funcionan a la vez.")
        elif selected in DISCORD_STOP_SHARE_PHRASES:
            hint = f"Graba «{selected}» para detener el directo."
        elif selected.startswith(f"{DISCORD_CALL} en "):
            hint = f"Graba «{selected.split()[-1].title()}» para elegir este canal."
        elif selected == DISCORD_MUSIC_PROMPT:
            hint = "Graba «Pon en Discord la canción», sin título. Al usar la orden, Zero te preguntará qué canción poner."
        elif selected in SHUTDOWN_ANSWERS:
            hint = f"Graba solo «{self._profile_name(selected)}». Se usa al confirmar el apagado."
        elif selected == WINDOWS_SHUTDOWN:
            hint = "Graba «apagar la PC» o «apagar». Zero te pedirá confirmación."
        else:
            hint = "Graba la frase corta que quieras usar para esta orden."
        summary = "Listo para probar" if ready else f"Se necesitan {minimum} muestras para probar"
        if wake:
            summary = "Activo" if ready else f"Pendiente · faltan {minimum - count} muestras"
        input_name = "USB PnP" if LISTENER_STATUS.get("usb_pnp") else "habitual"
        hint = f"{hint}\nEntrada de Zero: {input_name}."
        self.detail.configure(text=f"{hint}\n{count} muestras · {summary}")

        self.add_button.configure(state="disabled" if self.busy else "normal")
        self.record_button.configure(state="disabled" if self.busy else "normal")
        self.test_button.configure(state="normal" if ready and not self.busy else "disabled")
        self.more_button.configure(state="disabled" if self.busy else "normal")
        self.profile_list.state(["disabled"] if self.busy else ["!disabled"])
        self.more_menu.delete(0, "end")
        self.more_menu.add_command(label="Probar solo transcripción" if wake else "Diagnóstico con transcripción",
                                   command=self._test_transcription)
        use_pnp = not LISTENER_STATUS.get("usb_pnp", False)
        self.more_menu.add_command(
            label="Calibrar con USB PnP" if use_pnp else "Volver a la entrada habitual",
            command=lambda: self._select_calibration_input(use_pnp),
        )
        self.more_menu.add_separator()
        self.more_menu.add_command(
            label="Borrar muestras de este perfil…", command=self._clear_acoustic,
            state="normal" if count else "disabled",
        )

        self.sample_menu.delete(0, "end")
        self.sample_menu.add_command(label="Promedio", command=lambda: self._set_sample(0))
        for index in range(1, count + 1):
            self.sample_menu.add_command(label=f"Muestra {index}", command=lambda i=index: self._set_sample(i))
        self.sample_picker.configure(state="normal" if count else "disabled")
        self._set_sample(min(self.sample_index, count))

    def _set_sample(self, index):
        self.sample_index = index
        label = f"Muestra {index}" if index else "Promedio"
        self.sample_picker.configure(text=f"{label} ▾")
        self.remove_sample_button.configure(state="normal" if index and not self.busy else "disabled")
        axis = "Bandas de frecuencia" if self.selected in WAKE_PROFILE_LABELS else "Coeficientes acústicos"
        self.sample_axis.configure(text="Magnitud acústica normalizada" if self.chart_mode.get() == "Onda del perfil" else axis)
        self._draw_sample()

    def _draw_sample(self):
        chart = self.chart
        chart.delete("all")
        width, height = chart.winfo_width(), chart.winfo_height()
        samples = self.displayed_samples
        if not len(samples):
            chart.create_text(width / 2, height / 2, fill=MUTED,
                              text="Graba una muestra para verla aquí.", width=max(150, width - 20))
            return
        matrix = samples[self.sample_index - 1] if self.sample_index else samples.mean(axis=0)
        frames, bands = matrix.shape
        if self.chart_mode.get() == "Onda del perfil":
            from numpy import abs as magnitude

            # El perfil guarda coeficientes, no PCM. La curva resume su magnitud por tramo.
            envelope = magnitude(matrix.astype(float)).mean(axis=1) / 127
            midline = height / 2
            chart.create_line(0, midline, width, midline, fill=BORDER)
            for direction in (-1, 1):
                points = [
                    coordinate
                    for index, amount in enumerate(envelope)
                    for coordinate in (index * width / (frames - 1), midline + direction * midline * amount)
                ]
                chart.create_line(*points, fill=SIGNAL, width=2)
            return
        dx, dy = width / frames, height / bands
        for frame, values in enumerate(matrix):
            for band, value in enumerate(values):
                strength = abs(float(value)) / 127
                tint = (187, 255, 102) if value >= 0 else (39, 186, 149)
                rgb = tuple(round(base + strength * (top - base))
                            for base, top in zip((11, 13, 13), tint))
                y = (bands - 1 - band) * dy
                chart.create_rectangle(frame * dx, y, (frame + 1) * dx, y + dy,
                                       fill="#%02x%02x%02x" % rgb, outline="")

    def _add_profile(self):
        from tkinter import ttk

        from core.voice_intent import DISCORD_STOP_SHARE_PHRASES, FOLLOWUP_CHOICES
        from core.wake_word import editable_commands, resolve_voice_action
        from tools.apps import installed_voice_names

        named_actions = voice_tas_actions()
        for parent, (_, choices) in FOLLOWUP_CHOICES.items():
            title = self._profile_name(parent)
            options = {f"{title} · Preguntar las opciones": parent}
            for child in dict.fromkeys(choices.values()):
                label = next(label for label, command in choices.items() if command == child)
                options[f"{label.capitalize()} · {title}"] = child
            named_actions.update(options)
        try:
            apps, games = installed_voice_names()
        except OSError:
            apps, games = (), ()
        catalog = sorted({
            *editable_commands(), *named_actions,
            *(f"abre {name}" for name in apps),
            *(f"juega a {title} en Steam" for title in games),
        }, key=str.casefold)
        groups = {}
        for label in catalog:
            target = named_actions.get(label, label)
            path = self._profile_group(resolve_voice_action(target) or target)
            for depth in range(1, len(path) + 1):
                groups.setdefault(" › ".join(path[:depth]), {})[label] = target
        groups = dict(sorted(groups.items()))

        dialog = tk.Toplevel(self.window)
        dialog.title("Zero · Añadir orden")
        apply_panel_opacity(dialog)
        style_caption(dialog)
        dialog.transient(self.window)
        dialog.configure(bg=PANEL)
        dialog.resizable(False, False)
        content = tk.Frame(dialog, bg=PANEL, padx=20, pady=18)
        content.pack(fill="both", expand=True)
        tk.Label(content, text="Añadir orden", bg=PANEL, fg=TEXT,
                 font=("Segoe UI", 16, "bold")).pack(anchor="w")
        tk.Label(content, text="Busca una orden o escribe una que Zero entienda.",
                 bg=PANEL, fg=MUTED).pack(anchor="w", pady=(2, 8))
        tk.Label(content, text="Acción padre", bg=PANEL, fg=MUTED).pack(anchor="w")
        group = ttk.Combobox(content, state="readonly", style="Zero.TCombobox",
                             values=("Todas las órdenes", *groups))
        group.current(0)
        apply_dropdown_opacity(group)
        group.pack(fill="x", pady=(2, 8))
        query = tk.StringVar(master=dialog)
        entry = tk.Entry(content, textvariable=query, bg=SURFACE, fg=TEXT, insertbackground=TEXT,
                         highlightbackground=BORDER, highlightcolor=SIGNAL, highlightthickness=1,
                         relief="flat", width=47, font=("Segoe UI", 11))
        entry.pack(fill="x", ipady=6)
        results = tk.Listbox(content, height=7, bg=BG, fg=TEXT, selectbackground=SURFACE,
                             selectforeground=SIGNAL, exportselection=False, relief="flat",
                             highlightthickness=0, font=("Segoe UI", 10))
        results.pack(fill="x", pady=(8, 0))
        error = tk.Label(content, bg=PANEL, fg=ERROR_COLOR, anchor="w", height=2, wraplength=340)
        error.pack(fill="x")

        def filter_catalog(*_):
            text = query.get().strip().casefold()
            results.delete(0, "end")
            for label in groups.get(group.get(), catalog):
                if all(word in label.casefold() for word in text.split()):
                    results.insert("end", label)
            error.configure(text="")

        def add(_event=None):
            indices = results.curselection()
            label = results.get(indices[0]) if indices else query.get().strip()
            target = named_actions.get(label, label)
            phrase = target.strip().casefold()
            command = phrase if phrase in DISCORD_STOP_SHARE_PHRASES else resolve_voice_action(target)
            if command is None:
                error.configure(text="Selecciona una orden de la lista o escribe una orden válida.")
                return
            dialog.destroy()
            self.open_command(command)
            self.record_button.focus_set()

        def select_group(_event):
            query.set("")

        group.bind("<<ComboboxSelected>>", select_group)
        query.trace_add("write", filter_catalog)
        filter_catalog()
        self._button(content, "Añadir", add, primary=True).pack(side="right")
        self._button(content, "Cancelar", dialog.destroy).pack(side="right", padx=(0, 8))
        dialog.bind("<Return>", add)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        results.bind("<Double-Button-1>", add)
        dialog.grab_set()
        entry.focus_set()

    def _delete_sample(self):
        from tkinter import messagebox

        from core import voice_acoustic, voice_profile

        index, target = self.sample_index, self.selected
        if not index or self.busy:
            return
        if not messagebox.askyesno(
            "Eliminar toma", f"¿Eliminar la muestra {index} de «{self._profile_name(target)}»?",
            parent=self.window,
        ):
            return
        try:
            if target in WAKE_PROFILE_LABELS:
                voice_profile.delete_sample(index - 1, wake_profile_path(target))
            else:
                voice_acoustic.delete_sample(target, index - 1)
        except (OSError, ValueError) as exc:
            self._finish(f"No pude eliminar la toma. {exc}", False)
            return
        if target not in WAKE_PROFILE_LABELS:
            self.pending_profiles.add(target)
        self._finish(f"Muestra {index} eliminada.", True)

    def _clear_acoustic(self):
        from tkinter import messagebox

        from core.voice_acoustic import clear_samples
        from core.voice_profile import clear_wake_samples

        target = self.selected
        if not messagebox.askyesno("Borrar muestras", f"¿Borrar las muestras de «{self._profile_name(target)}»?",
                                   parent=self.window):
            return
        try:
            if target in WAKE_PROFILE_LABELS:
                clear_wake_samples(wake_profile_path(target))
            else:
                clear_samples(target)
        except OSError:
            self.status.configure(text="No pude borrar las muestras.", fg=ERROR_COLOR)
            return
        if target not in WAKE_PROFILE_LABELS:
            self.pending_profiles.add(target)
        self._finish("Muestras borradas.", True)

    def _record_selected(self):
        if self.selected in WAKE_PROFILE_LABELS:
            level = f" en {WAKE_PROFILE_LABELS[self.selected].lower()}" if self.selected else ""
            self._run_diagnostic("wake_record", f"Di «Oye Zero» una vez{level}.")
        else:
            self._run_diagnostic("acoustic_record", "Di una vez la frase que quieras guardar.")

    def _select_calibration_input(self, usb_pnp):
        from core.wake_word import switch_listener_input

        if not self._begin("Cambiando la entrada de Zero…"):
            return
        result = queue.SimpleQueue()

        def worker():
            try:
                switch_listener_input(usb_pnp=usb_pnp)
                result.put((f"Entrada de Zero: {'USB PnP' if usb_pnp else 'habitual'}.", True))
            except Exception as exc:
                result.put((f"No pude cambiar la entrada de Zero: {exc}", False))

        def check():
            try:
                self._finish(*result.get_nowait())
            except queue.Empty:
                self.window.after(100, check)

        threading.Thread(target=worker, daemon=True).start()
        self.window.after(100, check)

    def _test_selected(self):
        if self.selected in WAKE_PROFILE_LABELS:
            level = f" en {WAKE_PROFILE_LABELS[self.selected].lower()}" if self.selected else ""
            self._run_diagnostic("wake_acoustic", f"Di «Oye Zero» una vez{level}.")
        else:
            self._run_diagnostic("acoustic_test", "Di una vez la frase que grabaste para esta orden.")

    def _test_transcription(self):
        if self.selected in WAKE_PROFILE_LABELS:
            self._run_diagnostic("wake", "Di «Oye Zero» para probar solo la transcripción.")
        else:
            self._run_diagnostic("command", "Di la orden completa para comprobar cómo la transcribe Zero.")

    def _begin(self, prompt):
        if self.busy:
            return False
        self.busy = True
        self.status.configure(text=prompt, fg=SIGNAL, height=2)
        self._refresh()
        return True

    def _finish(self, message, success):
        self.busy = False
        self._reload_profiles()
        self._refresh()
        self.status.configure(text=message, fg=SIGNAL if success else ERROR_COLOR,
                              height=0 if "\n" in message or "Moonshine=" in message else 2)

    def _run_diagnostic(self, mode, prompt):
        from core.voice_profile import WAKE_DIAGNOSTIC, wake_threshold
        from core.wake_word import LISTENER_STATUS

        if not self._begin(prompt):
            return
        WAKE_DIAGNOSTIC.start(mode, self.selected, threshold=wake_threshold(usb_pnp=LISTENER_STATUS.get("usb_pnp", False)))
        device = LISTENER_STATUS["device"] or "entrada sin confirmar"
        wake_label = WAKE_PROFILE_LABELS.get(self.selected)

        def check():
            result = WAKE_DIAGNOSTIC.poll()
            if result is None:
                self.window.after(120, check)
                return
            code, message = result
            self._finish(message, code == "detectada")
            if wake_label:
                log(f"Calibración de «Oye Zero»: perfil={wake_label} · {code}.")
            else:
                log(f"Calibración de voz: {code}. {message} Entrada: {device}.")

        self.window.after(120, check)


class DiscordTASEditor:
    """Captura puntos de Discord sin hacer clic en ellos."""

    def __init__(self, root):
        from core.discord_tas import STEPS, load_points

        self.window = tk.Toplevel(root)
        self.window.title("Zero · Editor TAS de Discord")
        apply_panel_opacity(self.window)
        self.window.geometry("+48+120")
        self.window.resizable(False, False)
        raise_then_normal(self.window)
        self.points = load_points()
        self.controls = []
        panel = tk.Frame(self.window, bg=PANEL, padx=24, pady=20)
        panel.pack(fill="both", expand=True)
        tk.Label(panel, text="TAS de Discord", bg=PANEL, fg=TEXT,
                 font=("Segoe UI", 18, "bold")).pack(anchor="w")
        tk.Label(panel, text="Abre Los Papus y deja visibles sus canales de voz.\n"
                             "Pulsa Marcar y pon el cursor sobre el objetivo sin hacer clic.",
                 justify="left", bg=PANEL, fg=MUTED, font=("Segoe UI", 10)).pack(anchor="w", pady=(4, 12))
        self.labels = {}
        for step in STEPS:
            row = tk.Frame(panel, bg=SURFACE, padx=10, pady=6)
            row.pack(fill="x", pady=3)
            title = "Servidor · Los Papus" if step == "servidor" else step.title()
            tk.Label(row, text=title, width=23, anchor="w", bg=SURFACE, fg=TEXT).pack(side="left")
            label = tk.Label(row, width=12, bg=SURFACE, fg=MUTED)
            label.pack(side="left")
            self.labels[step] = label
            self._refresh(step)
            button = tk.Button(row, text="Marcar", command=lambda key=step: self._mark(key),
                               bg=SIGNAL, fg=BG, relief="flat", padx=9)
            button.pack(side="right")
            self.controls.append(button)
        self.status = tk.Label(panel, text="Guarda el servidor y al menos un canal para activar el TAS.",
                               wraplength=380, height=3, justify="left", anchor="w", bg=PANEL, fg=MUTED)
        self.status.pack(fill="x")
        for channel in STEPS[1:]:
            button = tk.Button(panel, text=f"Verificar {channel.title()}", relief="flat",
                               command=lambda key=channel: self._verify(key))
            button.pack(side="left", padx=(0, 8))
            self.controls.append(button)
        self.window.update_idletasks()
        place(self.window, self.window.winfo_reqwidth(), self.window.winfo_reqheight(), 48, 120)
        self.window.lift()

    def _refresh(self, step):
        saved = step in self.points
        self.labels[step].configure(text="Guardado" if saved else "Sin marcar", fg=SIGNAL if saved else MUTED)

    def _mark(self, step):
        from core.discord_routine import _discord_window
        from core.discord_tas import capture_point, physical_pixels, save_points

        for button in self.controls:
            button.configure(state="disabled")

        def countdown(seconds):
            if seconds:
                self.status.configure(text=f"Coloca el cursor sobre {step.title()}… {seconds}", fg=SIGNAL)
                self.window.after(1000, lambda: countdown(seconds - 1))
                return
            try:
                import win32gui

                window = _discord_window()
                if window is None:
                    raise ValueError("Abre Discord de escritorio primero.")
                if step != "servidor" and not window.window_text().casefold().endswith("| los papus - discord"):
                    raise ValueError("Abre el servidor Los Papus antes de marcar el canal.")
                with physical_pixels():
                    point = capture_point(window.handle, win32gui.GetWindowRect(window.handle), *win32gui.GetCursorPos())
                updated = {**self.points, step: point}
                save_points(updated)
                self.points = updated
                self._refresh(step)
                self.status.configure(text=f"Punto de {step.title()} guardado.", fg=SIGNAL)
                sound("success")
            except Exception as exc:
                self.status.configure(text=str(exc), fg=ERROR_COLOR)
                sound("error")
            finally:
                for button in self.controls:
                    button.configure(state="normal")

        countdown(3)

    def _verify(self, channel):
        from core.discord_routine import _discord_window
        from core.discord_tas import physical_pixels, replay
        from tools.windows_control import force_foreground, foreground_window_state

        try:
            window = _discord_window()
            if window is None or channel not in self.points or "servidor" not in self.points:
                raise ValueError("Primero marca el servidor y ese canal.")
            force_foreground(window.window_text())
            with physical_pixels():
                bounds = foreground_window_state()[2]
                replay(self.points, channel, window.handle, bounds, preview=True)
        except Exception as exc:
            self.status.configure(text=str(exc), fg=ERROR_COLOR)
        else:
            self.status.configure(text=f"El punto de {channel.title()} coincide. No se hizo clic.", fg=SIGNAL)


TRACE_PREFIX = "Voz ["


def should_write_log(message: str) -> bool:
    """La traza de voz se guarda siempre que esté activa; el resto es opcional."""
    if message.startswith(TRACE_PREFIX):
        return True
    try:
        from core.app_settings import activity_log_enabled

        return activity_log_enabled()
    except Exception:
        return True


def log(message: str) -> None:
    if not should_write_log(message):
        return
    from core.log_files import append as append_log

    append_log(LOGS_DIR / "zero_ui.log", f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")


def http_json(path: str, payload: dict | None = None, headers: dict | None = None, timeout: float = 180, method: str | None = None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"{BASE_URL}{path}", data=data, method=method or ("POST" if data is not None else "GET")
    )
    request.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        request.add_header(key, value)

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            detail = json.loads(raw).get("detail", raw)
        except json.JSONDecodeError:
            detail = raw
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Sin conexión con ZERO ({exc.reason}).") from exc


def server_up() -> bool:
    try:
        http_json("/health", timeout=3)
        return True
    except Exception:
        return False


def ensure_server() -> str | None:
    from config import settings
    from core.on_demand_ai import ensure_local_ollama

    ensure_local_ollama(settings.ollama_base_url.replace("//localhost", "//127.0.0.1"))
    if server_up():
        return None

    python_exe = BASE_DIR / "venv313" / "Scripts" / "python.exe"
    if not python_exe.exists():
        python_exe = BASE_DIR / "venv312" / "Scripts" / "python.exe"
    if not python_exe.exists():
        python_exe = BASE_DIR / "venv" / "Scripts" / "python.exe"
    if not python_exe.exists():
        python_exe = Path(sys.executable)

    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    log(f"arrancando servidor con {python_exe}")
    subprocess.Popen(
        [
            str(python_exe),
            "-m",
            "uvicorn",
            "main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8000",
        ],
        cwd=str(BASE_DIR),
        creationflags=creation_flags,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    for _ in range(40):
        time.sleep(0.5)
        if server_up():
            log("servidor listo")
            return None
    return "El servidor no respondió después de 20 segundos."


class ZeroChat:
    def __init__(self, root: tk.Tk, background: bool = False, *, voice_enabled=True) -> None:
        from core.on_demand_ai import OnDemandAI
        from core.tas_hotkeys import TASHotkeys

        self.root = root
        self.voice_enabled = voice_enabled and os.name == "nt"
        self.events: queue.Queue = queue.Queue()
        self.busy = False
        self.task_id = None
        self.connected = False
        self.starting_backend = False
        self.pending_voice_command = None
        self.active_voice_command = None
        self.accept_voice_command = False
        self._handsfree = False
        self._app_profiles = []
        self._profile_exe = None
        self._profile_job = None
        self._last_order = ""
        self.text_prompt = None
        self.text_prompt_deadline = 0.0
        self.voice_prompt = None
        self.ai_mode = False
        self._ai = OnDemandAI()
        self._ai_busy = False
        self._ai_hud_pending = False
        self._ai_generation = 0
        self._ai_exchanges = []
        self._fortnite_busy = False
        self._music_generation = 0
        self._music_picker = None
        self._music_results = ()
        self._music_rows = {}
        self._music_covers = {}
        self._music_page = 0
        self._music_listen_until = 0.0
        self._music_hud_job = None
        self._discord_generation = 0
        self._discord_picker = None
        self._discord_destinations = ()
        self._discord_page = 0
        self._discord_listen_until = 0.0
        self._discord_hud_job = None
        self._ai_cancel = None
        self._ai_preview_time = 0.0
        self._shutdown_confirmation_until = 0.0
        self.phase = ""
        self.drag_offset = (0, 0)

        self._build()
        self.voice_session = threading.Event()
        self.voice_level = 0.0
        self.voice_popup = VoicePopup(
            root, self._user_closed_voice,
            lambda: self.voice_level if self.voice_session.is_set() else 0.0,
        )
        self._install_hotkey()
        self._tas_hotkey_run = None
        self._tas_hotkeys = TASHotkeys(lambda key, token: self.events.put(("tas_hotkey", key, token)))
        self._restore_tas_hotkeys()
        if self.voice_enabled:
            self._restore_push_to_talk()
        self.root.bind("<Destroy>", self._on_root_destroyed, add="+")
        self._drain_job = self.root.after(40, self._drain)
        try:
            from core import chat_history

            chat_history.begin_session()
        except Exception:
            pass
        self._app_profiles = self._load_app_profiles()
        self._watch_app_profiles()
        if self.voice_enabled and self._handsfree_wanted():
            self.root.after(1500, lambda: self._set_handsfree(True, announce=False))

        if not background:
            self._start_backend()

    @staticmethod
    def _handsfree_wanted():
        from core.app_settings import handsfree

        return handsfree()

    @staticmethod
    def _load_app_profiles():
        from core import app_profiles

        try:
            return app_profiles.load()
        except Exception:
            return []

    def _watch_app_profiles(self):
        """Aplica el perfil de la app en primer plano cada pocos segundos."""
        from core import app_profiles

        self._app_profiles = self._load_app_profiles()
        exe = app_profiles.foreground_process()
        if exe and exe != self._profile_exe:
            self._profile_exe = exe
            self._apply_app_profile(app_profiles.match(exe, self._app_profiles))
        interval = 8000 if self._app_profiles else 20000
        try:
            self._profile_job = self.root.after(interval, self._watch_app_profiles)
        except tk.TclError:
            self._profile_job = None

    def _apply_app_profile(self, profile):
        from core import app_profiles

        quiet = bool(profile and profile.get("quiet"))
        if QUIET["on"] != quiet:
            QUIET["on"] = quiet
            log(f"Perfil de app: avisos {'silenciados' if quiet else 'activados'}")
        if profile and profile.get("volume") is not None:
            level = profile["volume"]
            threading.Thread(target=app_profiles.set_volume, args=(level,), daemon=True).start()
        if profile:
            crash_log.note(f"perfil de app: {profile['label']}")

    def _set_handsfree(self, wanted, *, announce=True):
        """Activa o desactiva la escucha continua sin repetir «Oye Zero»."""
        from core.app_settings import save_settings

        wanted = bool(wanted)
        self._handsfree = wanted
        try:
            save_settings({"handsfree": wanted})
        except Exception:
            pass
        window = getattr(self, "_settings_window", None)
        if window is not None:
            try:
                if window.window.winfo_exists():
                    window.sync_handsfree(wanted)
            except tk.TclError:
                pass
        if not wanted:
            if announce:
                self._close_voice_session()
                self.voice_popup.hide()
            return
        self.accept_voice_command = True
        self.voice_session.set()
        if announce:
            sound("wake")
            self.voice_popup.show()
        self.voice_popup.update("Manos libres", "Di una orden; «cancela» para salir.", SIGNAL, mode="listen")

    def _set_discord_presence(self, wanted):
        """Activa o desactiva la tarjeta de «Escuchando Zero» en Discord."""
        if wanted:
            self._start_discord_presence()
        else:
            self._stop_discord_presence()

    def _toggle_mini_player(self):
        self._set_mini_player(bool(self.mini_player_enabled.get()))

    def sync_mini_player(self):
        """Abre el mini reproductor al arrancar si quedó activado."""
        from core.app_settings import mini_player

        wanted = mini_player()
        self.mini_player_enabled.set(wanted)
        self._set_mini_player(wanted, save=False)

    def _set_mini_player(self, wanted, *, save=True):
        from core.app_settings import save_settings

        wanted = bool(wanted)
        if save:
            try:
                save_settings({"mini_player": wanted})
            except OSError as exc:
                log(f"Mini reproductor: no pude guardar el ajuste ({exc})")
        if hasattr(self, "mini_player_enabled"):
            self.mini_player_enabled.set(wanted)
        window = getattr(self, "_settings_window", None)
        if window is not None:
            try:
                if window.window.winfo_exists():
                    window.sync_mini_player(wanted)
            except tk.TclError:
                pass
        if wanted:
            self._show_mini_player()
        else:
            self._close_mini_player()

    def _show_mini_player(self):
        players = [item for item in getattr(self, "_mini_players", []) if item.alive]
        if players:
            for player in players:
                player.show()
            return
        from core.app_settings import mini_player_monitors
        from core.mini_player import MiniPlayer

        wanted = mini_player_monitors()
        self._mini_players = []
        for position, monitor in enumerate(wanted):
            player = MiniPlayer(self.root, on_close=self._mini_player_closed,
                                monitor=monitor, with_pip=position == 0)
            self._mini_players.append(player)
        self._mini_player = self._mini_players[0] if self._mini_players else None
        log(f"Mini reproductor abierto en {len(self._mini_players)} monitor(es)")

    def _close_mini_player(self):
        players = getattr(self, "_mini_players", [])
        self._mini_players = []
        self._mini_player = None
        for player in players:
            player.close(notify=False)
        if players:
            log("Mini reproductor cerrado")

    def _mini_player_closed(self):
        self._mini_players = []
        self._mini_player = None
        self._set_mini_player(False)

    def _apply_mini_monitors(self):
        """Reabre las barras cuando cambias los monitores elegidos."""
        wanted = bool(self.mini_player_enabled.get())
        self._close_mini_player()
        if wanted:
            self._show_mini_player()

    def sync_discord_presence(self):
        """Arranca la tarjeta al abrir Zero si el ajuste está activado."""
        from core.app_settings import discord_presence

        self._set_discord_presence(discord_presence())

    def _start_discord_presence(self):
        from core.discord_presence import DiscordPresence
        from core.discord_rpc import linked_client_id

        if getattr(self, "_presence", None) is not None:
            return
        try:
            client_id = linked_client_id()
        except Exception as exc:
            log(f"Presencia de Discord: {exc}")
            return
        if not client_id:
            log("Presencia de Discord: vincula la aplicación de Discord en Configuración")
            return
        presence = DiscordPresence(client_id, log=log)
        presence.start()
        self._presence = presence
        log("Presencia de Discord activada")

    def _stop_discord_presence(self):
        presence, self._presence = getattr(self, "_presence", None), None
        if presence is not None:
            presence.stop()
            log("Presencia de Discord desactivada")

    def _on_root_destroyed(self, event) -> None:
        if event.widget is not self.root:
            return
        self._stop_discord_presence()
        self._close_mini_player()
        for job in (self._drain_job, self._activity_job):
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except tk.TclError:
                    pass
        self._drain_job = self._activity_job = None

    # ------------------------------------------------------------------ UI ---
    def _build(self) -> None:
        self._chat_opacity = window_opacity()
        self.root.attributes("-alpha", self._chat_opacity)
        self.root.overrideredirect(os.getenv("ZERO_WINDOWED") != "1")
        self.root.attributes("-topmost", True)
        self.root.configure(bg=BG)
        editor_theme(self.root)
        if not self.root.overrideredirect():
            style_caption(self.root)

        self._motion = motion_enabled()
        self._root_anim = lambda: None
        self._root_pose = None
        self._root_closing = False
        self._restart_requested = False
        self._activity_job = None
        self._compact = False
        self._chat_font_scale = chat_font_scale()
        self._font_width_scale = 0.0
        restore(self.root, "chat", 492, 620, anchor="bottom-right", margin=28,
                offset=(0, -16), min_width=360, min_height=380)
        remember(self.root, "chat")
        self.root.update_idletasks()
        self.home_x = self.root.winfo_x()
        self.home_y = self.root.winfo_y()

        shell = tk.Frame(self.root, bg=BG, highlightbackground=BORDER, highlightthickness=1)
        shell.pack(fill="both", expand=True)

        self.header = header = tk.Frame(shell, bg=PANEL, height=scale(75, self.root))
        header.pack(fill="x")
        header.pack_propagate(False)

        self.mark = mark = tk.Canvas(header, width=scale(44, self.root), height=scale(44, self.root),
                                     bg=PANEL, highlightthickness=0)
        mark.pack(side="left", padx=(scale(18, self.root), scale(11, self.root)))
        paint_mark(mark)
        self.identity = identity = tk.Frame(header, bg=PANEL)
        identity.pack(side="left")
        self.title_label = title = tk.Label(identity, text="ZERO", bg=PANEL, fg=TEXT,
                                            font=(DISPLAY_FONT, 23), padx=0, pady=0)
        title.pack(anchor="w")
        self.section_label = section = tk.Label(identity, text="Chat de escritorio", bg=PANEL, fg=MUTED,
                                                font=(MONO_FONT, 8), padx=0, pady=0)
        section.pack(anchor="w")

        self.root.protocol("WM_DELETE_WINDOW", self._hide_window)
        self.close_button = IconButton(header, paint_close, self._hide_window, hover=ERROR_COLOR)
        self.close_button.pack(side="right", padx=(2, 12))
        self.options_button = IconButton(header, paint_options, self._show_options)
        self.options_button.pack(side="right", padx=(2, 4))
        self.settings_button = IconButton(header, paint_settings, self._show_settings, hover=SIGNAL)
        self.settings_button.pack(side="right", padx=(2, 4))
        self.compact_button = IconButton(
            header, lambda canvas, color: paint_chevron(canvas, color, up=self._compact),
            self._toggle_compact,
        )
        self.compact_button.pack(side="right", padx=(2, 4))
        self.options_menu = tk.Menu(
            self.root, tearoff=False, bg=PANEL, fg=TEXT,
            activebackground=ACCENT, activeforeground=BG,
        )
        self.options_menu.add_command(label="Capturar pantalla", command=self._capture_screen)
        self.options_menu.add_command(label="Última evaluación", command=lambda: self._load_feedback("latest"))
        self.options_menu.add_command(label="Calibrar voz", command=self._show_voice_calibration)
        self.options_menu.add_command(label="Estado de Zero…", command=self._show_health)
        self.options_menu.add_command(label="Configuración…", command=self._show_settings)
        self.options_menu.add_command(label="Secuencias TAS…", command=self._show_tas_editor)
        self.options_menu.add_command(label="TAS de Discord…", command=self._show_discord_tas_editor)
        self.options_menu.add_command(label="Canales de voz de Discord…", command=self._open_discord_picker)
        self.options_menu.add_command(label="Abrir navegador de Zero…", command=self._show_browser)
        self.options_menu.add_command(label="Cerrar navegador de Zero", command=self._close_browser)
        from core.app_settings import mini_player as mini_player_enabled

        self.mini_player_enabled = tk.BooleanVar(value=mini_player_enabled())
        self.options_menu.add_checkbutton(
            label="Mini reproductor", variable=self.mini_player_enabled,
            command=self._toggle_mini_player,
        )
        self.options_menu.add_separator()
        self.options_menu.add_command(label="Reiniciar Zero", command=self._restart)
        self.options_menu.add_command(label="Salir de Zero", command=self.root.destroy)

        for widget in (header, mark, identity, title, section):
            widget.bind("<ButtonPress-1>", self._start_drag)
            widget.bind("<B1-Motion>", self._on_drag)
            widget.bind("<Double-Button-1>", lambda _event: self._toggle_compact())

        rule = tk.Frame(shell, bg=BORDER, height=2)
        rule.pack(fill="x")
        self.rule_bar = rule
        self.rule_glow = tk.Frame(rule, bg=ACCENT, width=98, height=2)
        self.rule_glow.place(x=0, y=0)

        workspace = tk.Frame(shell, bg=BG)
        workspace.pack(fill="both", expand=True)
        self.transcript = tk.Text(
            workspace, bg=BG, fg=TEXT, bd=0, wrap="word", padx=18, pady=16,
            font=("Segoe UI", 10), selectbackground=SELECT, selectforeground=TEXT,
            insertbackground=TEXT, state="disabled", cursor="arrow",
            width=1, height=1, highlightthickness=0,
        )
        scrollbar = ttk.Scrollbar(workspace, style="Zero.Vertical.TScrollbar", command=self.transcript.yview)

        def scroll(start, end):
            scrollbar.set(start, end)
            if float(start) > 0 or float(end) < 1:
                scrollbar.pack(side="right", fill="y", before=self.transcript)
            else:
                scrollbar.pack_forget()

        self.transcript.configure(yscrollcommand=scroll)
        self.transcript.pack(side="left", fill="both", expand=True)
        self.transcript.tag_configure(
            "author_user", foreground=ACCENT, spacing1=14, spacing3=3,
            background=USER_SURFACE, lmargin1=11, lmargin2=11, rmargin=10,
            font=(MONO_FONT, 8, "bold"),
        )
        self.transcript.tag_configure(
            "user", foreground=USER_COLOR, spacing3=7, background=USER_SURFACE,
            lmargin1=11, lmargin2=11, rmargin=10, font=("Segoe UI Semibold", 10),
        )
        self.transcript.tag_configure("author_assistant", foreground=BLUE, spacing1=15, spacing3=4,
                                      font=(MONO_FONT, 8, "bold"))
        self.transcript.tag_configure("assistant", foreground=TEXT, spacing2=2, spacing3=6)
        self.transcript.tag_configure("strong", font=("Segoe UI Semibold", 10))
        self.transcript.tag_configure("error", foreground=ERROR_COLOR, spacing1=4, spacing3=10)
        self.transcript.tag_configure("system", foreground=MUTED, spacing1=4, spacing3=8,
                                      font=("Segoe UI", 9))
        self.transcript.tag_configure("recalled", foreground=BORDER, spacing1=8, spacing3=8,
                                      justify="center", font=("Segoe UI", 8))
        for key, color in TASK_COLORS.items():
            self.transcript.tag_configure(f"task_{key}", foreground=color, spacing1=4, spacing3=6,
                                          font=("Segoe UI", 9, "bold"))
        self.transcript.mark_set("pending", "1.0")

        self._reflow = Debouncer(self.root, 80, self._apply_reflow)
        self.root.bind("<Configure>", self._on_root_configure, add="+")
        self.root.bind("<Control-MouseWheel>", self._zoom_chat)
        self._apply_chat_fonts()
        self._apply_reflow()

        self.welcome = tk.Frame(workspace, bg=BG, padx=18, pady=16)
        self.welcome.place(relwidth=1, relheight=1)
        shortcuts = tk.Frame(self.welcome, bg=BG)
        shortcuts.pack(side="bottom", fill="x", pady=(10, 0))
        for index, (label, command) in enumerate((
            ("Calibrar voz  ›", self._show_voice_calibration),
            ("Crear secuencia  ›", self._show_tas_editor),
        )):
            shortcuts.columnconfigure(index, weight=1, uniform="welcome")
            ttk.Button(shortcuts, text=label, command=command, style="Zero.TButton").grid(
                row=0, column=index, sticky="ew", padx=(0, 5) if index == 0 else (5, 0),
            )
        banner = tk.Canvas(self.welcome, bg=BG, height=130, highlightthickness=0, bd=0)
        banner.pack(fill="both", expand=True)
        banner_event = {"last": None}
        banner_paint = Debouncer(self.root, 40, lambda: paint_chat_banner(banner_event["last"]))

        def schedule_banner(event):
            banner_event["last"] = event
            banner_paint.schedule()

        banner.bind("<Configure>", schedule_banner)

        tk.Frame(shell, bg=BORDER, height=1).pack(fill="x")

        bottom = tk.Frame(shell, bg=PANEL)
        bottom.pack(fill="x")

        self.entry = tk.Text(
            bottom, height=2, width=1, bg=SURFACE, fg=MUTED, bd=0, wrap="word",
            padx=12, pady=9, font=("Segoe UI", 11), selectbackground=SELECT, selectforeground=TEXT,
            insertbackground=SIGNAL, highlightthickness=1, highlightbackground=BORDER,
            highlightcolor=SIGNAL, spacing1=0,
        )
        self.entry.pack(fill="x", padx=18, pady=(13, 6))
        self.entry.bind("<Return>", self._on_return)
        self.entry.bind("<Shift-Return>", lambda _event: None)
        self.entry.bind("<Key>", self._placeholder_clear)
        self.entry.bind("<FocusOut>", self._placeholder_restore)
        self._placeholder_active = True
        self.entry.insert("1.0", PLACEHOLDER)
        self.entry.focus_set()

        actions = tk.Frame(bottom, bg=PANEL)
        actions.pack(fill="x", padx=18, pady=(0, 9))

        status_box = tk.Frame(actions, bg=PANEL)
        status_box.pack(side="left", fill="x", expand=True)

        self.status = tk.Label(
            status_box, text="●  Conectando…", bg=PANEL, fg=MUTED,
            font=(MONO_FONT, 8), anchor="w",
        )
        self.status.pack(anchor="w")
        self.send_button = PillButton(actions, "Enviar", self._send, width=110, height=36)
        self.send_button.pack(side="right", pady=3)
        tk.Label(actions, text="Intro para enviar", bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 8)).pack(side="right", padx=(5, 11))
        self.send_button.set_enabled(False)

        grip = tk.Canvas(shell, width=scale(16, self.root), height=scale(16, self.root), bg=PANEL,
                         highlightthickness=0, bd=0, cursor="bottom_right_corner")
        grip.place(relx=1.0, rely=1.0, anchor="se")
        paint_grip(grip, SIGNAL)
        grip.bind("<B1-Motion>", self._resize)

        self._apply_compact(chat_compact(), save=False)
        follow_dpi(self.root, on_rescale=self._on_dpi_rescaled, should_slow=self._idle_slow)

    def _on_dpi_rescaled(self, _ratio):
        self._repaint_mark()
        self._apply_chat_fonts()
        self._apply_reflow()
        self._apply_compact(self._compact, save=False)

    def _idle_slow(self) -> bool:
        """Revisa el DPI menos a menudo si el overlay está oculto o hay batería."""
        from core.ui_layout import on_battery

        try:
            if self.root.state() == "withdrawn":
                return True
        except tk.TclError:
            return False
        return on_battery()

    def _repaint_mark(self):
        try:
            self.mark.delete("all")
            paint_mark(self.mark)
        except tk.TclError:
            pass

    def _toggle_compact(self):
        self._apply_compact(not self._compact)

    def _apply_compact(self, compact, *, save=True):
        """Pliega la cabecera a una barra fina para dejar más sitio al chat."""
        self._compact = bool(compact)
        try:
            if self._compact:
                self.mark.pack_forget()
                self.identity.pack_forget()
                self.header.configure(height=scale(44, self.root))
            else:
                self.mark.pack(side="left", padx=(scale(18, self.root), scale(11, self.root)),
                               before=self.close_button)
                self.identity.pack(side="left", before=self.close_button)
                self.header.configure(height=scale(75, self.root))
            self.compact_button._paint(MUTED)
        except (tk.TclError, AttributeError):
            return
        if save:
            try:
                save_settings({"chat_compact": self._compact})
            except OSError:
                pass

    def _placeholder_clear(self, event=None) -> None:
        if not self._placeholder_active:
            return
        if event is not None and event.keysym in {
            "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R",
            "Caps_Lock", "Up", "Down", "Left", "Right", "Home", "End",
        }:
            return "break" if event.keysym in {"Up", "Down", "Left", "Right"} else None
        self.entry.delete("1.0", "end")
        self.entry.configure(fg=TEXT)
        self._placeholder_active = False

    def _placeholder_restore(self, _event=None) -> None:
        if not self.entry.get("1.0", "end").strip():
            self.entry.delete("1.0", "end")
            self.entry.insert("1.0", PLACEHOLDER)
            self.entry.configure(fg=MUTED)
            self._placeholder_active = True

    # -------------------------------------------------------------- layout ---
    def _start_drag(self, event) -> None:
        self._root_anim()
        self._root_pose = None
        self._root_closing = False
        self.root.attributes("-alpha", self._chat_opacity)
        self.drag_offset = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def _on_drag(self, event) -> None:
        x = event.x_root - self.drag_offset[0]
        y = event.y_root - self.drag_offset[1]
        self.root.geometry(f"+{x}+{y}")

    def _resize(self, event) -> None:
        area = work_area(self.root)
        width = max(360, min(event.x_root - self.root.winfo_x(), area[2] - area[0]))
        height = max(372, min(event.y_root - self.root.winfo_y(), area[3] - area[1]))
        self.root.geometry(f"{width}x{height}")

    def _on_root_configure(self, event) -> None:
        if event.widget is self.root:
            self._reflow.schedule()

    def _apply_reflow(self) -> None:
        """Ajusta márgenes, burbujas y tamaño del texto al ancho real de la ventana."""
        try:
            width = max(300, self.root.winfo_width())
            margin = max(9, min(24, round(width * 0.030)))
            self.transcript.tag_configure("author_user", lmargin1=margin, lmargin2=margin)
            self.transcript.tag_configure("user", lmargin1=margin, lmargin2=margin)
            self.transcript.configure(padx=max(12, min(20, round(width * 0.036))))
            self._apply_chat_fonts(width)
        except tk.TclError:
            pass

    def _apply_chat_fonts(self, width=None) -> None:
        forced = width is None
        width = width if width is not None else self.root.winfo_width()
        if width <= 1:
            width = CHAT_BASE_WIDTH
        # Ventana más pequeña, letra más pequeña (y al revés), con límites.
        responsive = min(1.35, max(0.76, width / CHAT_BASE_WIDTH))
        if not forced and abs(responsive - self._font_width_scale) < 0.02:
            return
        self._font_width_scale = responsive
        factor = ui_factor(self.root) * self._chat_font_scale / 100 * responsive

        def point(value):
            # Tamaño negativo = píxeles: así el zoom y el DPI se recalculan sin caché.
            return -max(7, round(value * 4 / 3 * factor))

        self.transcript.configure(font=("Segoe UI", point(10)))
        self.transcript.tag_configure("author_user", font=(MONO_FONT, point(8), "bold"))
        self.transcript.tag_configure("author_assistant", font=(MONO_FONT, point(8), "bold"))
        self.transcript.tag_configure("user", font=("Segoe UI Semibold", point(10)))
        self.transcript.tag_configure("strong", font=("Segoe UI Semibold", point(10)))
        self.transcript.tag_configure("system", font=("Segoe UI", point(9)))
        self.transcript.tag_configure("recalled", font=("Segoe UI", point(8)))
        for key in TASK_COLORS:
            self.transcript.tag_configure(f"task_{key}", font=("Segoe UI", point(9), "bold"))
        entry = getattr(self, "entry", None)
        if entry is not None:
            try:
                entry.configure(font=("Segoe UI", point(10)))
            except tk.TclError:
                pass

    def _zoom_chat(self, event):
        step = 5 if event.delta > 0 else -5
        value = min(160, max(70, self._chat_font_scale + step))
        if value != self._chat_font_scale:
            self._chat_font_scale = value
            self._apply_chat_fonts()
            try:
                save_settings({"chat_font_scale": value})
            except OSError:
                pass
            self.status.configure(text=f"Texto del chat al {value} %", fg=MUTED)
        return "break"

    def _show_options(self):
        self.options_menu.entryconfigure(0, state="normal" if self.connected and not self.busy else "disabled")
        self.options_menu.entryconfigure(1, state="normal" if self.connected and not self.busy else "disabled")
        show_menu_dropdown(self.options_button, self.options_menu)

    # ------------------------------------------------------------- backend ---
    def _start_backend(self) -> None:
        if self.connected or self.starting_backend:
            return
        self.starting_backend = True
        threading.Thread(target=self._prepare_backend, daemon=True).start()

    def _prepare_backend(self) -> None:
        try:
            error = ensure_server()
        except OSError as exc:
            error = str(exc)
        self.events.put(("ready", error))

    def _install_hotkey(self) -> None:
        def listen() -> None:
            try:
                user32 = ctypes.windll.user32
                # Se registra dentro de este hilo: WM_HOTKEY se entrega a la cola
                # del hilo que registra, y la principal la consume Tk (por eso no
                # llegaba nunca si se registraba desde __init__).
                options = (
                    (0x0001 | 0x0002, "Ctrl+Alt+Z"),   # ALT | CONTROL
                    (0x0002 | 0x0004, "Ctrl+Shift+Z"),  # CONTROL | SHIFT
                )
                active = None
                for mods, label in options:
                    if user32.RegisterHotKey(None, 1, mods, ord("Z")):
                        active = label
                        break
                if active is None:
                    log("atajo Ctrl+Alt+Z no disponible")
                    self.root.after(0, self._hotkey_unavailable)
                    return
                log(f"atajo {active} activo")

                message = ctypes.wintypes.MSG()
                while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                    if message.message == 0x0312:
                        self.root.after(0, self._toggle_visibility)
                    elif message.message == 0x0012:  # WM_QUIT
                        break
                user32.UnregisterHotKey(None, 1)
            except Exception as exc:  # pragma: no cover - depende de Windows
                log(f"hotkey: {exc}")

        threading.Thread(target=listen, daemon=True).start()

    def _hotkey_unavailable(self) -> None:
        """Sin atajo no habría forma de abrir la ventana oculta: se muestra ya."""
        if self.root.state() == "withdrawn":
            self._show_window()

    def _toggle_visibility(self) -> None:
        if self.root.state() == "withdrawn" or self._root_closing:
            self._show_window()
        else:
            self._hide_window()

    def _animate_root(self, x, y, alpha, duration, on_done=None) -> None:
        self._root_anim()
        start_x, start_alpha = self._root_pose or (self.root.winfo_x(), 1.0)
        draw_window = chat_window_painter(self.root)

        def paint(progress):
            current_x = start_x + (x - start_x) * progress
            current_alpha = start_alpha + (alpha - start_alpha) * progress
            self._root_pose = current_x, current_alpha
            draw_window(current_x, y, current_alpha * self._chat_opacity)

        def finish():
            self.root.geometry(f"+{x}+{y}")
            self.root.attributes("-alpha", alpha * self._chat_opacity)
            self._root_pose = None
            if on_done is not None:
                on_done()

        self._root_anim = animate_frames(self.root, duration, paint, motion=self._motion, on_done=finish)

    def _show_tas_editor(self):
        from core.tas_editor import TASEditor

        editor = getattr(self, "_tas_editor", None)
        if editor is not None and editor.window.winfo_exists():
            editor.window.lift()
            return
        self._tas_editor = TASEditor(
            self.root, self._execute_saved_tas, self._show_voice_calibration, self._tas_hotkeys,
        )

    def _restore_tas_hotkeys(self):
        from core.tas_sequences import load_sequences

        try:
            sequences = load_sequences()
        except ValueError as exc:
            log(str(exc))
            return
        for key, sequence in sequences.items():
            if hotkey := sequence.get("hotkey"):
                try:
                    with self._tas_hotkeys.change(key, hotkey):
                        pass
                except ValueError as exc:
                    log(f"Atajo TAS de {sequence['name']}: {exc}")

    def _run_tas_hotkey(self, key, token):
        from core.tas_sequences import find_sequence, sequence_command

        editor = getattr(self, "_tas_editor", None)
        if self._tas_hotkey_run is not None or self.busy or (editor is not None and editor.pending):
            return
        try:
            _, sequence = find_sequence(key)
        except ValueError as exc:
            self._append(str(exc), "error")
            sound("error")
            return
        if not sequence or not self._tas_hotkeys.matches(key, token, sequence.get("hotkey")):
            return

        run = self._tas_hotkey_run = object()
        self._tas_hotkey_waiting = False
        self._close_voice_session()
        self.voice_popup.suspend()
        self._append(f"{sequence['hotkey']} · {sequence['name']}", "system")

        def execute():
            try:
                message = self._execute_saved_tas(
                    sequence_command(key), lambda phase: self.events.put(("tas_hotkey_progress", run, phase)),
                )
            except (OSError, RuntimeError, ValueError, KeyError) as exc:
                self.events.put(("tas_hotkey_done", str(exc), True))
            else:
                self.events.put(("tas_hotkey_done", message, False))

        threading.Thread(target=execute, name="zero-tas-shortcut", daemon=True).start()

    @staticmethod
    def _execute_saved_tas(command, progress=None):
        if not server_up() and (error := ensure_server()):
            raise RuntimeError(error)
        task_id = uuid.uuid4().hex
        done = threading.Event()

        def watch():
            while not done.wait(0.2):
                try:
                    phase = http_json(f"/tasks/{task_id}", timeout=2).get("phase")
                    if phase and progress:
                        progress(phase)
                except (OSError, RuntimeError, ValueError):
                    pass

        if progress:
            threading.Thread(target=watch, daemon=True).start()
        try:
            payload = http_json("/chat", {
                "message": command, "session_id": "tas-editor",
                "mode": "agent", "task_id": task_id,
            }, timeout=170)
        finally:
            done.set()
        return payload["assistant_response"]

    def _show_discord_tas_editor(self):
        editor = getattr(self, "_discord_tas_editor", None)
        if editor is not None and editor.window.winfo_exists():
            editor.window.lift()
            return
        self._discord_tas_editor = DiscordTASEditor(self.root)

    def _show_settings(self, command=None):
        settings = getattr(self, "_settings_window", None)
        if settings is None or not settings.window.winfo_exists():
            settings = self._settings_window = SettingsWindow(
                self.root, self._show_tas_editor, self.voice_popup.set_style, self._show_voice_calibration,
                self._apply_window_opacity,
                on_push_to_talk=self._save_push_to_talk if self.voice_enabled else None,
                on_restart=self._restart,
                on_handsfree=self._set_handsfree,
                on_discord_presence=self._set_discord_presence,
                on_mini_player=self._set_mini_player,
                on_mini_monitors=self._apply_mini_monitors,
                open_channels=self._open_discord_picker,
            )
        settings.show_voice_action(command)

    def _restore_push_to_talk(self):
        from core.tas_hotkeys import PUSH_TO_TALK_ID, normalize_hotkey
        from core.voice_settings import read_settings

        try:
            hotkey = normalize_hotkey(read_settings()["push_to_talk"], push_to_talk=True)
            if hotkey:
                with self._tas_hotkeys.change(PUSH_TO_TALK_ID, hotkey):
                    pass
        except ValueError as exc:
            log(f"Pulsar para hablar: {exc}")

    def _save_push_to_talk(self, value):
        from core.tas_hotkeys import PUSH_TO_TALK_ID, normalize_hotkey
        from core.voice_settings import read_settings, save_settings

        hotkey = normalize_hotkey(value, push_to_talk=True)
        with self._tas_hotkeys.change(PUSH_TO_TALK_ID, hotkey):
            save_settings({**read_settings(), "push_to_talk": hotkey})
        return hotkey

    def _apply_window_opacity(self):
        from core.editor_style import refresh_window_opacity

        self._chat_opacity = window_opacity()
        multiplier = self._root_pose[1] if self._root_pose is not None else 1.0
        self.root.attributes("-alpha", multiplier * self._chat_opacity)
        self.voice_popup.refresh_opacity()
        refresh_window_opacity(self.root)

    def _show_voice_calibration(self, command=None):
        from core.voice_intent import SHOW_OPERA_TRACK

        calibration = getattr(self, "_voice_calibration", None)
        if calibration is None or not calibration.window.winfo_exists():
            calibration = self._voice_calibration = VoiceCalibration(
                self.root, open_music=lambda: self._run_opera_action(SHOW_OPERA_TRACK),
            )
        if command:
            calibration.open_command(command)
        calibration.window.lift()
        calibration.profile_list.focus_set()

    def _show_logs(self):
        viewer = getattr(self, "_log_viewer", None)
        if viewer is not None and viewer.window.winfo_exists():
            viewer.window.lift()
            return
        self._log_viewer = LogViewer(self.root)

    def _show_health(self):
        from core.wake_word import LISTENER_STATUS

        window = tk.Toplevel(self.root)
        window.title("Zero · Estado")
        apply_panel_opacity(window)
        window.configure(bg=PANEL)
        fit(window, 480, 300, anchor="center", min_width=360, min_height=240)
        panel = tk.Frame(window, bg=PANEL, padx=20, pady=18)
        panel.pack(fill="both", expand=True)
        tk.Label(panel, text="Estado de Zero", bg=PANEL, fg=TEXT,
                 font=("Segoe UI", 18, "bold")).pack(anchor="w")
        status = tk.Label(panel, text="Comprobando…", bg=PANEL, fg=TEXT, justify="left",
                          anchor="nw", wraplength=430, font=("Segoe UI", 10))
        status.pack(fill="both", expand=True, pady=12)
        result = queue.SimpleQueue()

        def worker():
            voice = LISTENER_STATUS.copy()
            if os.getenv("ZERO_VOICE", "1") == "0" or "--no-voice" in sys.argv:
                microphone = "desactivado"
            elif voice["state"] == "escuchando":
                microphone = f"escuchando en {voice['device']}"
            else:
                microphone = voice["error"] or voice["state"]
            try:
                health = http_json("/health", timeout=4)["health"]
                message = (f"Micrófono: {microphone}\nServidor: disponible\n"
                           f"Modelo local: {health.get('ollama_local', 'sin datos')}\n"
                           f"DeepSeek: {health.get('deepseek_api', 'sin datos')}\n"
                           f"Memoria: {health.get('sqlite', 'sin datos')}")
            except (OSError, RuntimeError, KeyError, ValueError):
                message = f"Micrófono: {microphone}\nServidor: no responde."
            result.put(message)

        def poll():
            try:
                status.configure(text=result.get_nowait())
            except queue.Empty:
                if window.winfo_exists():
                    window.after(100, poll)

        tk.Button(panel, text="Probar activación", command=self._show_voice_calibration,
                  bg=SIGNAL, fg=BG, relief="flat", padx=12, pady=6).pack(anchor="w")
        threading.Thread(target=worker, daemon=True).start()
        window.after(100, poll)

    def _show_window(self) -> None:
        if not self._ai_hud_pending:
            self._close_voice_session()
            self.voice_popup.suspend()
        x = getattr(self, "_parked_x", self.home_x)
        y = getattr(self, "_parked_y", self.home_y)
        reopening = self._root_closing
        self._root_closing = False
        if self.root.state() == "withdrawn":
            start_x, alpha = (x + CHAT_ENTER_OFFSET, 0.10) if self._motion else (x, 1.0)
            self._root_pose = start_x, alpha
            self.root.geometry(f"+{start_x}+{y}")
            self.root.attributes("-alpha", alpha * self._chat_opacity)
            self.root.deiconify()
            self.root.lift()
            self.entry.focus_force()
            # Prepara el contenido una vez antes de empezar a mover la ventana.
            self.root.update_idletasks()
            sound("open")
            self._animate_root(x, y, 1.0, CHAT_ENTER_MS)
        else:
            self.root.lift()
            self.entry.focus_force()
            if reopening:
                self._animate_root(x, y, 1.0, CHAT_ENTER_MS)
        self._start_backend()
        log("overlay mostrado")

    def _restart(self) -> None:
        """Cierra esta instancia; main() arranca otra con los mismos argumentos."""
        self._restart_requested = True
        self.root.destroy()

    def _hide_window(self) -> None:
        if self.root.state() == "withdrawn" or self._root_closing:
            return
        if self._root_pose is None:
            self._parked_x = self.root.winfo_x()
            self._parked_y = self.root.winfo_y()
        x = getattr(self, "_parked_x", self.home_x)
        y = getattr(self, "_parked_y", self.home_y)
        self._root_closing = True

        def finish():
            self.root.withdraw()
            self._root_closing = False

        self._animate_root(x + 48, y, 0.0, 240, on_done=finish)
        sound("close")
        log("overlay oculto")

    def _start_activity(self) -> None:
        if self._activity_job is not None or not self._motion:
            return
        self._activity_started = time.monotonic()
        self._animate_activity()

    def _stop_activity(self) -> None:
        if self._activity_job is not None:
            try:
                self.root.after_cancel(self._activity_job)
            except tk.TclError:
                pass
            self._activity_job = None
        try:
            self.rule_glow.place_configure(x=0)
        except tk.TclError:
            pass

    def _animate_activity(self) -> None:
        try:
            visible = self.root.state() != "withdrawn"
            if visible:
                width = max(160, self.rule_bar.winfo_width())
                phase = (time.monotonic() - self._activity_started) % 1.35 / 1.35
                self.rule_glow.place_configure(x=round(phase * (width + 98)) - 98)
            self._activity_job = self.root.after(FRAME_MS if visible else 500, self._animate_activity)
        except tk.TclError:
            self._activity_job = None

    # ------------------------------------------------------------ messages ---
    def _append(self, text: str, tag: str, links=(), *, remember=True) -> None:
        if remember and tag in {"user", "assistant", "error"}:
            self._remember(text, tag)
        if self.welcome.winfo_manager():
            self.welcome.place_forget()
        self.transcript.configure(state="normal")
        if self.transcript.index("end-1c") != "1.0" and self.transcript.get("end-2c", "end-1c") != "\n":
            self.transcript.insert("end", "\n")
        author = {"user": "TÚ", "assistant": "ZERO"}.get(tag)
        if author:
            self.transcript.insert("end", f"{author}\n", f"author_{tag}")
        cursor = 0
        verified = [url for url in links if urlsplit(url).scheme in {"http", "https"}]
        if verified:
            pattern = "|".join(map(re.escape, sorted(verified, key=len, reverse=True)))
            for match in re.finditer(pattern, text):
                self._insert_text(text[cursor:match.start()], tag)
                self._insert_link(match.group(), lambda value=match.group(): self._submit(f"Abre {value}", "agent"))
                cursor = match.end()
        self._insert_text(text[cursor:], tag)
        if tag == "user":
            self.transcript.insert("end", "\n", "user")
        self.transcript.configure(state="disabled")
        self._trim_transcript()
        self.transcript.see("end")

    MAX_TRANSCRIPT_LINES = 2400

    def _remember(self, text, tag) -> None:
        """Guarda el mensaje para el historial si está activado."""
        try:
            from core import chat_history
            from core.app_settings import chat_history_enabled

            if chat_history_enabled():
                role = {"user": "TÚ", "assistant": "ZERO", "error": "ERROR"}[tag]
                chat_history.add(role, text, kind=tag)
        except Exception:
            pass

    def _record_usage(self, *, kind="orden", ok=True, ms=None) -> None:
        """Anota la orden en las métricas de uso (silencioso si falla)."""
        try:
            from core import usage_stats

            command = getattr(self, "_last_order", "") if kind == "orden" else ""
            usage_stats.record(command, kind=kind, ok=ok, ms=ms)
        except Exception:
            pass

    def _trim_transcript(self) -> None:
        """Recorta el historial viejo para que el chat no se vuelva lento."""
        try:
            lines = int(self.transcript.index("end-1c").split(".")[0])
        except (tk.TclError, ValueError):
            return
        excess = lines - self.MAX_TRANSCRIPT_LINES
        if excess <= 200:
            return
        self.transcript.configure(state="normal")
        self.transcript.delete("1.0", f"{excess + 1}.0")
        self.transcript.configure(state="disabled")

    def _insert_text(self, text, tag, *, at="end"):
        if tag != "assistant":
            self.transcript.insert(at, text, tag)
            return
        for index, fragment in enumerate(re.split(r"\*\*([^*\n]+)\*\*", text)):
            self.transcript.insert(at, fragment, (tag, "strong") if index % 2 else tag)

    def _insert_link(self, label, callback):
        tag = f"link_{len(self.transcript.tag_names())}"
        self.transcript.tag_configure(tag, foreground=SIGNAL, underline=True)
        self.transcript.tag_bind(tag, "<Button-1>", lambda _event: callback())
        self.transcript.tag_bind(tag, "<Enter>", lambda _event: self.transcript.configure(cursor="hand2"))
        self.transcript.tag_bind(tag, "<Leave>", lambda _event: self.transcript.configure(cursor="arrow"))
        self.transcript.insert("end", label, tag)

    def _load_feedback(self, response_id):
        path = f"/feedback/{quote(SESSION_ID, safe='')}/{response_id}"
        def load():
            try:
                self.events.put(("feedback", http_json(path, timeout=10)))
            except Exception as exc:
                self.events.put(("feedback_error", str(exc)))
        threading.Thread(target=load, daemon=True).start()

    def _feedback_dialog(self, feedback):
        window = tk.Toplevel(self.root)
        window.title("Feedback de la tarea")
        apply_panel_opacity(window)
        window.transient(self.root)
        window.configure(bg=PANEL)
        panel = tk.Frame(window, bg=PANEL, padx=16, pady=16)
        panel.pack(fill="both", expand=True)
        tk.Label(panel, text=feedback["response"][:220], wraplength=350, justify="left", bg=PANEL, fg=TEXT).pack(anchor="w")
        rating = tk.StringVar(value=feedback.get("rating") or "")
        choices = tk.Frame(panel, bg=PANEL)
        choices.pack(anchor="w", pady=8)
        for value, label in FEEDBACK_LABELS.items():
            tk.Radiobutton(choices, text=label, variable=rating, value=value, bg=PANEL, fg=TEXT,
                           activebackground=PANEL, activeforeground=ACCENT, selectcolor=SURFACE).pack(side="left")
        tk.Label(panel, text="Nota o corrección (opcional)", bg=PANEL, fg=MUTED).pack(anchor="w")
        note = tk.Text(panel, height=4, width=42, wrap="word", bg=SURFACE, fg=TEXT,
                       insertbackground=ACCENT, bd=0, padx=8, pady=7)
        note.pack(fill="x")
        note.insert("1.0", feedback.get("note", ""))
        status = tk.Label(panel, wraplength=350, bg=PANEL, fg=SIGNAL)
        status.pack(anchor="w", pady=6)
        actions = tk.Frame(panel, bg=PANEL)
        actions.pack(anchor="w")

        def save(remember=None):
            text = note.get("1.0", "end").strip()
            if remember is None:
                remember = feedback["remember"] and text == feedback["note"]
            if remember and not text:
                status.configure(text="Escribe una corrección para recordar.")
                return
            if len(text) > 1000:
                status.configure(text="La nota admite hasta 1000 caracteres.")
                return
            path = f"/feedback/{quote(SESSION_ID, safe='')}/{feedback['response_id']}"
            payload = {"rating": rating.get() or None, "note": text, "remember": remember}
            for button in actions.winfo_children():
                button.configure(state="disabled")
            status.configure(text="Guardando…")
            def worker():
                try:
                    result = http_json(path, payload, timeout=10, method="PUT")
                    self.events.put(("feedback_saved", window, actions, status, feedback, result, None))
                except Exception as exc:
                    self.events.put(("feedback_saved", window, actions, status, feedback, None, str(exc)))
            threading.Thread(target=worker, daemon=True).start()

        for label, command, primary in (
            ("Guardar", save, True),
            ("Recordar corrección", lambda: save(True), False),
            ("Dejar de recordar", lambda: save(False), False),
        ):
            tk.Button(
                actions, text=label, command=command, bg=ACCENT if primary else SURFACE,
                fg=BG if primary else TEXT, activebackground=SIGNAL, activeforeground=BG,
                relief="flat", padx=8, pady=5,
            ).pack(side="left", padx=(0, 5))
        if feedback["remember"]:
            status.configure(text="Zero recuerda esta corrección.")

    def _on_return(self, event):
        if event.state & 0x0001:  # Shift
            return None
        self._send()
        return "break"

    def _send(self) -> None:
        if self.busy or self._placeholder_active:
            return
        message = self.entry.get("1.0", "end").strip()
        if not message:
            return

        from core.voice_intent import (
            AI_EXPLAIN_WINDOW, AI_MODE_OFF, AI_MODE_ON, ai_command,
            CLOSE_PHRASES, DISCORD_CALL_CONTROLS, DISCORD_CHANNEL_PICKER, DISCORD_MUSIC_PROMPT, FOLLOWUP_CHOICES,
            OPEN_DISCORD_SHARE, STOP_DISCORD_SHARE,
            OPERA_TRACK_ACTIONS, PLAY_DISCORD_TRACK, PLAY_OPERA_MUSIC, PLAY_OPERA_TRACK, MUSIC_MORE,
            music_choice, requested_discord_track, requested_track,
            TOGGLE_PRESENCE, SHUTDOWN_ANSWERS, WINDOWS_DEVICE_COMMANDS, WINDOWS_SHUTDOWN, discord_call_command, followup_answer,
            local_answer, normalize, resolve_command,
        )

        if normalize(message).strip(" .") == "abre fortnite":
            self.entry.delete("1.0", "end")
            self._append(message, "user")
            self._open_fortnite()
            return

        ai_action = ai_command(message)
        if ai_action:
            self.entry.delete("1.0", "end")
            self._append(message, "user")
            if ai_action == AI_EXPLAIN_WINDOW:
                self._ask_ai(message, window=True)
            else:
                self._set_ai_mode(ai_action == AI_MODE_ON)
            return
        command = resolve_command(message, exact_only=True)
        if command == TOGGLE_PRESENCE:
            self.entry.delete("1.0", "end")
            self._append(message, "user")
            self._run_presence_mode()
            return
        if getattr(self, "_music_picker", None) is not None:
            plain = normalize(message).strip(" .")
            if plain == MUSIC_MORE:
                self.entry.delete("1.0", "end")
                self._append(message, "user")
                self._music_next_page(voice=False)
                return
            if plain in CLOSE_PHRASES:
                self.entry.delete("1.0", "end")
                self._append(message, "user")
                self._close_music_picker()
                return
        if getattr(self, "_discord_picker", None) is not None:
            plain = normalize(message).strip(" .")
            if plain == MUSIC_MORE:
                self.entry.delete("1.0", "end")
                self._append(message, "user")
                self._discord_next_page(voice=False)
                return
            if plain in CLOSE_PHRASES:
                self.entry.delete("1.0", "end")
                self._append(message, "user")
                self._close_discord_picker()
                return
        if (choice := music_choice(message)) is not None:
            self.entry.delete("1.0", "end")
            self._append(message, "user")
            if getattr(self, "_discord_picker", None) is not None:
                self._choose_discord(choice)
            else:
                self._choose_music(choice)
            return
        if title := requested_discord_track(message):
            music_command = PLAY_DISCORD_TRACK + title
        elif command in OPERA_TRACK_ACTIONS or command == PLAY_OPERA_MUSIC:
            music_command = command
        elif title := requested_track(message):
            music_command = PLAY_OPERA_TRACK + title
        else:
            music_command = None
        if music_command:
            self.entry.delete("1.0", "end")
            self._append(message, "user")
            self._run_opera_action(music_command)
            return
        if command == DISCORD_CHANNEL_PICKER:
            self.entry.delete("1.0", "end")
            self._append(message, "user")
            self._open_discord_picker()
            return
        if command == DISCORD_MUSIC_PROMPT:
            self.entry.delete("1.0", "end")
            self._append(message, "user")
            self._append("Escribe «Pon en Discord la canción» seguido del título.", "system")
            return
        if self.ai_mode and not self.text_prompt:
            from core.fast_actions import looks_like_action

            if not command and not looks_like_action(message):
                self.entry.delete("1.0", "end")
                self._ask_ai(message)
                return
        if not self.connected:
            return
        self.entry.delete("1.0", "end")
        share_command = command
        if share_command == WINDOWS_SHUTDOWN or share_command in SHUTDOWN_ANSWERS:
            self._append(message, "user")
            self._append("Para apagar la PC, activa Zero por voz y responde a su confirmación.", "system")
            return
        if share_command in WINDOWS_DEVICE_COMMANDS:
            self._append(message, "user")
            self._change_windows_device(*WINDOWS_DEVICE_COMMANDS[share_command])
            return
        if share_command in {OPEN_DISCORD_SHARE, STOP_DISCORD_SHARE} or share_command in DISCORD_CALL_CONTROLS:
            self._append(message, "user")
            self._open_screen_share(stop=share_command == STOP_DISCORD_SHARE,
                                    call_action=DISCORD_CALL_CONTROLS.get(share_command))
            return
        reply = local_answer(message)
        if reply:
            self._append(message, "user")
            self._append(reply, "system")
            sound("success")
            return
        prompt = discord_call_command(message) or normalize(message).strip(" .")
        if prompt in FOLLOWUP_CHOICES:
            self.text_prompt = prompt
            self.text_prompt_deadline = time.monotonic() + 30
            self._append(message, "user")
            self._append(FOLLOWUP_CHOICES[prompt][0], "system")
            sound("question")
            return
        mode = "chat"
        if self.text_prompt is not None and time.monotonic() < self.text_prompt_deadline:
            answer = followup_answer(self.text_prompt, message)
            if answer:
                message = answer
                mode = "agent"
            else:
                self._append(message, "user")
                self._append(FOLLOWUP_CHOICES[self.text_prompt][0], "system")
                sound("question")
                return
        self.text_prompt = None
        self._submit(message, mode)

    def _submit(self, message, mode, *, voice=False):
        if self.busy or not self.connected:
            return
        crash_log.note(f"orden ({'voz' if voice else 'texto'}): {message[:120]}")
        self._last_order = message
        self._order_voice = voice
        self._append(message, "user")
        self.busy = True
        self.active_voice_command = message if voice else None
        if voice:
            from core.tas_sequences import parse_command
            from core.voice_intent import DISCORD_CALL, discord_call_command

            destination = discord_call_command(message)
            if parse_command(message) or (destination and destination != DISCORD_CALL):
                self.voice_popup.suspend()
        log(f"orden enviada: {' '.join(message.split())[:120]}")
        self.task_id = uuid.uuid4().hex
        self.phase = "Preparando la respuesta"
        self.action_active = False
        self.status.configure(text="●  En curso", fg=YELLOW)
        self.send_button.set_enabled(False, "…")
        self.send_button._command = self._stop
        self._append_pending()
        self._start_activity()
        sound("ack" if voice else "start")

        done = threading.Event()
        threading.Thread(target=self._watch_progress, args=(self.task_id, done), daemon=True).start()
        threading.Thread(target=self._ask, args=(message, mode, self.task_id, done), daemon=True).start()

    def _watch_progress(self, task_id, done):
        while not done.is_set():
            try:
                phase = http_json(f"/tasks/{task_id}", timeout=2).get("phase")
                if phase:
                    self.events.put(("progress", task_id, phase))
            except (OSError, RuntimeError, ValueError):
                pass
            done.wait(0.35)

    def _stop(self):
        task_id = self.task_id
        if not task_id:
            return
        self.send_button.set_enabled(False, "Deteniendo")

        def worker():
            try:
                result = http_json(f"/tasks/{task_id}/stop", {}, timeout=3)
                self.events.put(("stop_requested", task_id, result.get("stopping")))
            except (OSError, RuntimeError, ValueError):
                self.events.put(("stop_requested", task_id, False))

        threading.Thread(target=worker, daemon=True).start()

    def _append_pending(self) -> None:
        self.transcript.configure(state="normal")
        if self.transcript.index("end-1c") != "1.0" and self.transcript.get("end-2c", "end-1c") != "\n":
            self.transcript.insert("end", "\n")
        self.transcript.mark_set("pending", "end-1c")
        self.transcript.mark_gravity("pending", "left")
        self.transcript.insert("end", self.phase + "…", "system")
        self.transcript.configure(state="disabled")
        self.transcript.see("end")
        self._pending_frame = 0
        self._animate_pending()

    def _animate_pending(self) -> None:
        if not self.busy:
            return
        self._pending_frame = getattr(self, "_pending_frame", 0) + 1
        dots = "." * (1 + self._pending_frame % 3) if self._motion else "…"
        try:
            self.transcript.configure(state="normal")
            self.transcript.delete("pending", "end-1c")
            self.transcript.insert("end", f"{self.phase}{dots}", "system")
            self.transcript.configure(state="disabled")
            self.transcript.see("end")
        except tk.TclError:
            return
        self._pending_job = self.root.after(380, self._animate_pending)

    def _ask(self, message: str, mode: str, task_id, done) -> None:
        started = time.monotonic()
        try:
            reply = http_json(
                "/chat",
                {"message": message, "session_id": SESSION_ID, "mode": mode, "task_id": task_id},
                timeout=270 if mode == "agent" else 180,
            )
            self.events.put(("reply", reply, time.monotonic() - started))
        except Exception as exc:
            self.events.put(("error", str(exc)))
        finally:
            done.set()

    def _on_voice_wake(self) -> None:
        self.voice_prompt = None
        self._shutdown_confirmation_until = 0.0
        self.accept_voice_command = True
        if self._ai_hud_pending:
            return
        sound("wake")
        self.voice_popup.show()
        if self.busy:
            self.voice_popup.update("En curso", "Zero ya está atendiendo una orden.", ACCENT)
            sound("ack")

    def _on_push_to_talk(self, waiting):
        self.accept_voice_command = True
        if self._ai_hud_pending or waiting:
            return
        self.voice_prompt = None
        self._shutdown_confirmation_until = 0.0
        self.voice_popup.show()
        self.voice_popup.update("Escuchando", "Di una orden entrenada y suelta la tecla.", BLUE, mode="listen")

    def _close_voice_session(self):
        self.voice_session.clear()
        self.voice_prompt = None
        self._shutdown_confirmation_until = 0.0
        self.accept_voice_command = False
        if getattr(self, "_handsfree", False):
            # En manos libres la sesión sigue abierta tras cada orden.
            self.accept_voice_command = True
            self.voice_session.set()

    def _user_closed_voice(self):
        """Cerrar el cuadro a mano desactiva el modo manos libres."""
        if getattr(self, "_handsfree", False):
            self._set_handsfree(False)
            return
        self._close_voice_session()

    def _ask_shutdown(self):
        from core.voice_acoustic import shutdown_answers_trained
        from core.voice_intent import WINDOWS_SHUTDOWN
        from core.wake_word import FOLLOWUP_TIMEOUT

        if not shutdown_answers_trained():
            self._close_voice_session()
            self._voice_feedback("Apagado cancelado", "Graba «Sí» y «No» en Calibrar voz → Windows → Apagado.", ERROR_COLOR)
            return
        due = time.monotonic() + FOLLOWUP_TIMEOUT
        self.voice_prompt = WINDOWS_SHUTDOWN
        self._shutdown_confirmation_until = due
        self.voice_popup.update("¿Apago la PC?", "Di «sí» o «no».", YELLOW, mode="question")

        def expire():
            if self._shutdown_confirmation_until == due:
                self._answer_shutdown(False)

        self.root.after(FOLLOWUP_TIMEOUT * 1000, expire)

    def _answer_shutdown(self, confirmed):
        from core.voice_intent import WINDOWS_SHUTDOWN

        if self.voice_prompt != WINDOWS_SHUTDOWN:
            return
        confirmed = confirmed and time.monotonic() < self._shutdown_confirmation_until
        self._close_voice_session()
        if not confirmed:
            self._voice_feedback("Apagado cancelado", "Zero no recibió un «sí» válido.", ACCENT)
            return

        from core.windows_devices import shutdown_windows

        def worker():
            try:
                message, status = shutdown_windows()
            except OSError as exc:
                log(f"Apagado de Windows: {exc}")
                message, status = "No pude iniciar el apagado.", "error"
            log(f"Apagado de Windows [{status}]: {message}")
            self.events.put(("discord_share", message, "Windows", status))

        threading.Thread(target=worker, daemon=True).start()

    def _change_windows_device(self, device, enabled):
        from core.windows_devices import change_windows_device

        def worker():
            try:
                message, status = change_windows_device(device, enabled)
            except Exception as exc:
                log(f"Dispositivo de Windows: {exc}")
                message, status = "No pude cambiar el dispositivo de Windows.", "error"
            log(f"Dispositivo de Windows [{status}]: {message}")
            self.events.put(("discord_share", message, "Windows", status))

        threading.Thread(target=worker, daemon=True).start()

    def _run_presence_mode(self):
        from core.presence_mode import toggle_presence

        def worker():
            message, status = toggle_presence()
            log(f"Presencia [{status}]: {message}")
            self.events.put(("presence_mode", message, label, status))

        label = "Modo desconectado"
        self.voice_popup.hide()
        threading.Thread(target=worker, daemon=True).start()

    def _open_screen_share(self, *, stop=False, call_action=None):
        from core.discord_routine import share_discord_screen

        action = {
            None: "Detener transmisión" if stop else "Compartir pantalla",
            "leave": "Salir de la llamada",
            "mute": "Micrófono de Discord",
            "unmute": "Micrófono de Discord",
            "camera_off": "Cámara de Discord",
        }.get(call_action, "Orden de Discord")

        def worker():
            try:
                message, status = share_discord_screen(stop=stop, call_action=call_action)
            except Exception as exc:
                log(f"{action}: {exc}")
                message, status = (
                    "No pude ejecutar la orden de Discord."
                ), "error"
            log(f"{action} [{status}]: {message}")
            self.events.put(("discord_share", message, "Discord" if call_action else "Compartir pantalla", status))

        threading.Thread(target=worker, daemon=True).start()

    def _run_windows_media(self, output):
        def worker():
            cover = None
            source = ""
            mode = "result"
            label = "Salida de audio" if output else "Multimedia"
            try:
                if output:
                    from core.windows_devices import change_audio_output

                    message, status = change_audio_output(output)
                    mode = "success" if status == "verified" else "error"
                else:
                    from core import zero_media

                    found = zero_media.playback()
                    if found is None:
                        label = "Multimedia"
                        message = "El navegador de Zero no está reproduciendo nada."
                        source = ""
                    else:
                        cover = zero_media.cover(found.art)
                        label = found.track.title
                        parts = [found.track.artist or "YouTube Music en Zero"]
                        if not found.track.playing:
                            parts.append("En pausa")
                        message = " · ".join(parts)
                        source = ""
            except Exception as exc:
                log(f"Multimedia del navegador de Zero: {exc}")
                message = "No pude cambiar la salida de audio." if output else (
                    "No pude consultar el reproductor del navegador de Zero.")
                mode = "error"
            self.events.put(("windows_media", label, message, mode, cover, output is None, source))

        self.voice_popup.hide()
        threading.Thread(target=worker, daemon=True).start()

    def _set_ai_mode(self, enabled, *, voice=False):
        self.ai_mode = enabled
        show_feedback = voice
        if enabled:
            message = "Haz una pregunta o di «explícame esta ventana»."
        else:
            show_feedback = voice or self._ai_hud_pending
            self._cancel_ai_request()
            self._ai_exchanges.clear()
            threading.Thread(target=self._ai.unload, daemon=True).start()
            message = "Modo IA desactivado. Puedes seguir usando los comandos de Zero."
        self._append(message, "system")
        if show_feedback:
            self._voice_feedback("Modo IA" if enabled else "Modo IA desactivado", message)

    def _cancel_ai_request(self):
        if self._ai_cancel is not None:
            self._ai_cancel.set()
            self._ai_generation += 1
            self._ai_hud_pending = False
            self._finish_ai_text()

    def _ask_ai(self, text, *, window=False, voice=False):
        from core.on_demand_ai import AICancelled, AIUnavailable

        if self._ai_busy:
            message = "El modo IA todavía está respondiendo la consulta anterior."
            self._append(message, "system")
            if voice and not self._ai_hud_pending:
                self._voice_feedback("Modo IA", message)
            return
        self._ai_busy = True
        hud = self._ai_hud_pending = voice or window
        cancel = self._ai_cancel = threading.Event()
        self._ai_preview_time = 0.0
        generation = self._ai_generation
        exchanges = tuple(self._ai_exchanges)
        prompt = "Explica en dos frases breves qué muestra esta ventana y qué parece estar ocurriendo." if window else text
        if not window or voice:
            self._append(text, "user")
        if window:
            self.voice_popup.show()
            self._voice_feedback("Pensando…", "Analizando la ventana con Ollama local.", waiting=True)
            log("Modo IA [visión]: consulta iniciada")
        elif voice:
            self._voice_feedback("Modo IA", "Consultando la IA…", waiting=True)

        def worker():
            try:
                label, answer = self._ai.ask(
                    prompt, window=window, cancel=cancel,
                    on_text=lambda chunk: self.events.put(("ai_text", generation, voice, chunk)),
                    exchanges=exchanges,
                )
                event = ("ai_response", generation, hud, window, label, answer, False, prompt)
                outcome = "respuesta recibida"
            except AICancelled:
                event = ("ai_response", generation, hud, window, "", "", False, prompt)
                outcome = "consulta cancelada"
            except AIUnavailable as exc:
                event = ("ai_response", generation, hud, window, "Modo IA", str(exc), True, prompt)
                outcome = f"falló ({type(exc.__cause__ or exc).__name__})"
            except Exception as exc:
                event = ("ai_response", generation, hud, window, "Modo IA", "No pude completar la consulta.", True, prompt)
                outcome = f"falló ({type(exc).__name__})"
                if not window:
                    log(f"Modo IA: {type(exc).__name__}")
            if window:
                log(f"Modo IA [visión]: {outcome}")
            self.events.put(event)

        threading.Thread(target=worker, daemon=True).start()

    def _show_ai_text(self, chunk, voice):
        transcript = self.transcript
        if "ai_text_end" not in transcript.mark_names():
            if not chunk.strip():
                return
            if self.welcome.winfo_manager():
                self.welcome.place_forget()
            transcript.configure(state="normal")
            if transcript.get("end-2c", "end-1c") != "\n":
                transcript.insert("end", "\n")
            transcript.mark_set("ai_text_header", "end-1c")
            transcript.mark_gravity("ai_text_header", "left")
            transcript.insert("end", "ZERO\n", "author_assistant")
            for mark in ("ai_text_start", "ai_text_end"):
                transcript.mark_set(mark, "end-1c")
                transcript.mark_gravity(mark, "left")
            transcript.insert("end", "\n")
            transcript.mark_gravity("ai_text_end", "right")
        else:
            transcript.configure(state="normal")
        transcript.insert("ai_text_end", chunk, "assistant")
        transcript.configure(state="disabled")
        transcript.see("end")
        if voice and time.monotonic() - self._ai_preview_time >= 0.12:
            self._ai_preview_time = time.monotonic()
            self._voice_feedback("Modo IA", transcript.get("ai_text_start", "ai_text_end"), waiting=True)

    def _finish_ai_text(self, answer=None):
        transcript = self.transcript
        if "ai_text_end" not in transcript.mark_names():
            return False
        transcript.configure(state="normal")
        if answer is None:
            transcript.delete("ai_text_header", "ai_text_end +1c")
        else:
            transcript.delete("ai_text_start", "ai_text_end")
            self._insert_text(answer, "assistant", at="ai_text_end")
        transcript.mark_unset("ai_text_header", "ai_text_start", "ai_text_end")
        transcript.configure(state="disabled")
        transcript.see("end")
        return True

    def _run_opera_action(self, command):
        from core.voice_intent import OPERA_TRACK_ACTIONS, PLAY_DISCORD_TRACK, PLAY_OPERA_MUSIC, PLAY_OPERA_TRACK

        for prefix, destination in ((PLAY_DISCORD_TRACK, "discord"), (PLAY_OPERA_TRACK, "opera")):
            if command.startswith(prefix):
                queries = tuple(part.strip() for part in command.removeprefix(prefix).split("|") if part.strip())
                if queries:
                    self._search_music(queries, destination)
                return
        if command in OPERA_TRACK_ACTIONS or command == PLAY_OPERA_MUSIC:
            self._run_browser(OPERA_TRACK_ACTIONS.get(command, "music"))
            return
        from core.opera_routine import run_opera_command

        label = "Netflix"
        self.voice_popup.hide()

        def worker():
            try:
                message, status = run_opera_command(command)
            except RuntimeError as exc:
                message, status = str(exc), "error"
            except Exception as exc:
                log(f"Opera [{label}]: {exc}")
                message, status = "No pude usar el control de Opera. Revisa la ventana del navegador.", "error"
            log(f"Opera [{label}] [{status}]: {message}")
            self.events.put(("opera_action", message, label, status))

        threading.Thread(target=worker, daemon=True).start()

    def _show_browser(self):
        self._run_browser("show")

    def _close_browser(self):
        self._run_browser("close")

    def _run_browser(self, action):
        from core.zero_browser import zero_browser

        self.voice_popup.hide()

        def worker():
            try:
                if action == "close":
                    result = ("Cerré el navegador de Zero." if zero_browser.close()
                              else "El navegador de Zero ya estaba cerrado."), "sent"
                else:
                    result = zero_browser.request(action)
            except (OSError, RuntimeError) as exc:
                log(f"Navegador de Zero: {exc}")
                result = "No pude completar la orden en el navegador de Zero.", "error"
            message, status = result
            if action != "show" or status == "error":
                self.events.put(("opera_action", message, "Navegador de Zero", status))

        threading.Thread(target=worker, daemon=True, name="zero-browser-action").start()

    def _dismiss_music(self):
        self._music_generation += 1
        self._music_results = ()
        self._music_listen_until = 0.0
        self._music_rows = {}
        self._music_covers = {}
        self._music_page = 0
        if self._music_hud_job is not None:
            self.root.after_cancel(self._music_hud_job)
            self._music_hud_job = None
        if self._music_picker is not None:
            self._music_picker.destroy()
            self._music_picker = None

    def _close_music_picker(self):
        self._dismiss_music()
        self.voice_popup.hide()

    def _music_page_rows(self):
        start = getattr(self, "_music_page", 0) * MUSIC_PAGE_SIZE
        return self._music_results[start:start + MUSIC_PAGE_SIZE], start

    def _music_page_count(self):
        return max(1, -(-len(self._music_results) // MUSIC_PAGE_SIZE))

    def _show_music_page(self):
        songs, _ = self._music_page_rows()
        pages = self._music_page_count()
        self._music_picker.show_page(songs, page=self._music_page, pages=pages)
        self._music_rows = self._music_picker.rows
        self._apply_music_covers()
        self._music_picker.lift()
        self.voice_popup.window.lift()

    def _apply_music_covers(self):
        from PIL import ImageTk

        for video_id, row in self._music_rows.items():
            cover = self._music_covers.get(video_id)
            if cover is not None:
                row.image = ImageTk.PhotoImage(cover, master=row)
                row.configure(image=row.image)

    def _music_next_page(self, *, voice=True):
        """Pasa a la siguiente página y reinicia los 30 s de dictado."""
        if self._music_picker is None or not self._music_results:
            return
        self._music_page = (self._music_page + 1) % self._music_page_count()
        self._show_music_page()
        pages = self._music_page_count()
        message = "Di «opción uno», «opción dos»… o «cerrar»."
        if pages > 1:
            message = f"Página {self._music_page + 1} de {pages} · {message}"
        self._show_music_hud(message, YELLOW)
        self._music_listen_until = time.monotonic() + 30
        if voice:
            sound("ack")

    def _show_music_hud(self, message, color):
        if self._music_hud_job is not None:
            self.root.after_cancel(self._music_hud_job)
            self._music_hud_job = None
        self.voice_popup.show()
        self.voice_popup.update("Elige una canción", message, color, mode="question")
        self._music_hud_job = self.root.after(30000, self._music_hud_idle)
        self.voice_popup.window.lift()

    def _music_hud_idle(self):
        self._music_hud_job = None
        if self._music_picker is not None:
            self._close_music_picker()

    def _search_music(self, queries, destination):
        from concurrent.futures import ThreadPoolExecutor, as_completed
        from core.music_search import fetch_cover, find_songs

        self._dismiss_music()
        generation = self._music_generation
        self.voice_popup.suspend()
        self._close_voice_session()

        def worker():
            try:
                results = find_songs(queries, limit=MUSIC_SEARCH_LIMIT)
            except Exception as exc:
                log(f"Búsqueda de YouTube Music: {exc}")
                results = ()
            self.events.put(("music_results", generation, queries[0], destination, results))
            if results:
                with ThreadPoolExecutor(max_workers=4) as covers:
                    jobs = {covers.submit(fetch_cover, song.cover_url): song.video_id for song in results if song.cover_url}
                    for job in as_completed(jobs):
                        if generation != self._music_generation:
                            break
                        if cover := job.result():
                            self.events.put(("music_cover", generation, jobs[job], cover))

        threading.Thread(target=worker, daemon=True, name="zero-music-search").start()

    def _listening_for_choice(self):
        if self._music_picker is not None:
            songs, _ = self._music_page_rows()
            if songs and time.monotonic() < self._music_listen_until:
                return ("music", self._music_generation), len(songs)
        if self._discord_picker is not None:
            destinations, _ = self._discord_page_rows()
            if destinations and time.monotonic() < self._discord_listen_until:
                return ("discord", self._discord_generation), len(destinations)
        return None

    def _choose_music(self, number):
        songs, start = self._music_page_rows()
        if not 1 <= number <= len(songs):
            self._voice_feedback("Canciones", "Elige un número del panel de canciones.", ACCENT)
            return
        song = songs[number - 1]
        destination = self._music_destination
        self._dismiss_music()
        self._close_voice_session()
        self.voice_popup.suspend()
        label = "Discord · #general" if destination == "discord" else "YouTube Music"

        def worker():
            try:
                if destination == "discord":
                    from core.discord_music import send_song

                    result = send_song(song, focus_observed=lambda duration, restored: log(
                        f"Discord · foco: {duration:.2f} s · restaurado={restored}",
                    ))
                else:
                    from core.zero_browser import zero_browser

                    result = zero_browser.request("play", song)
                message, status = result
            except Exception as exc:
                log(f"Canción [{label}]: {exc}")
                message, status = "No pude completar la orden de esta canción.", "error"
            log(f"Canción [{label}] [{status}]: {message}")
            self.events.put(("opera_action", message, label, status))

        threading.Thread(target=worker, daemon=True, name="zero-music-selection").start()

    def _dismiss_discord_picker(self):
        self._discord_generation += 1
        self._discord_destinations = ()
        self._discord_page = 0
        self._discord_listen_until = 0.0
        if self._discord_hud_job is not None:
            self.root.after_cancel(self._discord_hud_job)
            self._discord_hud_job = None
        if self._discord_picker is not None:
            self._discord_picker.destroy()
            self._discord_picker = None

    def _close_discord_picker(self):
        self._dismiss_discord_picker()
        self.voice_popup.hide()

    def _discord_page_rows(self):
        start = self._discord_page * MUSIC_PAGE_SIZE
        return self._discord_destinations[start:start + MUSIC_PAGE_SIZE], start

    def _discord_page_count(self):
        return max(1, -(-len(self._discord_destinations) // MUSIC_PAGE_SIZE))

    def _show_discord_page(self):
        destinations, _ = self._discord_page_rows()
        self._discord_picker.show_page(
            destinations, page=self._discord_page, pages=self._discord_page_count(),
        )
        self._discord_picker.lift()
        self.voice_popup.window.lift()

    def _show_discord_hud(self, message, color):
        if self._discord_hud_job is not None:
            self.root.after_cancel(self._discord_hud_job)
            self._discord_hud_job = None
        self.voice_popup.show()
        self.voice_popup.update("Elige un canal de voz", message, color, mode="question")
        self._discord_hud_job = self.root.after(30000, self._discord_hud_idle)
        self.voice_popup.window.lift()

    def _discord_hud_idle(self):
        self._discord_hud_job = None
        if self._discord_picker is not None:
            self._close_discord_picker()

    def _open_discord_picker(self):
        from core.discord_rpc import list_voice_channels

        self._dismiss_discord_picker()
        generation = self._discord_generation
        self._close_voice_session()
        self.voice_popup.show()
        self._voice_feedback("Discord", "Buscando canales de voz…", ACCENT, waiting=True)

        def worker():
            try:
                destinations = list_voice_channels(lambda: generation != self._discord_generation)
            except Exception as exc:
                self.events.put(("discord_rooms", generation, (), str(exc)))
                return
            self.events.put(("discord_rooms", generation, destinations, ""))

        threading.Thread(target=worker, daemon=True, name="zero-discord-rooms").start()

    def _discord_next_page(self, *, voice=True):
        if self._discord_picker is None or not self._discord_destinations:
            return
        self._discord_page = (self._discord_page + 1) % self._discord_page_count()
        self._show_discord_page()
        pages = self._discord_page_count()
        message = "Di «opción uno», «opción dos»… o «cerrar»."
        if pages > 1:
            message = f"Página {self._discord_page + 1} de {pages} · {message}"
        self._show_discord_hud(message, YELLOW)
        self._discord_listen_until = time.monotonic() + 30
        if voice:
            sound("ack")

    def _choose_discord(self, number):
        destinations, _ = self._discord_page_rows()
        if not 1 <= number <= len(destinations):
            self._voice_feedback("Canales de Discord", "Elige un número del panel de canales.", ACCENT)
            return
        destination = destinations[number - 1]
        self._dismiss_discord_picker()
        self._close_voice_session()
        self._voice_feedback("Discord", f"Entrando en «{destination.channel}»…", ACCENT, waiting=True)

        def worker():
            try:
                from core.discord_routine import join_discord_channel

                message, status = join_discord_channel(destination)
            except Exception as exc:
                log(f"Canal de Discord [{destination.channel}]: {exc}")
                message, status = "No pude completar la entrada a este canal.", "error"
            log(f"Canal de Discord [{destination.label}] [{status}]: {message}")
            self.events.put(("discord_room", message, status))

        threading.Thread(target=worker, daemon=True, name="zero-discord-join").start()

    def _open_fortnite(self, *, voice=False):
        if self._fortnite_busy:
            self._append("Fortnite todavía se está abriendo.", "system")
            return
        self._fortnite_busy = True
        if voice:
            self._voice_feedback("Fortnite", "Abriendo con Epic Games…", waiting=True)

        def worker():
            from tools.apps import open_application

            verified = False
            try:
                result = open_application("Fortnite")
                status = result["status"]
                verified = status == "already_running" or bool(result.get("window_title"))
                if status == "already_running":
                    message = "Fortnite ya está abierto."
                elif verified:
                    message = "Abrí Fortnite."
                elif status == "launching":
                    message = "Fortnite ya se está iniciando."
                else:
                    message = "Solicité abrir Fortnite, pero Windows todavía no confirmó su ventana."
                log(f"Fortnite [{result.get('via', 'Windows')}] {status}, ventana={verified}")
            except ValueError as exc:
                message = str(exc)
                log("Fortnite: no se encontró la instalación")
            except Exception as exc:
                message = "No pude abrir Fortnite con Epic Games."
                log(f"Fortnite: {type(exc).__name__}")
            self.events.put(("fortnite", voice, message, verified))

        threading.Thread(target=worker, daemon=True).start()

    def _on_voice_command(self, command) -> None:
        crash_log.note(f"voz: {command}")
        from core.voice_intent import (
            AI_EXPLAIN_WINDOW, AI_MODE_OFF, AI_MODE_ON, AI_QUESTION_PREFIX,
            AUDIO_OUTPUT_COMMANDS, NOW_PLAYING, CLOSE_POPUP, DISCORD_CHANNEL_PICKER, FOLLOWUP_CHOICES,
            OPEN_DISCORD_SHARE, OPEN_NETFLIX_MESSI, OPEN_ZERO_CHAT, OPEN_ZERO_LOG,
            OPEN_ZERO_SETTINGS,
            DISCORD_CALL_CONTROLS, DISCORD_LEGACY_MIC, DISCORD_MUSIC_PROMPT, DISCORD_MUSIC_QUESTION,
            DISCORD_STOP_SHARE_PHRASES,
            CHOOSE_MUSIC_TRACK, MUSIC_MORE, OPERA_TRACK_ACTIONS, PLAY_DISCORD_TRACK, PLAY_EXPLOSION, PLAY_OPERA_MUSIC,
            PLAY_OPERA_TRACK, SHUTDOWN_ANSWERS,
            TOGGLE_PRESENCE, SHUTDOWN_CONFIRM, WINDOWS_DEVICE_COMMANDS, WINDOWS_SHUTDOWN, local_answer,
        )
        from core.wake_word import IDLE_CLOSE, IDLE_NOTICE, PUSH_TO_TALK_EMPTY, PUSH_TO_TALK_MISSED

        if self._ai_hud_pending and command not in {CLOSE_POPUP, OPEN_ZERO_CHAT, AI_MODE_OFF}:
            return
        if command == PUSH_TO_TALK_EMPTY:
            # La tecla se usó para escribir o borrar, no para dictar.
            if self.voice_prompt is None:
                self.voice_popup.hide()
            return
        if command == PUSH_TO_TALK_MISSED:
            self._voice_feedback("Orden sin reconocer", "Prueba una frase de Calibrar voz.", ERROR_COLOR)
            return
        if command in {IDLE_CLOSE, IDLE_NOTICE} and self.voice_popup._media_active:
            return
        if command == IDLE_CLOSE:
            if getattr(self, "_handsfree", False):
                self.accept_voice_command = True
                self.voice_session.set()
                log("Voz: manos libres sigue escuchando")
                self.voice_popup.update("Manos libres", "Sigo escuchando; «cancela» para salir.", SIGNAL,
                                        mode="listen")
                return
            log("Voz: popup cerrado tras dos esperas sin orden")
            self.voice_popup.hide()
            return

        if command == IDLE_NOTICE and self.voice_popup.explosion_active:
            return

        if command in {CLOSE_POPUP, OPEN_ZERO_CHAT, OPEN_ZERO_LOG, OPEN_ZERO_SETTINGS}:
            if command == OPEN_ZERO_CHAT:
                self._show_window()
            else:
                if command == CLOSE_POPUP and getattr(self, "_handsfree", False):
                    log("Voz: manos libres desactivado por orden")
                    self._set_handsfree(False)
                    return
                if command == CLOSE_POPUP and self._ai_hud_pending:
                    self._cancel_ai_request()
                if command == CLOSE_POPUP and getattr(self, "_music_picker", None) is not None:
                    log("Voz: cerro el panel de canciones")
                    self._close_music_picker()
                    return
                if command == CLOSE_POPUP and getattr(self, "_discord_picker", None) is not None:
                    log("Voz: cerro el panel de canales de Discord")
                    self._close_discord_picker()
                    return
                self.voice_popup.hide()
                if command == OPEN_ZERO_SETTINGS:
                    self._show_settings()
                elif command == OPEN_ZERO_LOG:
                    self._show_logs()
            return
        if command == MUSIC_MORE:
            if getattr(self, "_discord_picker", None) is not None and self._discord_destinations:
                log("Voz: pagina siguiente de canales de Discord")
                self._discord_next_page()
            elif getattr(self, "_music_picker", None) is not None and self._music_results:
                log("Voz: pagina siguiente de canciones")
                self._music_next_page()
            return
        if command is None or not self.accept_voice_command or self.busy or self.pending_voice_command:
            return
        if command == "abre fortnite":
            self._append("abre fortnite", "user")
            self._open_fortnite(voice=True)
            return
        if command in {AI_MODE_ON, AI_MODE_OFF}:
            self._set_ai_mode(command == AI_MODE_ON, voice=True)
            return
        if command == AI_EXPLAIN_WINDOW:
            self._ask_ai("Explícame esta ventana", window=True, voice=True)
            return
        if command == DISCORD_CHANNEL_PICKER:
            self._open_discord_picker()
            return
        if isinstance(command, str) and command.startswith(AI_QUESTION_PREFIX):
            if self.ai_mode:
                self._ask_ai(command.removeprefix(AI_QUESTION_PREFIX), voice=True)
            return
        if command == WINDOWS_SHUTDOWN:
            self._ask_shutdown()
            return
        if command in SHUTDOWN_ANSWERS:
            self._answer_shutdown(command == SHUTDOWN_CONFIRM)
            return
        if command == TOGGLE_PRESENCE:
            self._run_presence_mode()
            return
        if command in WINDOWS_DEVICE_COMMANDS:
            self.voice_popup.hide()
            self._change_windows_device(*WINDOWS_DEVICE_COMMANDS[command])
            return
        if command == NOW_PLAYING or command in AUDIO_OUTPUT_COMMANDS:
            self._run_windows_media(AUDIO_OUTPUT_COMMANDS.get(command))
            return
        command = DISCORD_LEGACY_MIC.get(command, command)
        if command == OPEN_DISCORD_SHARE or command in DISCORD_STOP_SHARE_PHRASES or command in DISCORD_CALL_CONTROLS:
            self.voice_popup.hide()
            self._open_screen_share(stop=command in DISCORD_STOP_SHARE_PHRASES,
                                    call_action=DISCORD_CALL_CONTROLS.get(command))
            return
        self.voice_prompt = None
        if command == DISCORD_MUSIC_PROMPT:
            self.voice_popup.update(DISCORD_MUSIC_QUESTION, "Di el título y, si quieres, el artista.",
                                    YELLOW, mode="question")
            sound("question")
            return
        if command == PLAY_EXPLOSION:
            self.voice_popup.play_explosion()
            return
        if isinstance(command, str) and command.startswith(CHOOSE_MUSIC_TRACK):
            self._choose_music(int(command.removeprefix(CHOOSE_MUSIC_TRACK)))
            return
        if isinstance(command, str) and (command.startswith((PLAY_OPERA_TRACK, PLAY_DISCORD_TRACK))
                or command in OPERA_TRACK_ACTIONS
                or command in {PLAY_OPERA_MUSIC, OPEN_NETFLIX_MESSI, "abre netflix.com en mi opera"}):
            self._run_opera_action(OPEN_NETFLIX_MESSI if command == "abre netflix.com en mi opera" else command)
            return
        reply = local_answer(command or "")
        if command in FOLLOWUP_CHOICES:
            self.voice_prompt = command
            question, _ = FOLLOWUP_CHOICES[command]
            self.voice_popup.update(question, "Di el nombre de la opción.", YELLOW, mode="question")
            sound("question")
        elif reply:
            self._voice_feedback("Respuesta", reply)
            sound("success")
        elif command in (IDLE_NOTICE, ""):
            self.voice_popup.update("Sigo escuchando", "Di una orden o espera para salir.", mode="listen")
        else:
            self.voice_popup.update("Abriendo", self._voice_target(command), ACCENT)
            if self.connected:
                self._submit(command, "agent", voice=True)
            else:
                self.pending_voice_command = command
                self._start_backend()

    def _voice_listener_busy(self):
        return (self.busy or self._ai_hud_pending or self.pending_voice_command is not None
                or self.voice_popup.explosion_active)

    @staticmethod
    def _voice_target(command: str) -> str:
        from core.tas_sequences import find_sequence, parse_command
        from core.voice_intent import discord_call_command

        if discord_call_command(command):
            return "Llamada de Discord"
        if tas := parse_command(command):
            try:
                _, sequence = find_sequence(tas[0])
            except ValueError:
                sequence = None
            return sequence["name"] if sequence else "Secuencia TAS"
        target = command.removeprefix("abre ")
        target = target.removesuffix(" en mi opera").strip()
        if target.startswith(("http://", "https://")):
            try:
                from tools.bookmarks import name_for_url

                pretty = name_for_url(target)
            except Exception:
                pretty = None
            if pretty:
                return pretty
            return (urlsplit(target).hostname or target).removeprefix("www.")
        if os.path.isdir(target):
            labels = {
                "downloads": "Descargas", "documents": "Documentos", "desktop": "Escritorio",
                "pictures": "Imágenes", "music": "Música", "videos": "Vídeos",
            }
            name = os.path.basename(os.path.normpath(target))
            return labels.get(name.lower(), name or target)
        try:
            from core.voice_intent import display_name
            from tools.apps import close_voice_app

            pretty = display_name(target)
            if pretty == target:
                app = close_voice_app(target)
                if app:
                    return app.title()
            return pretty
        except Exception:
            return target

    def _voice_feedback(self, status: str, message: str, color=SIGNAL, *, waiting=False) -> None:
        if self.voice_session.is_set() and self.voice_popup.window.state() == "withdrawn":
            self.voice_popup.show()
        mode = "working" if waiting else {SIGNAL: "success", ERROR_COLOR: "error"}.get(color, "result")
        self.voice_popup.update(status, message, color, mode=mode)

    def _voice_reply(self, payload: dict) -> None:
        from core.voice_intent import discord_call_command

        target = self._voice_target(self.active_voice_command)
        reply = " ".join(payload.get("assistant_response", "").split())
        task_status = payload.get("task_status")
        if task_status == "verified" and discord_call_command(self.active_voice_command):
            self._voice_feedback("Listo", reply)
        elif task_status == "verified" and (payload.get("model_used") or "").startswith("atajo:"):
            self._voice_feedback("Listo", f"Abrí {target}.")
        elif reply.startswith("Solicité abrir "):
            self._voice_feedback("Orden enviada", f"Solicité abrir {target}.", ACCENT)
        else:
            if len(reply) > 115:
                reply = reply[:112].rsplit(" ", 1)[0] + "…"
            heading, color = {
                "blocked": ("Orden bloqueada", ERROR_COLOR),
                "stopped": ("Orden detenida", ERROR_COLOR),
            }.get(task_status, ("Resultado", ACCENT))
            self._voice_feedback(heading, reply or "No pude confirmar la apertura.", color)

    def _drain(self) -> None:
        self.voice_popup.set_input_level(self.voice_level if self.voice_session.is_set() else 0.0)
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]

                if kind == "wake_word":
                    self._record_usage(kind="activacion")
                    self._on_voice_wake()

                elif kind == "push_to_talk":
                    self._on_push_to_talk(event[1])

                elif kind == "tray_action":
                    self.root.after_idle(event[1])

                elif kind == "voice_command":
                    self._on_voice_command(event[1])

                elif kind == "tas_hotkey":
                    self._run_tas_hotkey(event[1], event[2])

                elif kind == "tas_hotkey_progress" and event[1] is self._tas_hotkey_run:
                    if event[2] == "tas_focus" and not self._tas_hotkey_waiting:
                        self._tas_hotkey_waiting = True
                        self.voice_popup.show()
                        self._voice_feedback("Activa la ventana", "Cambia a la aplicación guardada con Alt+Tab.",
                                             ACCENT, waiting=True)
                    elif event[2] != "tas_focus" and self._tas_hotkey_waiting:
                        self._tas_hotkey_waiting = False
                        self.voice_popup.suspend()

                elif kind == "tas_hotkey_done":
                    self._tas_hotkey_run = None
                    if self._tas_hotkey_waiting:
                        self._tas_hotkey_waiting = False
                        self.voice_popup.suspend()
                    self._append(event[1], "error" if event[2] else "system")
                    sound("error" if event[2] else "done")

                elif kind == "reply":
                    payload, elapsed = event[1], event[2]
                    self._record_usage(kind="orden", ok=True, ms=elapsed)
                    if self.active_voice_command:
                        self._voice_reply(payload)
                    self._replace_pending(
                        payload.get("assistant_response", "").strip() or "(respuesta vacía)",
                        "assistant", payload.get("verified_links", []),
                    )
                    task_status = payload.get("task_status")
                    if task_status in TASK_LABELS:
                        result_label = TASK_LABELS[task_status]
                        self._append(result_label, f"task_{task_status}")
                        if payload.get("browser_fallback"):
                            self._append("Opera GX no está disponible. Abrí Chromium.", "system")
                        self.transcript.configure(state="normal")
                        self.transcript.insert("end", "\n")
                        if payload.get("response_id"):
                            self._insert_link("Calificar", lambda rid=payload["response_id"]: self._load_feedback(rid))
                            self.transcript.insert("end", "   ", "system")
                        self._insert_link("Detalles", lambda p=payload, seconds=elapsed: self._show_details(p, seconds))
                        self.transcript.configure(state="disabled")
                        self.transcript.see("end")
                        self.status.configure(text="●  Listo", fg=SIGNAL)
                    else:
                        self.status.configure(text="●  Listo", fg=SIGNAL)
                    sound("success" if task_status == "verified" else "done")
                    self._finish()

                elif kind == "progress":
                    if self.busy and event[1] == self.task_id and self.phase != PHASE_LABELS["stopping"]:
                        phase = PHASE_LABELS.get(event[2], self.phase)
                        if event[2].startswith("tas_step:"):
                            _, current, total = event[2].split(":")
                            phase = f"Ejecutando paso {current} de {total}"
                        if event[2] == "discord_focus" and self.phase != phase and self.active_voice_command:
                            self._voice_feedback("Discord necesita el foco", "Cambia a Discord con Alt+Tab.", ACCENT,
                                                 waiting=True)
                            sound("question")
                        elif event[2] == "tas_focus" and self.phase != phase and self.active_voice_command:
                            self._voice_feedback("Activa la ventana", "Cambia a la aplicación guardada con Alt+Tab.",
                                                 ACCENT, waiting=True)
                            sound("question")
                        elif event[2] == "acting" and self.phase in {
                            PHASE_LABELS["discord_focus"], PHASE_LABELS["tas_focus"],
                        } and self.active_voice_command:
                            self.voice_popup.suspend()
                        self.phase = phase
                        if not self.action_active:
                            self.action_active = True
                            self.send_button.set_enabled(True, "Detener")

                elif kind == "stop_requested":
                    if self.busy and event[1] == self.task_id:
                        if event[2]:
                            self.phase = PHASE_LABELS["stopping"]
                        else:
                            self.send_button.set_enabled(True, "Detener")

                elif kind == "error":
                    log(event[1])
                    self._record_usage(kind="orden", ok=False)
                    if self.active_voice_command:
                        self._voice_feedback("Orden interrumpida", "No pude completar la orden.", ERROR_COLOR)
                    self._replace_pending("No se pudo completar la solicitud.", "error")
                    self._append(event[1], "system")
                    self.status.configure(text="Solicitud interrumpida", fg=ERROR_COLOR)
                    sound("error")
                    self._finish()

                elif kind == "ready":
                    self.starting_backend = False
                    command = self.pending_voice_command
                    self.pending_voice_command = None
                    error = event[1]
                    if error:
                        log(error)
                        if command:
                            self._voice_feedback("Sin conexión", "No pude conectar con Zero.", ERROR_COLOR)
                        self._append("No pude conectar con Zero. Vuelve a abrir el asistente para reintentar.", "error")
                        self.status.configure(text="●  Sin conexión", fg=ERROR_COLOR)
                    else:
                        self.connected = True
                        self.status.configure(text="●  Listo", fg=SIGNAL)
                        self.send_button.set_enabled(True)
                        if command:
                            self._submit(command, "agent", voice=True)

                elif kind == "feedback":
                    self._feedback_dialog(event[1])

                elif kind == "feedback_error":
                    self._append(event[1], "error")

                elif kind == "windows_media":
                    _, label, message, mode, cover, show_card, source = event
                    self.voice_popup.show()
                    if show_card:
                        self.voice_popup.show_media(label, message, cover, error=mode == "error", source=source)
                    else:
                        self.voice_popup.update(label, message, ERROR_COLOR if mode == "error" else SIGNAL,
                                                mode=mode)

                elif kind == "ai_text":
                    _, generation, voice, chunk = event
                    if generation == self._ai_generation:
                        self._show_ai_text(chunk, voice)

                elif kind == "ai_response":
                    from core.on_demand_ai import TEXT_MODEL, recent_text_exchanges

                    _, generation, hud, window, model, answer, error, prompt = event
                    self._ai_busy = False
                    self._ai_hud_pending = False
                    self._ai_cancel = None
                    if generation == self._ai_generation:
                        if not error and answer and model == TEXT_MODEL:
                            self._ai_exchanges = recent_text_exchanges(self._ai_exchanges + [(prompt, answer)])
                        streamed = self._finish_ai_text(None if error else answer)
                        if error or not streamed:
                            self._append(answer, "system" if error else "assistant")
                        if hud:
                            if window:
                                self._close_voice_session()
                            self.voice_popup.show()
                            title = ("No pude explicar la ventana" if error else "Ventana explicada") if window else model
                            self._voice_feedback(title, answer, ERROR_COLOR if error else SIGNAL)
                            sound("error" if error else "done")

                elif kind == "fortnite":
                    _, voice, message, verified = event
                    self._fortnite_busy = False
                    self._append(message, "system")
                    if voice:
                        self.voice_popup.show()
                        self._voice_feedback("Fortnite", message, SIGNAL if verified else ACCENT)

                elif kind == "music_results" and event[1] == self._music_generation:
                    from core.music_picker import show_music_picker

                    _, _, query, destination, results = event
                    if results:
                        self._music_results = results
                        self._music_destination = destination
                        self._music_page = 0
                        self._show_music_hud(
                            "Di «opción uno», «opción dos»… o «cerrar»." if self._music_page_count() == 1
                            else "Di «opción uno», «opción dos»… «siguiente» o «cerrar».",
                            YELLOW,
                        )
                        self._music_picker = show_music_picker(
                            self.root, query, self._music_page_rows()[0], destination, self._close_music_picker,
                            anchor=self.voice_popup.panel_rect(), bounds=self.voice_popup.monitor(),
                            pages=self._music_page_count(),
                        )
                        self._music_rows = self._music_picker.rows
                        self._apply_music_covers()
                        self.voice_popup.window.lift()
                        sound("question")
                        self._music_listen_until = time.monotonic() + 30
                    else:
                        self.voice_popup.show()
                        self._voice_feedback("YouTube Music", f"No encontré canciones para «{query}».", ERROR_COLOR)

                elif kind == "music_cover" and event[1] == self._music_generation:
                    from PIL import ImageTk

                    self._music_covers[event[2]] = event[3]
                    row = self._music_rows.get(event[2])
                    if row is not None:
                        row.image = ImageTk.PhotoImage(event[3], master=row)
                        row.configure(image=row.image)

                elif kind == "music_voice_choice":
                    target, generation = event[1]
                    if target == "music" and generation == self._music_generation:
                        self._choose_music(event[2])
                    elif target == "discord" and generation == self._discord_generation:
                        self._choose_discord(event[2])

                elif kind == "discord_rooms" and event[1] == self._discord_generation:
                    from core.discord_picker import show_discord_picker

                    _, _, destinations, error = event
                    if error:
                        self.voice_popup.show()
                        self._voice_feedback("Discord", error, ERROR_COLOR)
                    elif not destinations:
                        self.voice_popup.show()
                        self._voice_feedback("Discord", "No encontré canales de voz en tus servidores.", ERROR_COLOR)
                    else:
                        self._discord_destinations = tuple(destinations)
                        self._discord_page = 0
                        self._show_discord_hud(
                            "Di «opción uno», «opción dos»… o «cerrar»." if self._discord_page_count() == 1
                            else "Di «opción uno», «opción dos»… «siguiente» o «cerrar».",
                            YELLOW,
                        )
                        self._discord_picker = show_discord_picker(
                            self.root, self._discord_page_rows()[0], self._choose_discord,
                            self._close_discord_picker,
                            anchor=self.voice_popup.panel_rect(), bounds=self.voice_popup.monitor(),
                            pages=self._discord_page_count(),
                        )
                        self.voice_popup.window.lift()
                        sound("question")
                        self._discord_listen_until = time.monotonic() + 30

                elif kind == "discord_room":
                    _, message, status = event
                    self._append(message, "system")
                    self.voice_popup.show()
                    verified = status == "verified"
                    self.voice_popup.update("Discord", message, SIGNAL if verified else ERROR_COLOR,
                                            mode="success" if verified else "error")
                    sound("done" if verified else "error")

                elif kind in {"discord_share", "opera_action", "presence_mode"}:
                    self._append(event[1], "system")
                    calibration = getattr(self, "_voice_calibration", None)
                    if event[2] == "Windows" and calibration is not None and calibration.window.winfo_exists():
                        calibration._refresh()
                    self.voice_popup.show()
                    status = event[3]
                    if status == "sent":
                        self.voice_popup.update(event[2], event[1], SIGNAL, mode="result")
                    else:
                        verified = status.startswith("verified")
                        self.voice_popup.update(event[2], event[1], SIGNAL if verified else ERROR_COLOR,
                                                mode="success" if verified else "error")

                elif kind == "feedback_saved":
                    _, window, actions, status, feedback, result, error = event
                    if window.winfo_exists():
                        for button in actions.winfo_children():
                            button.configure(state="normal")
                        if result:
                            feedback.update(result)
                        status.configure(text=error or ("Corrección recordada." if result["remember"] else "Feedback guardado."))

                elif kind == "capture":
                    self._show_capture(event[1])
                    if not self.busy:
                        self.status.configure(text="Captura lista", fg=SIGNAL)

                elif kind == "capture_error":
                    log(event[1])
                    if not self.busy:
                        self.status.configure(text="No pude tomar la captura", fg=ERROR_COLOR)

        except queue.Empty:
            pass

        self._drain_job = self.root.after(40, self._drain)

    def _replace_pending(self, text: str, tag: str, links=()) -> None:
        job = getattr(self, "_pending_job", None)
        if job:
            try:
                self.root.after_cancel(job)
            except tk.TclError:
                pass
            self._pending_job = None
        try:
            self.transcript.configure(state="normal")
            self.transcript.delete("pending", "end-1c")
            self.transcript.configure(state="disabled")
        except tk.TclError:
            pass
        self._append(text, tag, links)

    def _show_details(self, payload, elapsed):
        from tkinter import messagebox

        models = payload.get("models_used") or [payload.get("model_used", "?")]
        lines = [f"Modelo: {', '.join(models)}", f"Duración: {elapsed:.1f} s"]
        if payload.get("browser"):
            lines.append(f"Navegador: {payload['browser']}")
        if payload.get("fallback_activated"):
            lines.append("Se usó el respaldo remoto.")
        messagebox.showinfo("Detalles de la tarea", "\n".join(lines), parent=self.root)

    def _finish(self) -> None:
        self.busy = False
        self.task_id = None
        self.active_voice_command = None
        self._stop_activity()
        self.send_button._command = self._send
        self.send_button.set_enabled(self.connected, "Enviar")
        if self.root.state() != "withdrawn":
            self.entry.focus_set()

    # ------------------------------------------------------------- captura ---
    def _capture_screen(self) -> None:
        if self.busy or not self.connected:
            return
        self.status.configure(text="Capturando pantalla…", fg=ACCENT)
        threading.Thread(target=self._capture_worker, daemon=True).start()

    def _capture_worker(self) -> None:
        try:
            token = http_json("/control/bootstrap-token", timeout=10).get("token", "")
            if not token:
                token = os.getenv("CONTROL_API_TOKEN", "")
            if not token:
                try:
                    from config import settings

                    token = settings.control_api_token
                except Exception:
                    token = ""
            result = http_json(
                "/control/execute",
                {"tool_name": "capture_screen", "arguments": {}},
                headers={"Authorization": f"Bearer {token}"},
            )
            self.events.put(("capture", result["result"]["data"]))
        except Exception as exc:
            self.events.put(("capture_error", str(exc)))

    def _show_capture(self, base64_png: str) -> None:
        try:
            from PIL import Image, ImageTk
        except ImportError:
            self._append("Instala Pillow para ver capturas.", "error")
            return

        image = Image.open(__import__("io").BytesIO(base64.b64decode(base64_png)))
        image.thumbnail((1100, 650))

        window = tk.Toplevel(self.root)
        window.title("Pantalla")
        apply_panel_opacity(window)
        window.attributes("-topmost", True)
        window.configure(bg=BG)

        photo = ImageTk.PhotoImage(image)
        label = tk.Label(window, image=photo, bg=BG)
        label.image = photo
        label.pack()
        label.bind("<Button-1>", lambda _event: window.destroy())
        window.bind("<Escape>", lambda _event: window.destroy())


def open_instance_handles():
    """Reserva la instancia y abre el evento que comparte con zero.bat."""
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateEventW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    for operation in (kernel32.SetEvent, kernel32.CloseHandle):
        operation.argtypes = (wintypes.HANDLE,)
        operation.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD

    event = kernel32.CreateEventW(None, False, False, r"Local\ZeroOverlayShow")
    if not event:
        raise ctypes.WinError(ctypes.get_last_error())
    calibration_event = kernel32.CreateEventW(None, False, False, r"Local\ZeroOverlayCalibrate")
    if not calibration_event:
        error = ctypes.get_last_error()
        kernel32.CloseHandle(event)
        raise ctypes.WinError(error)
    tas_event = kernel32.CreateEventW(None, False, False, r"Local\ZeroOverlayTAS")
    if not tas_event:
        error = ctypes.get_last_error()
        kernel32.CloseHandle(calibration_event)
        kernel32.CloseHandle(event)
        raise ctypes.WinError(error)
    mutex = kernel32.CreateMutexW(None, False, r"Local\ZeroOverlayInstance")
    error = ctypes.get_last_error()
    if not mutex:
        kernel32.CloseHandle(tas_event)
        kernel32.CloseHandle(calibration_event)
        kernel32.CloseHandle(event)
        raise ctypes.WinError(error)
    return kernel32, event, calibration_event, tas_event, mutex, error == 183


def launcher_python() -> Path:
    for parts in (
        ("venv313", "Scripts", "pythonw.exe"),
        ("venv312", "Scripts", "pythonw.exe"),
        ("venv", "Scripts", "pythonw.exe"),
    ):
        candidate = BASE_DIR.joinpath(*parts)
        if candidate.exists():
            return candidate
    return Path(sys.executable)


def launch_zero_overlay() -> None:
    try:
        subprocess.Popen(
            [str(launcher_python()), str(BASE_DIR / "zero_chat.py"), *sys.argv[1:]],
            cwd=str(BASE_DIR),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            close_fds=True,
        )
    except OSError as exc:
        log(f"No pude reiniciar Zero: {exc}")


def _warm_app_catalog() -> None:
    """Prepara los índices del menú Inicio sin retrasar el arranque de la ventana."""
    try:
        from tools.apps import warm_voice_indexes

        warm_voice_indexes()
    except Exception:
        pass


def main() -> None:
    calibrate = "--calibrate" in sys.argv
    edit_tas = "--tas" in sys.argv
    if "--doctor" in sys.argv:
        from tools.doctor import main as doctor_main

        raise SystemExit(doctor_main())
    background = "--background" in sys.argv or calibrate or edit_tas
    if os.name != "nt":
        if run_overlay(background, calibrate=calibrate, edit_tas=edit_tas):
            launch_zero_overlay()
        return

    kernel32, event, calibration_event, tas_event, mutex, already_running = open_instance_handles()
    restart = False
    try:
        if already_running:
            if edit_tas or calibrate or not background:
                target = tas_event if edit_tas else calibration_event if calibrate else event
                if not kernel32.SetEvent(target):
                    raise ctypes.WinError(ctypes.get_last_error())
            return
        restart = run_overlay(
            background,
            open_requested=lambda: kernel32.WaitForSingleObject(event, 0) == 0,
            calibration_requested=lambda: kernel32.WaitForSingleObject(calibration_event, 0) == 0,
            tas_requested=lambda: kernel32.WaitForSingleObject(tas_event, 0) == 0,
            calibrate=calibrate,
            edit_tas=edit_tas,
        )
    finally:
        for handle in (mutex, event, calibration_event, tas_event):
            kernel32.CloseHandle(handle)
    if restart:
        launch_zero_overlay()


def run_overlay(background, open_requested=None, calibration_requested=None, tas_requested=None, *,
                calibrate=False, edit_tas=False) -> None:
    from core import crash_log

    crash_log.install()
    try:
        from dotenv import load_dotenv

        load_dotenv(BASE_DIR / ".env")
    except Exception:
        pass

    set_app_user_model_id(APP_ID)
    threading.Thread(target=_warm_app_catalog, daemon=True, name="zero-warm-apps").start()
    enable_dpi_awareness()
    root = tk.Tk()
    crash_log.attach_tk(root)
    root.title("ZERO")
    apply_tk_icon(root)
    apply_tk_scaling(root)
    voice = "--no-voice" not in sys.argv and os.getenv("ZERO_VOICE", "1") != "0"
    if background:
        os.environ.setdefault("OLLAMA_MODEL", "qwen2.5:0.5b")
        os.environ.setdefault("PRIMARY_MODEL", os.environ["OLLAMA_MODEL"])
        root.withdraw()
    try:
        chat = ZeroChat(root, background=background, voice_enabled=voice)
        if voice:
            from core.wake_word import listen_for_wake_word
            threading.Thread(
                target=listen_for_wake_word,
                args=(
                    lambda: chat.events.put(("wake_word",)),
                    lambda command: chat.events.put(("voice_command", command)),
                    log,
                    chat.voice_session,
                    lambda level: setattr(chat, "voice_level", level),
                    chat._voice_listener_busy,
                ),
                kwargs={"music_titles": os.name == "nt", "ai_active": lambda: chat.ai_mode,
                        "push_to_talk": chat._tas_hotkeys.push_to_talk_state,
                        "on_push_to_talk": lambda waiting: chat.events.put(("push_to_talk", waiting)),
                        "music_selection": chat._listening_for_choice,
                        "continuous": lambda: chat._handsfree,
                        "on_music_choice": lambda generation, number: chat.events.put(("music_voice_choice", generation, number))},
                daemon=True,
            ).start()
            # Los índices de apps tardan ~1 s: se preparan antes de la primera orden.
            def warm():
                try:
                    from tools.apps import warm_voice_indexes

                    warm_voice_indexes()
                except Exception:
                    pass

            threading.Thread(target=warm, daemon=True).start()
    except Exception as exc:  # pragma: no cover
        log(f"fatal: {exc}")
        from tkinter import messagebox

        messagebox.showerror("ZERO", f"No se pudo iniciar el overlay:\n{exc}")
        raise

    def start_after_first_paint():
        try:
            if not root.winfo_exists():
                return
        except tk.TclError:
            return
        chat.sync_discord_presence()
        chat.sync_mini_player()

    # El mini reproductor cuesta ~0,4-0,9 s por monitor: primero pinta el chat.
    root.after(150, start_after_first_paint)
    if calibrate:
        chat._show_voice_calibration()
    if edit_tas:
        chat._show_tas_editor()
    if open_requested is not None:
        def poll_open_request():
            if open_requested():
                chat._show_window()
            if calibration_requested is not None and calibration_requested():
                chat._show_voice_calibration()
            if tas_requested is not None and tas_requested():
                chat._show_tas_editor()
            root.after(150, poll_open_request)

        root.after(150, poll_open_request)
    tray = None
    if os.name == "nt":
        try:
            from core.notification_area import NotificationArea

            tray = NotificationArea(root, (
                ("Abrir Zero", chat._show_window),
                ("Abrir navegador de Zero…", chat._show_browser),
                ("Cerrar navegador de Zero", chat._close_browser),
                ("Configuración", chat._show_settings),
                ("Secuencias TAS…", chat._show_tas_editor),
                ("Reiniciar Zero", chat._restart),
                ("Salir de Zero", root.destroy),
            ), log, lambda action: chat.events.put(("tray_action", action)))
        except Exception as exc:
            log(f"Área de notificación de Zero: {exc}")
    try:
        root.mainloop()
    finally:
        try:
            if tray is not None:
                tray.close()
        finally:
            from core.zero_browser import zero_browser

            try:
                zero_browser.close()
            finally:
                chat._tas_hotkeys.close()
    return chat._restart_requested


if __name__ == "__main__":
    main()
