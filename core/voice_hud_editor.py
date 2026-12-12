"""Editor visual del cuadro de voz de Zero."""

from __future__ import annotations

import tkinter as tk
from dataclasses import asdict
from tkinter import colorchooser, messagebox, ttk

from core.app_settings import save_voice_hud, voice_hud_settings, voice_style, window_opacity
from core.editor_style import style_editor
from core.hud_settings import HudSettings, NUMERIC_LIMITS, PANEL_WIDTH, panel_height, panel_position, position_percent
from core.ui_theme import (
    ACCENT, BORDER, DISPLAY_FONT, HUD_ERROR, HUD_LISTEN, HUD_PANEL, HUD_SIGNAL, HUD_WARN,
    SIGNAL, SURFACE, TEXT, color_profiles, hud_color,
)
from core.ui_layout import Debouncer
from core.voice_hud import VoicePanelView, monitor_bounds, monitor_choices, paint_voice_edge
from core.window_state import follow_dpi, remember, restore


PREVIEW_STATES = {
    "Escucha": ("Escuchando", "Di una frase entrenada.", "listen", "HUD_LISTEN", HUD_LISTEN),
    "Pregunta": ("¿Confirmas la orden?", "Di «sí» o «no».", "question", "HUD_WARN", HUD_WARN),
    "Resultado": ("Listo", "La orden se completó.", "success", "HUD_SIGNAL", HUD_SIGNAL),
    "Error": ("Acción pendiente", "No pude completar la orden.", "error", "HUD_ERROR", HUD_ERROR),
}
_DIRECTION_LABELS = {"right": "Desde la derecha", "left": "Desde la izquierda",
                     "up": "Desde arriba", "down": "Desde abajo", "fade": "Solo fundido"}
_SCREEN_BG = "#0d191e"
_NUMBER_LABELS = {
    "x_pct": "Horizontal (%)", "y_pct": "Vertical (%)",
    "padding_x": "Margen horizontal (px)", "padding_y": "Margen vertical (px)",
    "scale_pct": "Tamaño (%)",
    "tilt_pct": "Inclinación (%)", "curve_pct": "Curvatura (%)",
    "edge_inset": "Separación del borde (px)", "edge_width": "Grosor (px)", "edge_glow": "Halo (px)",
    "edge_opacity": "Opacidad del neón (%)",
    "slide_px": "Recorrido (px)", "enter_ms": "Entrada (ms)", "exit_ms": "Salida (ms)",
    "result_ms": "Duración del resultado (ms)",
}


def preview_state(choice, palette):
    status, message, mode, color, _ = PREVIEW_STATES[choice]
    return status, message, mode, hud_color(palette, color)


