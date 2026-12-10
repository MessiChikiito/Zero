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
              foreground=[("disabled", MUTED)])
    style.configure("Primary.Zero.TButton", background=ACCENT, foreground=BG,
                    bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT)
    style.map("Primary.Zero.TButton", background=[("pressed", SIGNAL), ("active", ACCENT_HOVER)])
    for control in ("TEntry", "TCombobox"):
        name = f"Zero.{control}"
        style.configure(name, fieldbackground=SURFACE, background=SURFACE, foreground=TEXT,
                        insertcolor=SIGNAL, bordercolor=BORDER, lightcolor=SURFACE, darkcolor=SURFACE,
                        arrowcolor=TEXT, padding=(8, 5))
        style.map(name, bordercolor=[("focus", ACCENT)],
                  fieldbackground=[("readonly", SURFACE), ("disabled", PANEL)],
                  foreground=[("disabled", MUTED)],
                  selectbackground=[("!disabled", SELECT)], selectforeground=[("!disabled", TEXT)])
    style.configure("Zero.TNotebook", background=BG, bordercolor=BORDER,
                    lightcolor=BG, darkcolor=BG)
    style.configure("Zero.TNotebook.Tab", background=SURFACE, foreground=MUTED, padding=(15, 7),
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

    for name, value in (("background", SURFACE), ("foreground", TEXT),
                        ("selectBackground", SELECT), ("selectForeground", TEXT)):
        window.option_add(f"*TCombobox*Listbox.{name}", value)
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


def style_editor(window, primary):
    from core.app_settings import apply_panel_opacity

    editor_theme(window)
    style_caption(window)
    apply_panel_opacity(window)
    window.configure(bg=BG)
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
            widget.configure(style=f"Zero.{kind}")
        elif kind == "TScrollbar":
            widget.configure(style="Zero.Vertical.TScrollbar")
        if kind == "TCombobox":
            apply_dropdown_opacity(widget)
        children.extend(widget.winfo_children())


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
