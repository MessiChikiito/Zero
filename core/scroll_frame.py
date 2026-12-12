"""Página de pestaña con desplazamiento vertical para ventanas pequeñas."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from core.ui_theme import BG


class ScrollablePage(ttk.Frame):
    """Contenedor scrolleable; el contenido se monta en `content`."""

    OWN_SCROLL = {"Text", "Treeview", "Listbox", "TCombobox"}

    def __init__(self, master, *, padding=14):
        super().__init__(master, style="Zero.TFrame")
        self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0, bd=0, takefocus=False)
        self.scrollbar = ttk.Scrollbar(
            self, orient="vertical", style="Zero.Vertical.TScrollbar", command=self.canvas.yview,
        )
        self.content = ttk.Frame(self.canvas, style="Zero.TFrame", padding=padding)
        self._item = self.canvas.create_window((0, 0), window=self.content, anchor="nw")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.configure(yscrollcommand=self._on_scroll)
        self.canvas.bind("<Configure>", self._on_canvas, add="+")
        self.content.bind("<Configure>", self._on_content, add="+")

    def _on_scroll(self, first, last):
        visible = float(first) > 0.0 or float(last) < 1.0
        if visible and not self.scrollbar.winfo_manager():
            self.scrollbar.pack(side="right", fill="y")
        elif not visible and self.scrollbar.winfo_manager():
            self.scrollbar.pack_forget()
        self.scrollbar.set(first, last)

    def _on_content(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event):
        self.canvas.itemconfigure(self._item, width=event.width)
        self._on_content()

    def set_content_visible(self, visible):
        """Oculta el contenido mientras se construye: evita el destello claro."""
        try:
            self.canvas.itemconfigure(self._item, state="normal" if visible else "hidden")
        except tk.TclError:
            pass

    def scroll_by(self, delta, widget=None):
        """Rueda del ratón: deja que los widgets con scroll propio lo gestionen."""
        if widget is not None and widget.winfo_class() in self.OWN_SCROLL:
            return False
        if not self.scrollbar.winfo_manager() or not delta:
            return False
        self.canvas.yview_scroll(-1 if delta > 0 else 1, "units")
        return True