class VoiceHudEditor:
    def __init__(self, parent, demo):
        self.window = tk.Toplevel(parent)
        self.window.title("Zero · Editor del panel de voz")
        self.window.transient(parent)
        restore(self.window, "hud_editor", 1060, 635, min_width=860, min_height=520)
        remember(self.window, "hud_editor")
        follow_dpi(self.window, on_rescale=lambda _ratio: self._preview_debounce.schedule())
        self.window.protocol("WM_DELETE_WINDOW", self._close)
        self._preview_debounce = Debouncer(self.window, 30, self.refresh_preview)
        self.demo = demo
        self.saved = voice_hud_settings()
        self.variables = {
            key: (tk.BooleanVar(self.window, value=value) if type(value) is bool
                  else tk.StringVar(self.window, value=str(value)))
            for key, value in asdict(self.saved).items()
        }
        self.preview_mode = tk.StringVar(self.window, value="Pantalla")
        self.preview_choice = tk.StringVar(self.window, value="Escucha")
        self.feedback = tk.StringVar(self.window)
        self.readout = tk.StringVar(self.window)
        self._sliders = {}
        self._anchors = {}
        self._preview_job = None
        self._screen = None
        self._drag = None

        wrapper = ttk.Frame(self.window, padding=(18, 14, 18, 14))
        wrapper.pack(fill="both", expand=True)
        ttk.Label(wrapper, text="Editor del panel de voz", font=(DISPLAY_FONT, 22)).pack(anchor="w", pady=(0, 10))
        footer = ttk.Frame(wrapper)
        footer.pack(side="bottom", fill="x", pady=(12, 0))
        ttk.Button(footer, text="Restaurar diseño inicial", command=self._restore).pack(side="left")
        ttk.Label(footer, textvariable=self.feedback, wraplength=345, justify="left").pack(side="left", padx=12)
        self.save_button = ttk.Button(footer, text="Guardar cambios", command=self.save)
        self.save_button.pack(side="right")
        self.test_button = ttk.Button(footer, text="Probar en pantalla", command=self._test)
        self.test_button.pack(side="right", padx=(0, 8))

        body = ttk.Frame(wrapper)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1, minsize=410)
        body.columnconfigure(1, minsize=414)
        body.rowconfigure(0, weight=1)
        preview = ttk.Frame(body)
        preview.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        self._build_preview(preview)

        tabs = ttk.Notebook(body, width=405)
        tabs.grid(row=0, column=1, sticky="nsew")
        for label, build in (
            ("Ubicación", self._build_position), ("Cuadro", self._build_panel),
            ("Bordes", self._build_edges), ("Animación", self._build_animation),
        ):
            tab = ttk.Frame(tabs, padding=(14, 12))
            tab.columnconfigure(1, weight=1)
            tabs.add(tab, text=label)
            build(tab)

        style_editor(self.window, self.save_button)
        style = ttk.Style(self.window)
        style.configure("Hud.TSpinbox", fieldbackground=SURFACE, background=SURFACE, foreground=TEXT,
                        insertcolor=SIGNAL, bordercolor=BORDER, arrowcolor=TEXT,
                        lightcolor=SURFACE, darkcolor=SURFACE, padding=(5, 3))
        style.map("Hud.TSpinbox", bordercolor=[("focus", ACCENT)])
        style.configure("Hud.Horizontal.TScale", background=ACCENT, troughcolor=SURFACE,
                        lightcolor=ACCENT, darkcolor=ACCENT, bordercolor=BORDER, sliderlength=14, sliderthickness=13)
        style.map("Hud.Horizontal.TScale", background=[("active", SIGNAL)])
        style.map("Hud.Primary.Zero.TButton", background=[("disabled", SURFACE)], foreground=[("disabled", TEXT)])
        style.configure("Hud.Selected.Zero.TButton", background=SURFACE, foreground=SIGNAL, bordercolor=SIGNAL)
        self.save_button.configure(style="Hud.Primary.Zero.TButton")
        for variable in (*self.variables.values(), self.preview_mode, self.preview_choice):
            variable.trace_add("write", self.refresh_preview)
        self.window.bind("<Destroy>", self._destroy, add="+")
        self.show()

    def _build_preview(self, parent):
        header = ttk.Frame(parent)
        header.pack(fill="x", pady=(0, 8))
        ttk.Label(header, text="Vista previa", font=(DISPLAY_FONT, 14)).pack(side="left")
        ttk.Combobox(header, state="readonly", values=tuple(PREVIEW_STATES), width=11,
                     textvariable=self.preview_choice).pack(side="right")
        ttk.Combobox(header, state="readonly", values=("Pantalla", "Detalle"), width=10,
                     textvariable=self.preview_mode).pack(side="right", padx=(0, 6))
        self.canvas = tk.Canvas(parent, width=490, height=380, bg=HUD_PANEL,
                                highlightbackground=BORDER, highlightthickness=1, borderwidth=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _event: self._preview_debounce.schedule())
        self.canvas.bind("<ButtonPress-1>", self._begin_drag)
        self.canvas.bind("<B1-Motion>", self._move_panel)
        self.canvas.bind("<ButtonRelease-1>", self._end_drag)
        self.panel = VoicePanelView(self.canvas)
        ttk.Label(parent, textvariable=self.readout).pack(anchor="w", pady=(8, 0))

    def _build_position(self, tab):
        ttk.Label(tab, text="Monitor").grid(row=0, column=0, sticky="w")
        self.monitor_picker = ttk.Combobox(tab, state="readonly", width=21)
        self.monitor_picker.grid(row=0, column=1, columnspan=2, sticky="ew")
        self.monitor_picker.bind("<<ComboboxSelected>>", self._select_monitor)
        ttk.Label(tab, text="Lado del cuadro").grid(row=1, column=0, sticky="w", pady=(8, 0))
        side = ttk.Frame(tab)
        side.grid(row=1, column=1, columnspan=2, sticky="ew", pady=(8, 0))
        self.left_button = ttk.Button(side, text="Izquierda", command=lambda: self._move_to_side(0))
        self.left_button.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.right_button = ttk.Button(side, text="Derecha", command=lambda: self._move_to_side(100))
        self.right_button.pack(side="left", fill="x", expand=True)
        ttk.Label(tab, text="Anclar el cuadro").grid(row=2, column=0, sticky="nw", pady=(12, 6))
        anchors = ttk.Frame(tab)
        anchors.grid(row=2, column=1, columnspan=2, sticky="w", pady=(10, 5))
        for row, (text, letters) in enumerate((("Superior", "↖↑↗"), ("Centro", "←·→"), ("Inferior", "↙↓↘"))):
            for column, letter in enumerate(letters):
                button = ttk.Button(anchors, text=letter, width=4,
                                    command=lambda x=column * 50, y=row * 50: self._set_position(x, y))
                button.grid(row=row, column=column, padx=(0, 3), pady=1)
                self._anchors[(column * 50, row * 50)] = button
            ttk.Label(anchors, text=text).grid(row=row, column=3, sticky="w", padx=(4, 0))
        self._numbers(tab, ("x_pct", "y_pct", "padding_x", "padding_y"), start=3)

    def _build_panel(self, tab):
        self._numbers(tab, ("scale_pct", "tilt_pct", "curve_pct"))
        ttk.Label(tab, text="Inclinación de −250 % a 250 %. Los valores negativos invierten el lado bajo.\n"
                            "Curvatura de 0 % a 300 %.", wraplength=360).grid(
            row=3, column=0, columnspan=3, sticky="w", pady=(8, 12),
        )
        ttk.Checkbutton(tab, text="Mostrar figura animada", variable=self.variables["show_figure"]).grid(
            row=4, column=0, columnspan=3, sticky="w",
        )

    def _build_edges(self, tab):
        ttk.Checkbutton(tab, text="Mostrar bordes de neón", variable=self.variables["show_edges"]).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 8),
        )
        ttk.Label(tab, text="Color del neón").grid(row=1, column=0, sticky="w")
        ttk.Button(tab, text="Elegir…", command=self._choose_color).grid(row=1, column=1, sticky="w")
        ttk.Button(tab, text="Usar perfil", command=lambda: self.variables["edge_color"].set("")).grid(
            row=1, column=2, sticky="e",
        )
        self.swatch = tk.Canvas(tab, width=10, height=10, borderwidth=0,
                                highlightthickness=1, highlightbackground=BORDER, cursor="hand2")
        self.swatch.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(4, 9))
        self.swatch.bind("<Button-1>", lambda _event: self._choose_color())
        self._numbers(tab, ("edge_inset", "edge_width", "edge_glow", "edge_opacity"), start=3)

    def _build_animation(self, tab):
        ttk.Checkbutton(tab, text="Activar animaciones del cuadro", variable=self.variables["motion"]).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 8),
        )
        ttk.Label(tab, text="Dirección").grid(row=1, column=0, sticky="w")
        self.direction_picker = ttk.Combobox(tab, values=tuple(_DIRECTION_LABELS.values()), state="readonly")
        self.direction_picker.grid(row=1, column=1, columnspan=2, sticky="ew")
        self.direction_picker.set(_DIRECTION_LABELS[self.saved.slide_direction])
        self.direction_picker.bind("<<ComboboxSelected>>", self._select_direction)
        self._numbers(tab, ("slide_px", "enter_ms", "exit_ms", "result_ms"), start=2)

    def _numbers(self, parent, keys, *, start=0):
        for row, key in enumerate(keys, start):
            lower, upper = NUMERIC_LIMITS[key]
            variable = self.variables[key]
            ttk.Label(parent, text=_NUMBER_LABELS[key]).grid(row=row, column=0, sticky="w", pady=4)
            slider_value = self._sliders[key] = tk.DoubleVar(parent, value=float(variable.get()))
            slider = ttk.Scale(
                parent, from_=lower, to=upper, orient="horizontal", style="Hud.Horizontal.TScale",
                variable=slider_value, command=lambda value, target=variable: target.set(str(round(float(value)))),
            )
            slider.grid(row=row, column=1, sticky="ew", padx=(9, 6))
            ttk.Spinbox(
                parent, from_=lower, to=upper, increment=50 if key.endswith("_ms") else 1,
                textvariable=variable, width=5, style="Hud.TSpinbox",
            ).grid(row=row, column=2, sticky="e")

    def show(self):
        self.monitors = monitor_choices()
        target = self.variables["monitor"].get()
        if target not in self.monitors:
            self.monitors[target] = "Monitor desconectado"
        self.monitor_picker.configure(values=tuple(self.monitors.values()))
        self.monitor_picker.set(self.monitors[target])
        self.refresh_preview()
        self.window.lift()

    def _select_monitor(self, _event):
        index = self.monitor_picker.current()
        if index >= 0:
            self.variables["monitor"].set(tuple(self.monitors)[index])

    def _select_direction(self, _event):
        index = self.direction_picker.current()
        if index >= 0:
            self.variables["slide_direction"].set(tuple(_DIRECTION_LABELS)[index])

    def _choose_color(self):
        profiles, selected = color_profiles()
        initial = self.variables["edge_color"].get() or hud_color(profiles[selected], "HUD_SIGNAL")
        _, color = colorchooser.askcolor(initialcolor=initial, parent=self.window)
        if color:
            self.variables["edge_color"].set(color)

    def _collect(self):
        data = {key: value.get() for key, value in self.variables.items()}
        for key, (lower, upper) in NUMERIC_LIMITS.items():
            try:
                value = int(data[key])
            except ValueError:
                value = lower - 1
            if not lower <= value <= upper:
                raise ValueError(f"«{_NUMBER_LABELS[key]}» debe estar entre {lower} y {upper}.")
            data[key] = value
        return HudSettings.from_mapping(data)

    def refresh_preview(self, *_):
        if self._preview_job is None:
            self._preview_job = self.window.after_idle(self._render)

    def _render(self):
        self._preview_job = None
        try:
            settings = self._collect()
        except ValueError as exc:
            self.feedback.set(str(exc))
            self.save_button.state(["disabled"])
            self.test_button.state(["disabled"])
            return
        for key, slider in self._sliders.items():
            value = getattr(settings, key)
            if slider.get() != value:
                slider.set(value)
        for position, button in self._anchors.items():
            button.configure(style="Hud.Selected.Zero.TButton" if position == (settings.x_pct, settings.y_pct)
                             else "Zero.TButton")
        for side, button in ((0, self.left_button), (100, self.right_button)):
            button.configure(style="Hud.Selected.Zero.TButton" if settings.x_pct == side else "Zero.TButton")
        dirty = settings != self.saved
        self.save_button.state(["!disabled"] if dirty else ["disabled"])
        self.test_button.state(["!disabled"])
        self.feedback.set("Cambios sin guardar" if dirty else "")
        profiles, selected = color_profiles()
        palette = profiles[selected]
        edge_color = settings.edge_color or hud_color(palette, "HUD_SIGNAL")
        self.swatch.configure(background=edge_color)
        self.canvas.delete("scene")
        status, message, mode, color = preview_state(self.preview_choice.get(), palette)
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width < 48 or height < 48:
            return
        opacity = window_opacity()
        if self.preview_mode.get() == "Pantalla":
            panel_x, panel_y, scale = self._draw_screen(settings, edge_color, width, height)
            self.readout.set(f"Arrastra el cuadro · Horizontal {settings.x_pct} % · Vertical {settings.y_pct} %")
        else:
            self._screen = None
            base_height = panel_height(settings)
            scale = min(settings.scale_pct / 100, (width - 44) / PANEL_WIDTH, (height - 44) / base_height)
            panel_x, panel_y = (width - PANEL_WIDTH * scale) / 2, (height - base_height * scale) / 2
            self.readout.set(f"Tamaño {settings.scale_pct} % · Opacidad {round(opacity * 100)} %")
        self.panel.configure(settings, palette, scale,
                             backdrop=_SCREEN_BG if self._screen else hud_color(palette, "HUD_PANEL"),
                             opacity=opacity)
        self.panel.move(panel_x, panel_y)
        self.canvas.tag_raise(self.panel.TAG)
        self.panel.set_state(status, message, mode)
        self.canvas.itemconfigure(self.panel.edge, fill=self.panel.tint(color))
        self.panel.paint_figure(voice_style(), 0.72, 0.35, float(mode != "listen"), color)

    def _draw_screen(self, settings, color, width, height):
        bounds = monitor_bounds(self.window, settings.monitor)
        left, top, right, bottom = bounds
        screen_width, screen_height = right - left, bottom - top
        zoom = min((width - 34) / screen_width, (height - 34) / screen_height)
        screen_x, screen_y = (width - screen_width * zoom) / 2, (height - screen_height * zoom) / 2
        screen_right, screen_bottom = width - screen_x, height - screen_y
        self.canvas.create_rectangle(screen_x, screen_y, screen_right, screen_bottom,
                                     fill=_SCREEN_BG, outline=BORDER, tags="scene")
        for part in (1 / 3, 2 / 3):
            x = screen_x + screen_width * zoom * part
            y = screen_y + screen_height * zoom * part
            self.canvas.create_line(x, screen_y + 1, x, screen_bottom - 1, fill=SURFACE, dash=(2, 5), tags="scene")
            self.canvas.create_line(screen_x + 1, y, screen_right - 1, y, fill=SURFACE, dash=(2, 5), tags="scene")
        if settings.show_edges:
            for side, edge in enumerate((screen_x, screen_right - 1)):
                paint_voice_edge(self.canvas, edge, screen_y, screen_height * zoom, side, settings,
                                 color, scale=zoom, backdrop=_SCREEN_BG, tags="scene")
        x, y, box_width, box_height, scale = panel_position(bounds, settings)
        panel_x, panel_y = screen_x + (x - left) * zoom, screen_y + (y - top) * zoom
        panel_box = (panel_x, panel_y, box_width * zoom, box_height * zoom)
        self._screen = (bounds, zoom, screen_x, screen_y, panel_box)
        return panel_x, panel_y, scale * zoom

    def _begin_drag(self, event):
        if self._screen is None or self.preview_mode.get() != "Pantalla":
            return
        x, y, width, height = self._screen[-1]
        if x <= event.x <= x + width and y <= event.y <= y + height:
            self._drag = event.x - x, event.y - y
            self.canvas.configure(cursor="fleur")

    def _move_panel(self, event):
        if self._drag is None or self._screen is None:
            return
        try:
            settings = self._collect()
        except ValueError:
            return
        bounds, zoom, screen_x, screen_y, _ = self._screen
        dx, dy = self._drag
        x = bounds[0] + (event.x - dx - screen_x) / zoom
        y = bounds[1] + (event.y - dy - screen_y) / zoom
        self._set_position(*position_percent(bounds, settings, x, y))

    def _end_drag(self, _event):
        self._drag = None
        self.canvas.configure(cursor="")

    def _set_position(self, x, y):
        self.variables["x_pct"].set(str(x))
        self.variables["y_pct"].set(str(y))

    def _move_to_side(self, x):
        self.variables["x_pct"].set(str(x))
        self.preview_mode.set("Pantalla")

    def _restore(self):
        for key, value in asdict(HudSettings()).items():
            self.variables[key].set(value if type(value) is bool else str(value))
        self.monitor_picker.set(self.monitors["active"])
        self.direction_picker.set(_DIRECTION_LABELS["right"])

    def save(self):
        try:
            settings = self._collect()
            save_voice_hud(settings)
        except (ValueError, OSError) as exc:
            self.feedback.set(str(exc))
            return
        self.saved = settings
        self.save_button.state(["disabled"])
        self.feedback.set("Diseño guardado.")

    def _test(self):
        try:
            settings = self._collect()
        except ValueError as exc:
            self.feedback.set(str(exc))
            return
        self.demo(settings, self.preview_choice.get())

    def _close(self):
        try:
            dirty = self._collect() != self.saved
        except ValueError:
            dirty = True
        if not dirty or messagebox.askyesno("Cambios sin guardar", "¿Cerrar el editor y descartar los cambios?",
                                             default="no", parent=self.window):
            self.window.destroy()

    def _destroy(self, event):
        if event.widget is self.window and self._preview_job is not None:
            self.window.after_cancel(self._preview_job)
            self._preview_job = None
