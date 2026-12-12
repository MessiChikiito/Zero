"""Colores y estados compartidos por los editores de Zero."""

import ctypes
import os
from tkinter import ttk

from core.ui_theme import ACCENT, ACCENT_HOVER, BG, BORDER, MUTED, PANEL, SELECT, SIGNAL, SURFACE, TEXT


def editor_theme(window):
    style = ttk.Style(window)
    theme = "zero-editors"
    if theme not in style.theme_names():
        style.theme_create(theme, parent="clam")
    if style.theme_use() != theme:
        style.theme_use(theme)

    style.configure("Zero.TFrame", background=BG)
    style.configure("Zero.TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 10))
    style.configure("Zero.TButton", background=SURFACE, foreground=TEXT, bordercolor=BORDER,
                    lightcolor=SURFACE, darkcolor=SURFACE, padding=(9, 5), font=("Segoe UI", 9))
    style.map("Zero.TButton", background=[("pressed", SELECT), ("active", PANEL)],
              foreground=[("disabled", MUTED)], bordercolor=[("focus", ACCENT)],
              lightcolor=[("focus", ACCENT)])
    style.configure("Primary.Zero.TButton", background=ACCENT, foreground=BG,
                    bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT)
    style.map("Primary.Zero.TButton", background=[("pressed", SIGNAL), ("active", ACCENT_HOVER)],
              lightcolor=[("focus", ACCENT_HOVER)])
    for control in ("TEntry", "TCombobox"):
        name = f"Zero.{control}"
        style.configure(name, fieldbackground=SURFACE, background=SURFACE, foreground=TEXT,
                        insertcolor=SIGNAL, bordercolor=BORDER, lightcolor=SURFACE, darkcolor=SURFACE,
                        arrowcolor=TEXT, padding=(8, 5))
        style.map(name, bordercolor=[("focus", ACCENT)],
                  fieldbackground=[("readonly", SURFACE), ("disabled", PANEL)],
                  foreground=[("disabled", MUTED)],
                  selectbackground=[("!disabled", SELECT)], selectforeground=[("!disabled", TEXT)])
    # Los campos de texto se hunden en el fondo para distinguirse de los botones.
    style.configure("Zero.TEntry", fieldbackground=BG, background=BG, lightcolor=BG, darkcolor=BG,
                    bordercolor=BORDER, insertcolor=SIGNAL, padding=(10, 7))
    style.map("Zero.TEntry", bordercolor=[("focus", SIGNAL)], lightcolor=[("focus", SIGNAL)],
              fieldbackground=[("readonly", BG), ("disabled", PANEL)],
              selectbackground=[("!disabled", SELECT)], selectforeground=[("!disabled", TEXT)])
    style.configure("Zero.TNotebook", background=BG, bordercolor=BORDER,
                    lightcolor=BG, darkcolor=BG)
    style.configure("Zero.TNotebook.Tab", background=SURFACE, foreground=MUTED, padding=(11, 7),
                    bordercolor=BORDER, lightcolor=SURFACE, darkcolor=SURFACE, font=("Segoe UI", 10))
    style.map("Zero.TNotebook.Tab", background=[("selected", BG)], foreground=[("selected", ACCENT)])
    style.configure("Zero.TCheckbutton", background=BG, foreground=TEXT,
                    indicatorbackground=SURFACE, indicatorforeground=ACCENT, font=("Segoe UI", 10))
    style.map("Zero.TCheckbutton", background=[("active", PANEL)])
    style.configure("Zero.Treeview", background=SURFACE, fieldbackground=SURFACE, foreground=TEXT,
                    bordercolor=BORDER, lightcolor=SURFACE, darkcolor=SURFACE, rowheight=29, font=("Segoe UI", 10))
    style.configure("Zero.Treeview.Heading", background=SURFACE, foreground=TEXT, relief="flat",
                    font=("Segoe UI", 9, "bold"))
    style.map("Zero.Treeview", background=[("selected", SELECT)], foreground=[("selected", TEXT)])
    style.configure("Zero.TSeparator", background=BORDER)
    style.configure("Zero.Vertical.TScrollbar", background=BORDER, troughcolor=PANEL,
                    bordercolor=PANEL, lightcolor=SURFACE, darkcolor=SURFACE, arrowcolor=MUTED)
    style.configure("Zero.Horizontal.TScale", background=BG, troughcolor=SURFACE, bordercolor=BORDER,
                    lightcolor=ACCENT, darkcolor=SURFACE, sliderthickness=16, sliderlength=18,
                    gripcount=0)

    for name, value in (("background", SURFACE), ("foreground", TEXT),
                        ("selectBackground", SELECT), ("selectForeground", TEXT)):
        window.option_add(f"*TCombobox*Listbox.{name}", value)

    # Estilos genéricos oscuros: una pestaña que se construye en caliente no
    # parpadea en claro antes de recibir su estilo Zero.*.
    style.configure("TFrame", background=BG)
    style.configure("TLabel", background=BG, foreground=TEXT)
    style.configure("TButton", background=SURFACE, foreground=TEXT, bordercolor=BORDER,
                    lightcolor=SURFACE, darkcolor=SURFACE)
    style.configure("TEntry", fieldbackground=BG, foreground=TEXT, insertcolor=SIGNAL, bordercolor=BORDER)
    style.configure("TCombobox", fieldbackground=SURFACE, background=SURFACE, foreground=TEXT,
                    arrowcolor=TEXT)
    style.configure("TCheckbutton", background=BG, foreground=TEXT)
    style.configure("TNotebook", background=BG)
    style.configure("TNotebook.Tab", background=SURFACE, foreground=MUTED)
    style.configure("Treeview", background=SURFACE, fieldbackground=SURFACE, foreground=TEXT)
    style.configure("TSeparator", background=BORDER)
    style.configure("TScale", background=BG, troughcolor=SURFACE, bordercolor=BORDER)
    style.configure("Horizontal.TScale", background=BG, troughcolor=SURFACE, bordercolor=BORDER)
    style.configure("Vertical.TScrollbar", background=BORDER, troughcolor=PANEL, arrowcolor=MUTED)
    style.configure("Horizontal.TScrollbar", background=BORDER, troughcolor=PANEL, arrowcolor=MUTED)
    return style


def style_caption(window):
    if os.name != "nt":
        return

    import win32con
    import win32gui

    def colorref(color):
        components = bytes.fromhex(color[1:])
        return int.from_bytes(components, "little")

    def apply(event=None):
        if event is not None and event.widget is not window:
            return
        hwnd = win32gui.GetAncestor(window.winfo_id(), win32con.GA_ROOT)
        set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
        set_attribute.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint)
        use_dark_mode, border_color, caption_color, text_color = 20, 34, 35, 36
        for attribute, number in (
            (use_dark_mode, 1), (border_color, colorref(BORDER)),
            (caption_color, colorref(PANEL)), (text_color, colorref(TEXT)),
        ):
            value = ctypes.c_uint(number)
            set_attribute(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value))

    if window.winfo_ismapped():
        apply()
    else:
        window.bind("<Map>", apply, add="+")


