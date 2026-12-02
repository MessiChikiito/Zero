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
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import uuid
import urllib.error
import urllib.request
from urllib.parse import quote, urlsplit
from pathlib import Path
from tkinter import font as tkfont

BASE_DIR = Path(__file__).resolve().parent
BASE_URL = os.getenv("ZERO_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
SESSION_ID = os.getenv("ZERO_SESSION_ID", "overlay")
LOGS_DIR = BASE_DIR / "logs"

BG = "#0b0c12"
PANEL = "#12141e"
SURFACE = "#1a1d2b"
BORDER = "#303447"
TEXT = "#eff0fa"
MUTED = "#a6acc0"
ACCENT = "#f4fc51"
CYAN = "#57eadb"
MAGENTA = "#ff759d"
USER_COLOR = "#ecf3a0"
ERROR_COLOR = "#ff91a4"
SYSTEM_COLOR = "#a6acc0"
PLACEHOLDER = "Pregúntame o pídeme una acción…"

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
    "verified": CYAN, "unverified": ACCENT, "blocked": ERROR_COLOR, "stopped": MUTED,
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


def paint_mark(canvas):
    cut_panel(canvas, 0, 0, 36, 32, fill=ACCENT)
    canvas.create_line(10, 9, 25, 9, 11, 23, 26, 23, fill=BG, width=3)


def paint_close(canvas, color):
    canvas.create_line(10, 10, 18, 18, fill=color, width=2, capstyle="round")
    canvas.create_line(18, 10, 10, 18, fill=color, width=2, capstyle="round")


def paint_options(canvas, color):
    for x in (8, 14, 20):
        canvas.create_oval(x - 1, 13, x + 1, 15, fill=color, outline=color)


def paint_chat(canvas, color):
    canvas.create_polygon(6, 7, 22, 7, 22, 18, 14, 18, 9, 22, 9, 18, 6, 18,
                          fill="", outline=color, width=2)
    canvas.create_line(10, 11, 18, 11, fill=color)
    canvas.create_line(10, 14, 16, 14, fill=color)


def paint_settings(canvas, color):
    canvas.create_oval(8, 8, 20, 20, outline=color, width=2)
    canvas.create_oval(12, 12, 16, 16, outline=color, width=1)
    for index in range(8):
        angle = index * math.tau / 8
        dx, dy = math.cos(angle), math.sin(angle)
        canvas.create_line(14 + 6 * dx, 14 + 6 * dy, 14 + 9 * dx, 14 + 9 * dy,
                           fill=color, width=2)


def paint_grip(canvas, color):
    for offset in (0, 4, 8):
        canvas.create_line(14 - offset, 14, 14, 14 - offset, fill=color, width=1)


def smootherstep(progress: float) -> float:
    """Curva con arranque y frenada suaves (velocidad cero en ambos extremos)."""
    progress = min(1.0, max(0.0, progress))
    return progress * progress * progress * (progress * (progress * 6 - 15) + 10)


FRAME_MS = 16


def motion_enabled():
    return os.getenv("ZERO_ANIM", "1").strip() != "0"


def animate_frames(window, duration_ms, paint, *, motion=True, on_done=None):
    """Pinta el progreso de una transición y devuelve una función para cancelarla."""
    started = time.monotonic()
    animated = motion and duration_ms > 0
    job = None
    cancelled = False

    def step():
        nonlocal job
        job = None
        if cancelled:
            return
        progress = min(1.0, (time.monotonic() - started) * 1000 / duration_ms) if animated else 1.0
        try:
            paint(smootherstep(progress))
            if progress < 1.0:
                job = window.after(FRAME_MS, step)
            elif on_done is not None:
                on_done()
        except tk.TclError:
            return

    def cancel():
        nonlocal job, cancelled
        cancelled = True
        if job is not None:
            try:
                window.after_cancel(job)
            except tk.TclError:
                pass
            job = None

    step()
    return cancel


def sound(event: str) -> None:
    try:
        from core.feedback import play

        play(event)
    except Exception:
        pass


class IconButton(tk.Canvas):
    """Botón con icono vectorial: los emojis se ven irregulares en Tk."""

    def __init__(self, parent, painter, command, size=28, fg=MUTED, hover=ACCENT, bg=PANEL):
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
        fill = "#ffffa4" if hover else ACCENT
        if not self._enabled:
            fill = SURFACE
        width, height = int(self["width"]), int(self["height"])
        cut_panel(self, 1, 1, width - 1, height - 1, fill=fill,
                  outline=CYAN if self.focus_get() == self else fill)
        self.create_text(
            width // 2, height // 2, text=self._text,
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

    WIDTH = 453
    HEIGHT = 159
    MARGIN = 32
    TOP = 36
    BACKGROUND = "#10141f"
    SLIDE_MS = 430
    HIDE_MS = 330
    ART_SIZE = (122, 91)

    def __init__(self, root, open_chat, on_close=None, input_level=None, open_settings=None):
        from PIL import ImageTk

        from core.app_settings import voice_style
        from core.voice_animation import render

        self.window = tk.Toplevel(root)
        self.window.withdraw()
        self.window.title("Zero · Voz")
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.attributes("-alpha", 0.0)
        self._pulse_job = None
        self._on_close = on_close
        self._input_level = 0.0
        self._read_input_level = input_level
        self._level = 0.0
        self._style = voice_style()
        self._phase = 0.0
        self._last_frame = time.monotonic()
        self._glyph_mix = 0.0
        self._glyph_color = CYAN
        self._offset = 48
        self._alpha = 0.0
        self._cancel_transition = lambda: None
        self._cancel_accent = lambda: None
        self._accent = CYAN
        self._leaving = False
        self._motion = motion_enabled()

        transparent = "#ff00ff" if os.name == "nt" else self.BACKGROUND
        if os.name == "nt":
            self.window.attributes("-transparentcolor", transparent)
        canvas = tk.Canvas(self.window, width=self.WIDTH, height=self.HEIGHT,
                           bg=transparent, highlightthickness=0, bd=0)
        canvas.pack()
        self.canvas = canvas

        canvas.create_polygon(
            1, 12, 12, 1, 439, 1, 451, 13, 451, 145, 439, 157, 13, 157, 1, 145,
            fill=self.BACKGROUND, outline="#354057",
        )
        self.edge = canvas.create_rectangle(17, 17, 20, 34, width=0, fill=self._accent)
        canvas.create_text(28, 25, text="Zero · Voz", anchor="w", fill=TEXT, font=("Segoe UI", -14, "bold"))
        canvas.create_line(17, 43, 434, 43, fill="#283247")
        for x, painter, action in (
            (350, paint_chat, open_chat), (387, paint_settings, open_settings), (423, paint_close, self.hide),
        ):
            if action is not None:
                button = IconButton(canvas, painter, action, fg=MUTED, hover=CYAN, bg=self.BACKGROUND)
                canvas.create_window(x, 23, window=button)
        self._art = ImageTk.PhotoImage(render(self._style, self.ART_SIZE, 0, 0), master=canvas)
        self._art_item = canvas.create_image(80, 98, image=self._art)
        canvas.create_rectangle(19, 52, 141, 144, outline="#2c3b54")
        self.glyph = canvas.create_text(80, 98, font=("Segoe UI Symbol", -29), state="hidden")
        self.status = canvas.create_text(155, 63, width=281, anchor="nw", font=("Segoe UI", -22, "bold"))
        self.message = canvas.create_text(156, 99, width=270, anchor="nw",
                                          fill="#b8c4d8", font=("Segoe UI", -14))

    def set_style(self, style):
        self._style = style
        if self.window.state() != "withdrawn" and not self._leaving:
            self._cancel_jobs()
            self._paint_motion()

    def show(self):
        from core.app_settings import voice_style

        self._style = voice_style()
        if self.window.state() == "withdrawn":
            self._offset, self._alpha = (48, 0.0) if self._motion else (0, 1.0)
            self._paint_position(self._offset, self._alpha)
            self.window.deiconify()
            self.window.lift()
            self._transition(0, 1.0, self.SLIDE_MS)
        elif self._leaving:
            self._transition(0, 1.0, self.SLIDE_MS)
        self._leaving = False
        self.update("Escuchando", "Pídeme algo. Di «cerrar» para salir.", mode="listen")

    def set_input_level(self, value):
        self._input_level = value
        if (value > 0.10 and self._pulse_job is None and self._motion
                and self.window.state() != "withdrawn" and not self._leaving):
            self._paint_motion()

    def update(self, status, message, color=CYAN, *, mode="working"):
        self._cancel_jobs()
        self._mode = mode
        self._last_frame = time.monotonic()
        self.canvas.itemconfigure(self.status, text=status, fill=TEXT)
        self.canvas.itemconfigure(self.message, text=message)
        self._transition_accent(color)
        glyph = {"question": "?", "success": "✓", "error": "!", "result": "→"}.get(mode)
        if glyph:
            self._glyph_color = color
            self.canvas.itemconfigure(self.glyph, text=glyph)
        if self.window.state() != "withdrawn" and not self._leaving:
            self._paint_motion()

    def _paint_motion(self):
        from PIL import Image

        from core.voice_animation import BACKDROP, render

        now = time.monotonic()
        delta = min(0.05, max(0.001, now - self._last_frame))
        self._last_frame = now
        self._pulse_job = None
        if self._motion:
            if self._read_input_level is not None:
                self._input_level = self._read_input_level()
            level = min(1.0, max(0.0, self._input_level))
            response = 1 - math.exp(-delta / (0.065 if level > self._level else 0.23))
            self._level += (level - self._level) * response
            self._phase += delta * (0.85 + self._level * 1.15)
        target = 1.0 if self._mode in {"question", "success", "error", "result"} else 0.0
        if self._motion:
            self._glyph_mix += (target - self._glyph_mix) * (1 - math.exp(-delta / 0.09))
        else:
            self._glyph_mix = target
        if abs(target - self._glyph_mix) < 0.005:
            self._glyph_mix = target

        if self._glyph_mix < 1:
            frame = render(self._style, self.ART_SIZE, self._phase, self._level)
            if self._glyph_mix > 0:
                frame = Image.blend(frame, Image.new("RGB", self.ART_SIZE, BACKDROP), self._glyph_mix)
            self._art.paste(frame)
        self.canvas.itemconfigure(self._art_item, state="hidden" if self._glyph_mix == 1 else "normal")
        if self._glyph_mix > 0:
            bg = self.canvas.winfo_rgb(BACKDROP)
            fg = self.canvas.winfo_rgb(self._glyph_color)
            color = "#" + "".join(
                f"{round((a + (b - a) * self._glyph_mix) / 257):02x}" for a, b in zip(bg, fg)
            )
            self.canvas.itemconfigure(self.glyph, fill=color, state="normal")
        else:
            self.canvas.itemconfigure(self.glyph, state="hidden")
        active = (self._mode in {"listen", "working"} or self._level >= 0.07
                  or self._glyph_mix != target)
        if self._motion and active:
            self._pulse_job = self.window.after(FRAME_MS, self._paint_motion)

    def suspend(self):
        self._cancel_transition()
        self._cancel_accent()
        self._cancel_jobs()
        self._leaving = False
        self.window.withdraw()

    def hide(self):
        if self._on_close is not None:
            self._on_close()
        self._input_level = self._level = 0.0
        self._cancel_accent()
        self._cancel_jobs()
        if self._leaving or self.window.state() == "withdrawn":
            return
        self._leaving = True
        self._transition(36, 0.0, self.HIDE_MS)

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

    def _paint_position(self, offset, alpha):
        self._offset, self._alpha = offset, alpha
        x = max(0, self.window.winfo_screenwidth() - self.WIDTH - self.MARGIN)
        self.window.geometry(f"+{round(x + offset)}+{self.TOP}")
        self.window.attributes("-alpha", round(alpha, 3))

    def _transition(self, end_offset, end_alpha, duration):
        self._cancel_transition()
        offset, alpha = self._offset, self._alpha

        def paint(progress):
            self._paint_position(offset + (end_offset - offset) * progress,
                                 alpha + (end_alpha - alpha) * progress)

        self._cancel_transition = animate_frames(
            self.window, duration, paint, motion=self._motion,
            on_done=self.window.withdraw if end_alpha == 0 else None,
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
        self.window.geometry("+120+120")
        self.window.attributes("-topmost", True)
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
        ttk.Button(toolbar, text="Actualizar", command=self.refresh).pack(side="left", padx=(8, 0))

        wrapper = ttk.Frame(panel)
        wrapper.pack(fill="both", expand=True, pady=(10, 8))
        self.text = tk.Text(
            wrapper, width=104, height=26, wrap="none", font=("Consolas", 10),
            bg="#0d1016", fg="#d8e2ea", insertbackground="#d8e2ea", relief="flat",
        )
        scroll = ttk.Scrollbar(wrapper, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)

        actions = ttk.Frame(panel)
        actions.pack(fill="x")
        self.status = tk.StringVar()
        ttk.Label(actions, textvariable=self.status).pack(side="left")
        ttk.Button(actions, text="Vaciar archivo", command=self._clear).pack(side="right")
        ttk.Button(actions, text="Abrir carpeta", command=self._open_folder).pack(side="right", padx=(0, 8))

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
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                lines = handle.readlines()[-self.MAX_LINES:]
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


class SettingsWindow:
    """Registro de actividad y frases de voz, en una sola ventana."""

    def __init__(self, root, open_tas=None, on_visual=None):
        from tkinter import ttk

        from core.app_settings import activity_log_enabled
        from core.editor_style import style_editor
        from core.voice_settings import read_settings

        self.root = root
        self.window = tk.Toplevel(root)
        self.window.title("Zero · Configuración")
        self.window.geometry("660x490+56+92")
        self.window.minsize(620, 470)
        self._viewer = None

        outer = ttk.Frame(self.window, padding=18)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Configuración", font=("Segoe UI", 21, "bold")).pack(anchor="w", pady=(0, 10))
        self.tabs = ttk.Notebook(outer)
        self.tabs.pack(fill="both", expand=True)
        self.voice_tab = ttk.Frame(self.tabs, padding=14)
        appearance = ttk.Frame(self.tabs, padding=14)
        general = ttk.Frame(self.tabs, padding=14)
        self.tabs.add(self.voice_tab, text="Comandos de voz")
        self.tabs.add(appearance, text="Animación de voz")
        self.tabs.add(general, text="General")
        panel = self.voice_tab
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(3, weight=1)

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
        if open_tas is not None:
            ttk.Button(picker, text="Abrir TAS…", command=open_tas).pack(side="left", padx=(6, 0))

        ttk.Label(panel, text="Frases alternativas · Una por línea").grid(row=2, sticky="w")
        self.phrases = tk.Text(
            panel, width=1, height=2, wrap="word", font=("Segoe UI", 11),
            bg="#171d2a", fg="#edf2ff", insertbackground="#83e3cb", selectbackground="#345b5a",
            undo=True, padx=9, pady=7, borderwidth=0, highlightthickness=1, highlightbackground="#334056",
        )
        self.phrases.grid(row=3, sticky="nsew", pady=(4, 7))

        buttons = ttk.Frame(panel)
        buttons.grid(row=4, sticky="ew", pady=(1, 8))
        save = ttk.Button(buttons, text="Guardar frases", command=self._save)
        save.pack(side="left")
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

        ttk.Label(general, text="Registro", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.log_enabled = tk.BooleanVar(value=activity_log_enabled())
        ttk.Checkbutton(
            general, text="Guardar registro de actividad y de llamadas al modelo",
            variable=self.log_enabled, command=self._toggle_log,
        ).pack(anchor="w", pady=(7, 0))
        self.trace = tk.BooleanVar(value=read_settings()["trace"] is not False)
        ttk.Checkbutton(
            general, text="Registrar transcripciones y decisiones de voz",
            variable=self.trace, command=self._toggle_trace,
        ).pack(anchor="w", pady=4)
        ttk.Button(general, text="Ver registros…", command=self._open_logs).pack(anchor="w", pady=(1, 12))
        ttk.Separator(general).pack(fill="x", pady=(4, 12))
        ttk.Label(general, text="Discord en segundo plano", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.discord_link = ttk.Button(general, text="Vincular Discord…", command=self._link_discord)
        self.discord_link.pack(anchor="w", pady=(7, 0))

        self.status = tk.StringVar()
        self._build_animation_tab(appearance, on_visual)
        ttk.Label(outer, textvariable=self.status, wraplength=595, justify="left").pack(
            fill="x", anchor="w", pady=(8, 0),
        )
        style_editor(self.window, save)
        self.target = None
        self._refresh_actions()
        self._load()
        self.window.lift()

    def _build_animation_tab(self, panel, on_visual):
        from tkinter import ttk

        from PIL import ImageTk

        from core.app_settings import save_settings, voice_style
        from core.voice_animation import BACKDROP, STYLES, render

        size = (250, 168)
        self.visual_choice = tk.StringVar(value=STYLES[voice_style()])
        ids = {name: key for key, name in STYLES.items()}
        ttk.Label(panel, text="Estilo del indicador de voz", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.visual_picker = ttk.Combobox(panel, values=list(ids), state="readonly", textvariable=self.visual_choice)
        self.visual_picker.pack(fill="x", pady=(4, 10))
        preview = tk.Canvas(panel, width=size[0], height=size[1], bg=BACKDROP, highlightthickness=0)
        art = ImageTk.PhotoImage(render(voice_style(), size, 0, 0), master=preview)
        preview.create_image(0, 0, image=art, anchor="nw")
        preview.pack(anchor="center")
        self._visual_preview = art
        phase = 0.0
        last = time.monotonic()
        sample = None
        job = None
        animate = motion_enabled()

        def paint():
            nonlocal phase, last, job
            job = None
            now = time.monotonic()
            elapsed = now - sample if sample is not None else 0
            level = (0.35 + 0.55 * abs(math.sin(elapsed * 9))) * math.sin(math.pi * elapsed / 2.8)
            level = level if 0 < elapsed < 2.8 else 0
            phase += min(0.05, now - last) * (0.9 + level)
            last = now
            art.paste(render(ids[self.visual_choice.get()], size, phase if animate else 0, level))
            if preview.winfo_ismapped() and animate:
                job = preview.after(25, paint)

        def start(_event=None):
            nonlocal last
            if job is None:
                last = time.monotonic()
                paint()

        def stop(_event=None):
            nonlocal job, sample
            sample = None
            if job is not None:
                preview.after_cancel(job)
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

        preview.bind("<Map>", start)
        preview.bind("<Unmap>", stop)
        preview.bind("<Destroy>", stop)
        self.visual_picker.bind("<<ComboboxSelected>>", choose)
        ttk.Button(panel, text="Simular voz", command=demo).pack(pady=(10, 0))

    def _refresh_actions(self):
        from core.tas_sequences import load_sequences, sequence_command
        from core.wake_word import editable_commands

        try:
            self.tas_actions = {
                f"TAS · {sequence['name']}": sequence_command(key)
                for key, sequence in load_sequences().items()
            }
        except ValueError:
            self.tas_actions = {}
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
        self.window.lift()

    def _link_discord(self):
        from tkinter import simpledialog

        from core.discord_rpc import DiscordRPCError, link_discord

        client_id = simpledialog.askstring(
            "Vincular Discord", "Application ID de tu aplicación de Discord", parent=self.window,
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
    """Captura muestras explícitas en una ventana independiente del chat."""

    def __init__(self, root):
        from core.voice_profile import MAX_SAMPLES, load_profile

        self.window = tk.Toplevel(root)
        self.window.title("Zero · Calibrar voz")
        self.window.resizable(False, False)
        self.window.attributes("-topmost", True)
        self.window.configure(bg=PANEL)
        self.events = queue.SimpleQueue()
        panel = tk.Frame(self.window, bg=PANEL, padx=26, pady=24)
        panel.pack()
        tk.Label(panel, text="Calibra tu voz", bg=PANEL, fg=TEXT,
                 font=("Segoe UI", 18, "bold"), anchor="w").pack(fill="x")
        tk.Label(panel, text="Presiona y di «Oye Zero» cuando aparezca el aviso.",
                 bg=PANEL, fg=MUTED, font=("Segoe UI", 10), anchor="w").pack(fill="x", pady=(5, 14))
        count = len(load_profile())
        self.status = tk.Label(panel, text=f"Muestras guardadas: {count}/{MAX_SAMPLES}",
                               bg=PANEL, fg=MUTED, font=("Segoe UI", 10), wraplength=310,
                               height=3, justify="left", anchor="w")
        self.status.pack(fill="x", pady=(0, 8))
        buttons = tk.Frame(panel, bg=PANEL)
        buttons.pack(anchor="w")
        self.button = tk.Button(buttons, text="Grabar muestra", command=self._record,
                                bg=CYAN, fg=BG, activebackground=TEXT, activeforeground=BG,
                                relief="flat", padx=14, pady=6, font=("Segoe UI", 10, "bold"))
        self.button.pack(side="left")
        self.test_button = tk.Button(buttons, text="Probar activación", command=self._test_wake,
                                     bg=SURFACE, fg=TEXT, activebackground=BORDER, activeforeground=TEXT,
                                     relief="flat", padx=12, pady=6, font=("Segoe UI", 10, "bold"))
        self.test_button.pack(side="left", padx=(8, 0))
        self.command_button = tk.Button(panel, text="Probar orden", command=self._test_command,
                                        bg=SURFACE, fg=TEXT, relief="flat", padx=12, pady=6)
        self.command_button.pack(anchor="w", pady=(8, 0))
        self.window.after(60, self._drain)
        self.window.lift()
        self.button.focus_force()

    def _set_buttons(self, enabled):
        for button in (self.button, self.test_button, self.command_button):
            button.configure(state="normal" if enabled else "disabled")

    def _test_wake(self):
        self._run_diagnostic("wake")

    def _test_command(self):
        self._run_diagnostic("command")

    def _run_diagnostic(self, mode):
        from core.voice_profile import WAKE_DIAGNOSTIC

        self._set_buttons(False)
        prompt = "Di una orden, por ejemplo «Abre Discord»." if mode == "command" else "Di «Hola», «Hola Zero» u «Oye Zero» una vez."
        self.status.configure(text=prompt, fg=CYAN)
        WAKE_DIAGNOSTIC.start(mode)

        def check():
            result = WAKE_DIAGNOSTIC.poll()
            if result is None:
                self.window.after(120, check)
                return
            code, message = result
            detected = code == "detectada"
            self.status.configure(text=message, fg=CYAN if detected else ERROR_COLOR)
            self._set_buttons(True)
            log(f"Prueba de activación: {code}. {message}")
            sound("success" if detected else "error")

        self.window.after(120, check)

    def _record(self):
        from core.voice_profile import CALIBRATING, capture_sample

        if CALIBRATING.is_set():
            self.status.configure(text="Ya hay una muestra en curso.", fg=MUTED)
            return
        CALIBRATING.set()
        self._set_buttons(False)
        self.status.configure(text="Preparando el micrófono…", fg=MUTED)

        def worker():
            try:
                success, message = capture_sample(lambda: self.events.put(("recording", None)))
            except Exception as exc:
                log(f"Calibración de voz: {exc}")
                success, message = False, "No pude acceder al micrófono o al perfil. Inténtalo otra vez."
            finally:
                CALIBRATING.clear()
            self.events.put(("result", (success, message)))

        threading.Thread(target=worker, daemon=True).start()

    def _drain(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "recording":
                    self.status.configure(text="Ahora di «Oye Zero».", fg=CYAN)
                else:
                    success, message = payload
                    self.status.configure(text=message, fg=CYAN if success else ERROR_COLOR)
                    self._set_buttons(True)
                    sound("success" if success else "error")
        except queue.Empty:
            self.window.after(60, self._drain)


class DiscordTASEditor:
    """Captura puntos de Discord sin hacer clic en ellos."""

    def __init__(self, root):
        from core.discord_tas import STEPS, load_points

        self.window = tk.Toplevel(root)
        self.window.title("Zero · Editor TAS de Discord")
        self.window.geometry("+48+120")
        self.window.resizable(False, False)
        self.window.attributes("-topmost", True)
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
                               bg=CYAN, fg=BG, relief="flat", padx=9)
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
        self.window.lift()

    def _refresh(self, step):
        saved = step in self.points
        self.labels[step].configure(text="Guardado" if saved else "Sin marcar", fg=CYAN if saved else MUTED)

    def _mark(self, step):
        from core.discord_routine import _discord_window
        from core.discord_tas import capture_point, physical_pixels, save_points

        for button in self.controls:
            button.configure(state="disabled")

        def countdown(seconds):
            if seconds:
                self.status.configure(text=f"Coloca el cursor sobre {step.title()}… {seconds}", fg=CYAN)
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
                self.status.configure(text=f"Punto de {step.title()} guardado.", fg=CYAN)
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
            self.status.configure(text=f"El punto de {channel.title()} coincide. No se hizo clic.", fg=CYAN)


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
    try:
        LOGS_DIR.mkdir(exist_ok=True)
        with open(LOGS_DIR / "zero_ui.log", "a", encoding="utf-8") as handle:
            handle.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
    except OSError:
        pass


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


def ensure_local_ollama() -> None:
    from config import settings

    url = settings.ollama_base_url.replace("//localhost", "//127.0.0.1").rstrip("/")
    if urlsplit(url).hostname != "127.0.0.1":
        return

    def ready() -> bool:
        try:
            with urllib.request.urlopen(f"{url}/api/tags", timeout=0.5):
                return True
        except OSError:
            return False

    if ready():
        return
    executable = shutil.which("ollama")
    if not executable:
        return
    try:
        subprocess.Popen(
            [executable, "serve"],
            env={**os.environ, "OLLAMA_HOST": urlsplit(url).netloc},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        log(f"Ollama no arrancó: {exc}")
        return
    for _ in range(10):
        if ready():
            return
        time.sleep(0.25)


def ensure_server() -> str | None:
    ensure_local_ollama()
    if server_up():
        return None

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
    def __init__(self, root: tk.Tk, background: bool = False) -> None:
        self.root = root
        self.events: queue.Queue = queue.Queue()
        self.busy = False
        self.task_id = None
        self.connected = False
        self.starting_backend = False
        self.pending_voice_command = None
        self.active_voice_command = None
        self.accept_voice_command = False
        self.text_prompt = None
        self.text_prompt_deadline = 0.0
        self.voice_prompt = None
        self.phase = ""
        self.drag_offset = (0, 0)

        self._build()
        self.voice_session = threading.Event()
        self.voice_level = 0.0
        self.voice_popup = VoicePopup(
            root, self._show_window, self._close_voice_session,
            lambda: self.voice_level if self.voice_session.is_set() else 0.0,
            self._show_settings,
        )
        self._install_hotkey()
        self.root.after(40, self._drain)

        if not background:
            self._start_backend()

    # ------------------------------------------------------------------ UI ---
    def _build(self) -> None:
        self.root.overrideredirect(os.getenv("ZERO_WINDOWED") != "1")
        self.root.attributes("-topmost", True)
        self.root.configure(bg=BG)

        width, height = 464, 598
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        self.home_x = screen_w - width - 40
        self.home_y = screen_h - height - 80
        self._motion = motion_enabled()
        self._root_anim = lambda: None
        self._root_pose = None
        self._root_closing = False
        self._activity_job = None
        self.root.geometry(f"{width}x{height}+{self.home_x}+{self.home_y}")

        shell = tk.Frame(self.root, bg=BG, highlightbackground=BORDER, highlightthickness=1)
        shell.pack(fill="both", expand=True)

        header = tk.Frame(shell, bg=PANEL, height=62)
        header.pack(fill="x")
        header.pack_propagate(False)

        mark = tk.Canvas(header, width=36, height=32, bg=PANEL, highlightthickness=0)
        mark.pack(side="left", padx=(16, 10))
        paint_mark(mark)
        title = tk.Label(
            header, text="ZERO", bg=PANEL, fg=TEXT,
            font=tkfont.Font(family="Segoe UI Semibold", size=19),
        )
        title.pack(side="left")

        self.root.protocol("WM_DELETE_WINDOW", self._hide_window)
        self.close_button = IconButton(header, paint_close, self._hide_window, hover=MAGENTA)
        self.close_button.pack(side="right", padx=(2, 12))
        self.options_button = IconButton(header, paint_options, self._show_options)
        self.options_button.pack(side="right", padx=(2, 4))
        self.settings_button = IconButton(header, paint_settings, self._show_settings, hover=CYAN)
        self.settings_button.pack(side="right", padx=(2, 4))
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
        self.options_menu.add_separator()
        self.options_menu.add_command(label="Salir de Zero", command=self.root.destroy)

        for widget in (header, mark, title):
            widget.bind("<ButtonPress-1>", self._start_drag)
            widget.bind("<B1-Motion>", self._on_drag)

        rule = tk.Frame(shell, bg=BORDER, height=2)
        rule.pack(fill="x")
        self.rule_bar = rule
        self.rule_glow = tk.Frame(rule, bg=ACCENT, width=98, height=2)
        self.rule_glow.place(x=0, y=0)

        self.transcript = tk.Text(
            shell, bg=BG, fg=TEXT, bd=0, wrap="word", padx=20, pady=16,
            font=tkfont.Font(family="Segoe UI", size=10),
            insertbackground=TEXT, state="disabled", cursor="arrow",
            width=1, height=1, highlightthickness=0,
        )
        self.transcript.pack(fill="both", expand=True)
        self.transcript.tag_configure(
            "user", foreground=USER_COLOR, spacing1=12, spacing3=4,
            background="#1b201a", lmargin1=12, lmargin2=12, rmargin=12,
            font=tkfont.Font(family="Segoe UI Semibold", size=10),
        )
        self.transcript.tag_configure("assistant", foreground=TEXT, spacing1=2, spacing3=2)
        self.transcript.tag_configure("strong", font=("Segoe UI Semibold", 10))
        self.transcript.tag_configure("error", foreground=ERROR_COLOR, spacing1=4, spacing3=10)
        self.transcript.tag_configure(
            "system", foreground=SYSTEM_COLOR, spacing1=4, spacing3=8,
            font=tkfont.Font(family="Segoe UI", size=8),
        )
        self.transcript.tag_configure("intro", foreground=TEXT, spacing1=20, spacing3=10,
                                      font=("Segoe UI Semibold", 16))
        for key, color in TASK_COLORS.items():
            self.transcript.tag_configure(f"task_{key}", foreground=color, spacing1=4, spacing3=6,
                                          font=("Segoe UI", 9, "bold"))
        self.transcript.mark_set("pending", "1.0")
        self._append("¿Qué quieres hacer?", "intro")

        tk.Frame(shell, bg=BORDER, height=1).pack(fill="x")

        bottom = tk.Frame(shell, bg=PANEL)
        bottom.pack(fill="x")

        self.entry = tk.Text(
            bottom, height=2, width=1, bg=SURFACE, fg=MUTED, bd=0, wrap="word",
            padx=12, pady=8, font=tkfont.Font(family="Segoe UI", size=10),
            insertbackground=TEXT, highlightthickness=0, spacing1=0,
        )
        self.entry.pack(fill="x", padx=16, pady=(13, 6))
        self.entry.bind("<Return>", self._on_return)
        self.entry.bind("<Shift-Return>", lambda _event: None)
        self.entry.bind("<Key>", self._placeholder_clear)
        self.entry.bind("<FocusOut>", self._placeholder_restore)
        self._placeholder_active = True
        self.entry.insert("1.0", PLACEHOLDER)
        self.entry.focus_set()

        actions = tk.Frame(bottom, bg=PANEL)
        actions.pack(fill="x", padx=14, pady=(0, 10))

        status_box = tk.Frame(actions, bg=PANEL)
        status_box.pack(side="left", fill="x", expand=True)

        self.status = tk.Label(
            status_box, text="Conectando…", bg=PANEL, fg=MUTED,
            font=tkfont.Font(family="Segoe UI Semibold", size=9), anchor="w",
        )
        self.status.pack(anchor="w")
        self.send_button = PillButton(actions, "Enviar", self._send)
        self.send_button.pack(side="right", pady=4)
        self.send_button.set_enabled(False)

        grip = tk.Canvas(shell, width=16, height=16, bg=BG, highlightthickness=0, bd=0,
                         cursor="bottom_right_corner")
        grip.place(relx=1.0, rely=1.0, anchor="se")
        paint_grip(grip, CYAN)
        grip.bind("<B1-Motion>", self._resize)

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
        self.root.attributes("-alpha", 1.0)
        self.drag_offset = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def _on_drag(self, event) -> None:
        x = event.x_root - self.drag_offset[0]
        y = event.y_root - self.drag_offset[1]
        self.root.geometry(f"+{x}+{y}")

    def _resize(self, event) -> None:
        width = max(360, event.x_root - self.root.winfo_x())
        height = max(320, event.y_root - self.root.winfo_y())
        self.root.geometry(f"{width}x{height}")

    def _show_options(self):
        self.options_menu.entryconfigure(0, state="normal" if self.connected and not self.busy else "disabled")
        self.options_menu.entryconfigure(1, state="normal" if self.connected and not self.busy else "disabled")
        x = self.options_button.winfo_rootx()
        y = self.options_button.winfo_rooty() + self.options_button.winfo_height()
        self.options_menu.tk_popup(x, y)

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

        def paint(progress):
            current_x = start_x + (x - start_x) * progress
            current_alpha = start_alpha + (alpha - start_alpha) * progress
            self._root_pose = current_x, current_alpha
            self.root.geometry(f"+{round(current_x)}+{y}")
            self.root.attributes("-alpha", round(current_alpha, 3))

        def finish():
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
        self._tas_editor = TASEditor(self.root, self._execute_tas_from_editor, self._show_settings)

    @staticmethod
    def _execute_tas_from_editor(command, progress=None):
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
            settings = self._settings_window = SettingsWindow(self.root, self._show_tas_editor, self.voice_popup.set_style)
        settings.show_voice_action(command)

    def _show_voice_calibration(self):
        calibration = getattr(self, "_voice_calibration", None)
        if calibration is not None and calibration.window.winfo_exists():
            calibration.window.lift()
            calibration.button.focus_force()
            return
        self._voice_calibration = VoiceCalibration(self.root)

    def _show_health(self):
        from core.wake_word import LISTENER_STATUS

        window = tk.Toplevel(self.root)
        window.title("Zero · Estado")
        window.configure(bg=PANEL)
        window.geometry("480x300")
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
                  bg=CYAN, fg=BG, relief="flat", padx=12, pady=6).pack(anchor="w")
        threading.Thread(target=worker, daemon=True).start()
        window.after(100, poll)

    def _show_window(self) -> None:
        self.voice_popup.hide()
        x = getattr(self, "_parked_x", self.home_x)
        y = getattr(self, "_parked_y", self.home_y)
        reopening = self._root_closing
        self._root_closing = False
        if self.root.state() == "withdrawn":
            start_x, alpha = (x + 64, 0.0) if self._motion else (x, 1.0)
            self._root_pose = start_x, alpha
            self.root.geometry(f"+{start_x}+{y}")
            self.root.attributes("-alpha", alpha)
            self.root.deiconify()
            self.root.lift()
            self._animate_root(x, y, 1.0, 300)
            sound("open")
        else:
            self.root.lift()
            if reopening:
                self._animate_root(x, y, 1.0, 240)
        self.entry.focus_force()
        self._start_backend()
        log("overlay mostrado")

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
            self._activity_job = self.root.after(FRAME_MS if visible else 125, self._animate_activity)
        except tk.TclError:
            self._activity_job = None

    # ------------------------------------------------------------ messages ---
    def _append(self, text: str, tag: str, links=()) -> None:
        self.transcript.configure(state="normal")
        if self.transcript.index("end-1c") != "1.0":
            self.transcript.insert("end", "\n")
        cursor = 0
        verified = [url for url in links if urlsplit(url).scheme in {"http", "https"}]
        if verified:
            pattern = "|".join(map(re.escape, sorted(verified, key=len, reverse=True)))
            for match in re.finditer(pattern, text):
                self._insert_text(text[cursor:match.start()], tag)
                self._insert_link(match.group(), lambda value=match.group(): self._submit(f"Abre {value}", "agent"))
                cursor = match.end()
        self._insert_text(text[cursor:], tag)
        self.transcript.configure(state="disabled")
        self.transcript.see("end")

    def _insert_text(self, text, tag):
        if tag != "assistant":
            self.transcript.insert("end", text, tag)
            return
        for index, fragment in enumerate(re.split(r"\*\*([^*\n]+)\*\*", text)):
            self.transcript.insert("end", fragment, (tag, "strong") if index % 2 else tag)

    def _insert_link(self, label, callback):
        tag = f"link_{len(self.transcript.tag_names())}"
        self.transcript.tag_configure(tag, foreground=CYAN, underline=True)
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
        status = tk.Label(panel, wraplength=350, bg=PANEL, fg=CYAN)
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
                fg=BG if primary else TEXT, activebackground=CYAN, activeforeground=BG,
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
        if self.busy or not self.connected or self._placeholder_active:
            return
        message = self.entry.get("1.0", "end").strip()
        if not message:
            return

        from core.voice_intent import FOLLOWUP_CHOICES, discord_call_command, followup_answer, local_answer, normalize

        self.entry.delete("1.0", "end")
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
        intro = self.transcript.tag_ranges("intro")
        if intro:
            self.transcript.configure(state="normal")
            self.transcript.delete(*intro)
            self.transcript.configure(state="disabled")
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
        self.status.configure(text="En curso", fg=ACCENT)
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
        if self.transcript.index("end-1c") != "1.0":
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
        self.accept_voice_command = True
        sound("wake")
        self.voice_popup.show()
        if self.busy:
            self.voice_popup.update("En curso", "Zero ya está atendiendo una orden.", ACCENT)
            sound("ack")

    def _close_voice_session(self):
        self.voice_session.clear()
        self.voice_prompt = None
        self.accept_voice_command = False

    def _on_voice_command(self, command) -> None:
        from core.voice_intent import CLOSE_POPUP, FOLLOWUP_CHOICES, local_answer
        from core.wake_word import IDLE_NOTICE

        if command == CLOSE_POPUP:
            self.voice_popup.hide()
            return
        if not self.accept_voice_command or self.busy or self.pending_voice_command:
            return
        previous_prompt = self.voice_prompt
        self.voice_prompt = None
        reply = local_answer(command or "")
        if command in FOLLOWUP_CHOICES:
            self.voice_prompt = command
            self.voice_popup.update("Elige una opción", FOLLOWUP_CHOICES[command][0], ACCENT, mode="question")
            sound("question")
        elif reply:
            self._voice_feedback("Respuesta", reply)
            sound("success")
        elif command in (IDLE_NOTICE, ""):
            self.voice_popup.update("Pídeme algo", "Sigo escuchando. Di «cerrar» para salir.", mode="listen")
            sound("question")
        elif command is None:
            hint = FOLLOWUP_CHOICES[previous_prompt][0] if previous_prompt else "Para Discord, di «Llamada de Discord»."
            self.voice_popup.update("No entendí la orden", hint, ERROR_COLOR, mode="error")
            sound("error")
        else:
            self.voice_popup.update("Abriendo", self._voice_target(command), ACCENT)
            if self.connected:
                self._submit(command, "agent", voice=True)
            else:
                self.pending_voice_command = command
                self._start_backend()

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

    def _voice_feedback(self, status: str, message: str, color=CYAN) -> None:
        if self.voice_session.is_set() and self.voice_popup.window.state() == "withdrawn":
            self.voice_popup.show()
        mode = {CYAN: "success", ERROR_COLOR: "error"}.get(color, "result")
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
                    self._on_voice_wake()

                elif kind == "voice_command":
                    self._on_voice_command(event[1])

                elif kind == "reply":
                    payload, elapsed = event[1], event[2]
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
                        self.status.configure(text="Listo", fg=CYAN)
                    else:
                        self.status.configure(text="Listo", fg=CYAN)
                    sound("success" if task_status == "verified" else "done")
                    self._finish()

                elif kind == "progress":
                    if self.busy and event[1] == self.task_id and self.phase != PHASE_LABELS["stopping"]:
                        phase = PHASE_LABELS.get(event[2], self.phase)
                        if event[2].startswith("tas_step:"):
                            _, current, total = event[2].split(":")
                            phase = f"Ejecutando paso {current} de {total}"
                        if event[2] == "discord_focus" and self.phase != phase and self.active_voice_command:
                            self._voice_feedback("Discord necesita el foco", "Cambia a Discord con Alt+Tab.", ACCENT)
                            sound("question")
                        elif event[2] == "tas_focus" and self.phase != phase and self.active_voice_command:
                            self._voice_feedback("Activa la ventana", "Cambia a la aplicación guardada con Alt+Tab.", ACCENT)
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
                        self.status.configure(text="Sin conexión", fg=ERROR_COLOR)
                    else:
                        self.connected = True
                        self.status.configure(text="Listo", fg=CYAN)
                        self.send_button.set_enabled(True)
                        if command:
                            self._submit(command, "agent", voice=True)

                elif kind == "feedback":
                    self._feedback_dialog(event[1])

                elif kind == "feedback_error":
                    self._append(event[1], "error")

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
                        self.status.configure(text="Captura lista", fg=CYAN)

                elif kind == "capture_error":
                    log(event[1])
                    if not self.busy:
                        self.status.configure(text="No pude tomar la captura", fg=ERROR_COLOR)

        except queue.Empty:
            pass

        self.root.after(40, self._drain)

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


def main() -> None:
    calibrate = "--calibrate" in sys.argv
    edit_tas = "--tas" in sys.argv
    background = "--background" in sys.argv or calibrate or edit_tas
    if os.name != "nt":
        run_overlay(background, calibrate=calibrate, edit_tas=edit_tas)
        return

    kernel32, event, calibration_event, tas_event, mutex, already_running = open_instance_handles()
    try:
        if already_running:
            if edit_tas or calibrate or not background:
                target = tas_event if edit_tas else calibration_event if calibrate else event
                if not kernel32.SetEvent(target):
                    raise ctypes.WinError(ctypes.get_last_error())
            return
        run_overlay(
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


def run_overlay(background, open_requested=None, calibration_requested=None, tas_requested=None, *,
                calibrate=False, edit_tas=False) -> None:
    try:
        from dotenv import load_dotenv

        load_dotenv(BASE_DIR / ".env")
    except Exception:
        pass

    root = tk.Tk()
    root.title("ZERO")
    voice = "--no-voice" not in sys.argv and os.getenv("ZERO_VOICE", "1") != "0"
    if background:
        os.environ.setdefault("OLLAMA_MODEL", "qwen2.5:0.5b")
        os.environ.setdefault("PRIMARY_MODEL", os.environ["OLLAMA_MODEL"])
        root.withdraw()
    try:
        chat = ZeroChat(root, background=background)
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
                    lambda: chat.busy or chat.pending_voice_command is not None,
                ),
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
    root.mainloop()


if __name__ == "__main__":
    main()
