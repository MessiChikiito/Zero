"""Galería de efectos: todas las animaciones del mini reproductor con su vista previa.

Se abre desde la barra (menú del botón derecho) o desde Configuración, y al
pulsar una tarjeta el efecto se aplica en el acto al monitor que se esté
editando. Las miniaturas se dibujan en segundo plano, así la ventana aparece
al instante y se van rellenando.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import ttk

from PIL import ImageTk

from core import album_backdrop, ui_theme
from core.mini_player import _PATTERN_GROUPS, _PATTERN_LABELS
from core.ui_layout import mark_tool_window

THUMB_WIDTH, THUMB_HEIGHT = 112, 30
THUMB_FRAMES = 8
THUMB_PHASE = 3
COLUMNS = 5
DEFAULT_COLORS = [(32, 62, 66), (17, 24, 24)]


class PatternGallery:
    """Ventana con una tarjeta por efecto, filtro por nombre y selección al vuelo."""

    def __init__(self, master, *, current=None, on_pick=None, colors=None,
                 title="Efectos del reproductor"):
        self.master = master
        self.current = current
        self.on_pick = on_pick
        self.colors = list(colors or DEFAULT_COLORS)
        self.title = title
        self.window = None
        self._cards = {}
        self._photos = {}
        self._headers = []
        self._queue = queue.Queue()
        self._pump_job = None

    # ------------------------------------------------------------ ventana ---
    def open(self):
        if self.window is not None and self.window.winfo_exists():
            self.window.deiconify()
            self.window.lift()
            self.window.focus_force()
            return
        window = self.window = tk.Toplevel(self.master)
        window.title(f"Zero · {self.title}")
        window.configure(bg=ui_theme.BG)
        mark_tool_window(window)
        geometry = self._geometry(window)
        window.geometry(geometry)
        window.lift()
        try:
            window.focus_force()
        except tk.TclError:
            pass

        header = tk.Frame(window, bg=ui_theme.BG)
        header.pack(fill="x", padx=16, pady=(14, 6))
        tk.Label(header, text=self.title, bg=ui_theme.BG, fg=ui_theme.TEXT,
                 font=("Segoe UI", 13, "bold")).pack(side="left")
        self._count = tk.Label(header, text="", bg=ui_theme.BG, fg=ui_theme.MUTED,
                               font=("Segoe UI", 9))
        self._count.pack(side="left", padx=(10, 0))
        tk.Button(header, text="Cerrar", command=self.close, bg=ui_theme.SURFACE,
                  fg=ui_theme.TEXT, activebackground=ui_theme.SELECT,
                  activeforeground=ui_theme.ACCENT, bd=0, relief="flat", padx=12,
                  highlightthickness=0, cursor="hand2",
                  font=("Segoe UI", 9)).pack(side="right")

        search = tk.Frame(window, bg=ui_theme.BG)
        search.pack(fill="x", padx=16, pady=(0, 8))
        tk.Label(search, text="Buscar", bg=ui_theme.BG, fg=ui_theme.MUTED,
                 font=("Segoe UI", 9)).pack(side="left", padx=(0, 8))
        self._filter = tk.StringVar(master=window, value="")
        entry = ttk.Entry(search, textvariable=self._filter, width=26)
        entry.pack(side="left")
        entry.bind("<KeyRelease>", lambda _event: self._apply_filter())

        body = tk.Frame(window, bg=ui_theme.BG)
        body.pack(fill="both", expand=True, padx=(16, 6), pady=(0, 12))
        self._canvas = tk.Canvas(body, bg=ui_theme.BG, highlightthickness=0, bd=0)
        scrollbar = ttk.Scrollbar(body, orient="vertical", style="Zero.Vertical.TScrollbar",
                                  command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self._canvas.pack(side="left", fill="both", expand=True)
        self.grid = tk.Frame(self._canvas, bg=ui_theme.BG)
        self._grid_item = self._canvas.create_window((0, 0), window=self.grid, anchor="nw")
        self._canvas.bind("<Configure>", self._on_canvas)
        self.grid.bind("<Configure>", lambda _event: self._canvas.configure(
            scrollregion=self._canvas.bbox("all")))
        window.bind("<MouseWheel>", self._on_wheel)

        self._build_cards()
        self._start_thumbnails()
        window.protocol("WM_DELETE_WINDOW", self.close)

    def _geometry(self, window):
        screen_w = window.winfo_screenwidth()
        screen_h = window.winfo_screenheight()
        width = min(760, max(420, int(screen_w * 0.55)))
        height = min(680, max(360, int(screen_h * 0.62)))
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 3)
        return f"{width}x{height}+{x}+{y}"

    def close(self):
        self._stop_pump()
        if self.window is not None:
            try:
                self.window.destroy()
            except tk.TclError:
                pass
        self.window = None

    # -------------------------------------------------------------- tarjetas ---
    def _build_cards(self):
        row = 0
        total = 0
        for group_title, keys in _PATTERN_GROUPS:
            keys = [key for key in keys if key in album_backdrop.PATTERNS]
            if not keys:
                continue
            header = tk.Label(self.grid, text=group_title, bg=ui_theme.BG, fg=ui_theme.ACCENT,
                              font=("Segoe UI", 10, "bold"), anchor="w")
            header.grid(row=row, column=0, columnspan=COLUMNS, sticky="we",
                        padx=(2, 0), pady=(10, 2))
            self._headers.append((header, group_title))
            row += 1
            for index, key in enumerate(keys):
                card = self._build_card(key)
                card["frame"].grid(row=row + index // COLUMNS, column=index % COLUMNS,
                                   padx=4, pady=4, sticky="nsew")
                total += 1
            row += (len(keys) + COLUMNS - 1) // COLUMNS
        for column in range(COLUMNS):
            self.grid.columnconfigure(column, weight=1)
        self._count.configure(text=f"{total} efectos")
        self._apply_filter()

    def _build_card(self, key):
        frame = tk.Frame(self.grid, bg=ui_theme.PANEL, highlightthickness=2,
                         highlightbackground=ui_theme.BORDER, cursor="hand2")
        preview = tk.Label(frame, bg=ui_theme.PANEL, width=THUMB_WIDTH, height=THUMB_HEIGHT,
                           bd=0)
        preview.pack(padx=2, pady=(3, 0))
        name = tk.Label(frame, text=_PATTERN_LABELS.get(key, key), bg=ui_theme.PANEL,
                        fg=ui_theme.MUTED, font=("Segoe UI", 8), anchor="center")
        name.pack(fill="x", pady=(1, 3))
        card = {"frame": frame, "preview": preview, "name": name, "key": key}
        self._cards[key] = card
        for widget in (frame, preview, name):
            widget.bind("<Button-1>", lambda _event, name=key: self._pick(name))
            widget.bind("<Enter>", lambda _event, card=card: self._hover(card, True))
            widget.bind("<Leave>", lambda _event, card=card: self._hover(card, False))
        self._paint_card(key)
        return card

    def _paint_card(self, key):
        card = self._cards.get(key)
        if card is None:
            return
        selected = key == self.current
        colour = ui_theme.ACCENT if selected else ui_theme.BORDER
        try:
            card["frame"].configure(highlightbackground=colour,
                                    highlightcolor=colour)
            card["name"].configure(fg=ui_theme.TEXT if selected else ui_theme.MUTED,
                                   font=("Segoe UI", 8, "bold" if selected else "normal"))
        except tk.TclError:
            pass

    def _hover(self, card, inside):
        if card["key"] == self.current or not inside:
            return
        try:
            card["frame"].configure(highlightbackground=ui_theme.SELECT)
        except tk.TclError:
            pass

    def _pick(self, key):
        self.current = key
        for candidate in self._cards:
            self._paint_card(candidate)
        if self.on_pick is not None:
            self.on_pick(key)

    # ------------------------------------------------------------ miniaturas ---
    def _start_thumbnails(self):
        keys = list(self._cards)
        colors = list(self.colors)

        def work():
            for key in keys:
                try:
                    frames = album_backdrop.frames(colors, (THUMB_WIDTH, THUMB_HEIGHT), key,
                                                   count=THUMB_FRAMES)
                except Exception:
                    continue
                if not frames:
                    continue
                index = min(THUMB_PHASE, len(frames) - 1)
                self._queue.put((key, frames[index]))

        threading.Thread(target=work, daemon=True, name="zero-gallery-thumbs").start()
        self._pump()

    def _pump(self):
        self._pump_job = None
        if self.window is None:
            return
        dibujadas = 0
        while dibujadas < 4:
            try:
                key, image = self._queue.get_nowait()
            except queue.Empty:
                break
            self._show_thumbnail(key, image)
            dibujadas += 1
        try:
            self._pump_job = self.window.after(40, self._pump)
        except tk.TclError:
            self._pump_job = None

    def _show_thumbnail(self, key, image):
        card = self._cards.get(key)
        if card is None:
            return
        try:
            photo = ImageTk.PhotoImage(image, master=self.window)
        except tk.TclError:
            return
        self._photos[key] = photo
        try:
            card["preview"].configure(image=photo, width=THUMB_WIDTH, height=THUMB_HEIGHT)
        except tk.TclError:
            pass

    def _stop_pump(self):
        job, self._pump_job = self._pump_job, None
        if job is not None:
            try:
                self.window.after_cancel(job)
            except (tk.TclError, AttributeError):
                pass

    # ---------------------------------------------------------------- filtro ---
    def _apply_filter(self):
        query = self._filter.get().strip().lower()
        visibles = 0
        for key, card in self._cards.items():
            title = _PATTERN_LABELS.get(key, key).lower()
            if query and query not in title:
                card["frame"].grid_remove()
                continue
            card["frame"].grid()
            visibles += 1
        for header, _title in self._headers:
            header.grid() if visibles else header.grid_remove()
        total = len(self._cards)
        self._count.configure(
            text=f"{visibles} de {total} efectos" if query else f"{total} efectos")

    def _on_canvas(self, event):
        try:
            self._canvas.itemconfigure(self._grid_item, width=event.width)
        except tk.TclError:
            pass

    def _on_wheel(self, event):
        try:
            self._canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        except tk.TclError:
            pass
