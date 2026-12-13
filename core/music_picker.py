"""Panel de elección de una canción sin activar otra ventana."""

import os
import tkinter as tk

from PIL import Image, ImageTk

from core.app_settings import apply_panel_opacity
from core.ui_layout import mark_tool_window
from core.ui_theme import BORDER, DISPLAY_FONT, MUTED, PANEL, SURFACE, TEXT
from core.voice_hud import monitor_bounds, place_window

MARGIN = 8


class MusicPicker:
    """Lista paginada con el mismo ancho y monitor que el panel de voz."""

    def __init__(self, root, query, destination, cancel, *, anchor=None, bounds=None):
        self.anchor = anchor
        self.bounds = bounds or monitor_bounds(root)
        self.width = anchor[2] if anchor is not None else 438
        self.rows = {}
        self.window = tk.Toplevel(root)
        self.window.withdraw()
        self.window.title("Zero · Canciones")
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        mark_tool_window(self.window)
        apply_panel_opacity(self.window)
        self.window.configure(bg=BORDER, padx=1, pady=1)
        body = tk.Frame(self.window, bg=PANEL, padx=7, pady=7)
        body.pack(fill="both", expand=True)
        header = tk.Frame(body, bg=PANEL)
        header.pack(fill="x")
        tk.Label(header, text="¿Qué canción pongo?", bg=PANEL, fg=TEXT,
                 font=(DISPLAY_FONT, 16)).pack(side="left")
        tk.Button(header, text="Cerrar", bg=PANEL, fg=MUTED, relief="flat", takefocus=False,
                  command=cancel).pack(side="right")
        label = "Enviar a #general de Los Papus" if destination == "discord" else "YouTube Music en Zero"
        tk.Label(body, text=f"{label} · {query}", bg=PANEL, fg=MUTED, wraplength=self.width - 24,
                 anchor="w", justify="left").pack(fill="x", pady=(3, 8))
        self.list = tk.Frame(body, bg=PANEL)
        self.list.pack(fill="x")
        self.footer = tk.Label(body, text="", bg=PANEL, fg=MUTED, anchor="w",
                               wraplength=self.width - 24, justify="left")
        self.footer.pack(fill="x", pady=(8, 0))
        self.hwnd = None
        self._fit_job = None
        if os.name == "nt":
            import win32con
            import win32gui

            self.hwnd = win32gui.GetAncestor(self.window.winfo_id(), win32con.GA_ROOT)
            style = win32gui.GetWindowLong(self.hwnd, win32con.GWL_EXSTYLE)
            win32gui.SetWindowLong(self.hwnd, win32con.GWL_EXSTYLE, style | win32con.WS_EX_NOACTIVATE)
        self.placeholder = ImageTk.PhotoImage(Image.new("RGB", (44, 44), BORDER), master=self.window)

    def show_page(self, songs, *, page=0, pages=1):
        for child in self.list.winfo_children():
            child.destroy()
        self.rows.clear()
        for offset, song in enumerate(songs, 1):
            description = " · ".join(detail for detail in (song.artist, song.duration) if detail)
            row = tk.Label(
                self.list, text=f"{offset}.  {song.title}\n{description}", bg=SURFACE, fg=TEXT,
                font=("Segoe UI", 10), justify="left", anchor="w", wraplength=self.width - 92,
                pady=4, padx=8, image=self.placeholder, compound="left",
            )
            row.image = self.placeholder
            row.pack(fill="x", pady=2)
            self.rows[song.video_id] = row
        hint = "Di «opción uno», «opción dos»… o «cerrar»."
        if pages > 1:
            hint = f"Página {page + 1} de {pages} · {hint} «Siguiente» para más."
        self.footer.configure(text=hint)
        self._fit()
        # La primera medición puede ocurrir antes de que Tk asigne el DPI real.
        self._fit_job = self.window.after_idle(self._fit)

    def _fit(self):
        self._fit_job = None
        if not self.window.winfo_exists():
            return
        self.window.update_idletasks()
        width, height = self.width, self.window.winfo_reqheight()
        left, top, right, bottom = self.bounds
        width = min(width, max(240, right - left - 2 * MARGIN))
        height = min(height, max(160, bottom - top - 2 * MARGIN))
        if self.anchor is not None:
            x, y = self.anchor[0], self.anchor[1] + self.anchor[3] + MARGIN
        else:
            x, y = right - width - MARGIN, top + MARGIN
        x = max(left, min(x, max(left, right - width - MARGIN)))
        y = max(top + MARGIN, min(y, max(top + MARGIN, bottom - height - MARGIN)))
        self.window.geometry(f"{width}x{height}{x:+d}{y:+d}")
        if self.hwnd is not None:
            place_window(self.window, self.hwnd, x, y)

    def lift(self):
        self.window.lift()

    def destroy(self):
        if self._fit_job is not None:
            try:
                self.window.after_cancel(self._fit_job)
            except tk.TclError:
                pass
            self._fit_job = None
        if self.window.winfo_exists():
            self.window.destroy()


def show_music_picker(root, query, songs, destination, cancel, *, anchor=None, bounds=None, pages=1):
    """Crea la lista. `anchor` es el rectángulo del panel de voz al que se pega."""
    picker = MusicPicker(root, query, destination, cancel, anchor=anchor, bounds=bounds)
    picker.show_page(songs, pages=pages)
    picker.window.deiconify()
    return picker
