"""Colores y estados compartidos por los editores de Zero."""

from tkinter import ttk


def style_editor(window, primary):
    style = ttk.Style(window)
    theme = "zero-editors"
    if theme not in style.theme_names():
        style.theme_create(theme, parent="clam")
    style.theme_use(theme)

    background = "#10151f"
    panel = "#171e2c"
    border = "#334157"
    text = "#eef3ff"
    muted = "#aebbd0"
    accent = "#83e3cb"

    style.configure("Zero.TFrame", background=background)
    style.configure("Zero.TLabel", background=background, foreground=text, font=("Segoe UI", 10))
    style.configure("Zero.TButton", background=panel, foreground=text, bordercolor=border,
                    lightcolor=panel, darkcolor=panel, padding=(9, 5), font=("Segoe UI", 9))
    style.map("Zero.TButton", background=[("pressed", "#2e4055"), ("active", "#233047")],
              foreground=[("disabled", muted)])
    style.configure("Primary.Zero.TButton", background=accent, foreground="#0d2622",
                    bordercolor=accent, lightcolor=accent, darkcolor=accent)
    style.map("Primary.Zero.TButton", background=[("pressed", "#56c6ac"), ("active", "#a0edda")])
    for control in ("TEntry", "TCombobox"):
        name = f"Zero.{control}"
        style.configure(name, fieldbackground=panel, background=panel, foreground=text,
                        insertcolor=accent, bordercolor=border, lightcolor=panel, darkcolor=panel,
                        arrowcolor=text, padding=(8, 5))
        style.map(name, bordercolor=[("focus", accent)])
    style.configure("Zero.TNotebook", background=background, bordercolor=border,
                    lightcolor=background, darkcolor=background)
    style.configure("Zero.TNotebook.Tab", background=panel, foreground=muted, padding=(15, 7),
                    bordercolor=border, lightcolor=panel, darkcolor=panel, font=("Segoe UI", 10))
    style.map("Zero.TNotebook.Tab", background=[("selected", background)], foreground=[("selected", accent)])
    style.configure("Zero.TCheckbutton", background=background, foreground=text,
                    indicatorbackground=panel, indicatorforeground=accent, font=("Segoe UI", 10))
    style.map("Zero.TCheckbutton", background=[("active", panel)])
    style.configure("Zero.Treeview", background=panel, fieldbackground=panel, foreground=text,
                    bordercolor=border, lightcolor=panel, darkcolor=panel, rowheight=29, font=("Segoe UI", 10))
    style.configure("Zero.Treeview.Heading", background="#202c40", foreground=text, relief="flat",
                    font=("Segoe UI", 9, "bold"))
    style.map("Zero.Treeview", background=[("selected", "#254547")], foreground=[("selected", "#baf3e4")])
    style.configure("Zero.TSeparator", background=border)
    style.configure("Zero.Vertical.TScrollbar", background="#263449", troughcolor=panel,
                    bordercolor=panel, lightcolor=panel, darkcolor=panel, arrowcolor=muted)

    window.configure(bg=background)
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
        children.extend(widget.winfo_children())