def style_widgets(window, primary=None):
    """Aplica los estilos de Zero a los widgets de una ventana o página."""
    styles = {
        "TFrame", "TLabel", "TButton", "TEntry", "TCombobox", "TNotebook",
        "TCheckbutton", "Treeview", "TSeparator",
    }
    children = list(window.winfo_children())
    while children:
        widget = children.pop()
        kind = widget.winfo_class()
        if widget is primary:
            widget.configure(style="Primary.Zero.TButton")
        elif kind in styles:
            # Respeta el estilo explícito (por ejemplo, un botón principal ya marcado).
            current = str(widget.cget("style")) if kind in {"TButton", "TEntry"} else ""
            if not current or current == f"Zero.{kind}":
                widget.configure(style=f"Zero.{kind}")
        elif kind == "TScrollbar":
            widget.configure(style="Zero.Vertical.TScrollbar")
        elif kind == "TScale":
            widget.configure(style="Zero.Horizontal.TScale")
        if kind == "TCombobox":
            apply_dropdown_opacity(widget)
        children.extend(widget.winfo_children())


def style_editor(window, primary):
    from core.app_settings import apply_panel_opacity

    editor_theme(window)
    style_caption(window)
    apply_panel_opacity(window)
    window.configure(bg=BG)
    style_widgets(window, primary)


def apply_dropdown_opacity(combobox):
    from core.app_settings import window_opacity

    path = combobox.tk.call("ttk::combobox::PopdownWindow", combobox)
    combobox.tk.call("wm", "attributes", path, "-alpha", window_opacity())


def refresh_window_opacity(root):
    from core.app_settings import apply_panel_opacity

    widgets = [root]
    while widgets:
        widget = widgets.pop()
        if getattr(widget, "_zero_panel_opacity", False):
            apply_panel_opacity(widget)
        if widget.winfo_class() == "TCombobox":
            apply_dropdown_opacity(widget)
        widgets.extend(widget.winfo_children())

_STYLE_FONT_NAMES = (
    "Zero.TLabel", "Zero.TButton", "Primary.Zero.TButton", "Zero.TNotebook.Tab",
    "Zero.TCheckbutton", "Zero.Treeview", "Zero.Treeview.Heading",
    "Hud.Primary.Zero.TButton", "Zero.TEntry", "Zero.TCombobox",
)
_STYLE_POINTS = {}


def rescale_style_fonts(window, scaling):
    """Rehace las fuentes de los estilos ttk cuando cambia el DPI."""
    from tkinter import font as tkfont

    style = ttk.Style(window)
    for name in _STYLE_FONT_NAMES:
        spec = style.lookup(name, "font")
        if not spec:
            continue
        try:
            actual = tkfont.Font(root=window, font=spec).actual()
        except Exception:
            continue
        points = _STYLE_POINTS.get(name)
        if points is None:
            points = actual.get("size")
            if not isinstance(points, int) or points <= 0:
                continue
            _STYLE_POINTS[name] = points
        styles = []
        if actual.get("weight") == "bold":
            styles.append("bold")
        if actual.get("slant") == "italic":
            styles.append("italic")
        try:
            style.configure(name, font=(actual["family"], -max(6, round(points * scaling)), *styles))
        except Exception:
            continue
