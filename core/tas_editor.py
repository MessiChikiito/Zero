"""Editor de secuencias TAS de Windows para Zero."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from core import tas_sequences as tas
from core.editor_style import style_editor
from core.ui_theme import ACCENT, BG, BORDER, DISPLAY_FONT, SURFACE, TEXT
from core.window_state import follow_dpi, remember, restore
from core.ui_layout import work_area


class TASEditor:
    def __init__(self, root, execute, open_voice, hotkeys=None):
        self.execute = execute
        self.open_voice = open_voice
        self.hotkeys = hotkeys
        self.bind_hotkey = hotkeys.change if hotkeys else None
        self.sequence_id = None
        self.target = None
        self.steps = []
        self.dirty = False
        self.pending = False
        self.window = tk.Toplevel(root)
        self.window.title("Zero · Secuencias TAS")
        self.window.attributes("-topmost", True)
        restore(self.window, "tas_editor", 885, 590, min_width=760, min_height=490)
        remember(self.window, "tas_editor")
        follow_dpi(self.window)
        self.window.protocol("WM_DELETE_WINDOW", self._close)
        self.window.columnconfigure(0, weight=1)
        self.window.rowconfigure(0, weight=1)

        panel = ttk.Frame(self.window, padding=20)
        panel.grid(sticky="nsew")
        panel.columnconfigure(1, weight=1)
        panel.rowconfigure(2, weight=1)
        ttk.Label(panel, text="Secuencias TAS", font=(DISPLAY_FONT, 25)).grid(
            row=0, column=0, columnspan=2, sticky="w",
        )
        ttk.Label(panel, text="Ejecuta secuencias por chat, voz o con un atajo global.").grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(2, 16),
        )

        library = ttk.Frame(panel)
        library.grid(row=2, column=0, sticky="ns", padx=(0, 18))
        library.columnconfigure(0, weight=1)
        library.rowconfigure(1, weight=1)
        ttk.Label(library, text="Secuencias guardadas", font=("Segoe UI", 10, "bold")).grid(row=0, sticky="w")
        self.library = tk.Listbox(
            library, width=22, height=1, exportselection=False, borderwidth=0, highlightthickness=1,
            background=SURFACE, foreground=TEXT, selectbackground=ACCENT,
            selectforeground=BG, highlightbackground=BORDER,
            font=("Segoe UI", 10), activestyle="none",
        )
        self.library.grid(row=1, sticky="nsew", pady=8)
        self.library.bind("<<ListboxSelect>>", self._open_selected)
        ttk.Button(library, text="Nueva secuencia", command=self._new).grid(row=2, sticky="ew")
        ttk.Button(library, text="Eliminar…", command=self._delete).grid(row=3, sticky="ew", pady=(5, 0))

        body = ttk.Frame(panel)
        body.grid(row=2, column=1, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(3, weight=1)
        self.name = tk.StringVar()
        self.hotkey = tk.StringVar()
        self.target_label = tk.StringVar()
        self.status = tk.StringVar()
        row = ttk.Frame(body)
        row.grid(row=0, column=0, sticky="ew")
        ttk.Label(row, text="1. Nombre").pack(side="left", padx=(0, 8))
        ttk.Entry(row, textvariable=self.name).pack(side="left", fill="x", expand=True)
        self.name.trace_add("write", lambda *_: self._change())

        row = ttk.Frame(body)
        row.grid(row=1, column=0, sticky="ew", pady=(9, 14))
        ttk.Label(row, textvariable=self.target_label, wraplength=310).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="2. Capturar ventana…", command=self._capture_target).pack(side="right")
        ttk.Label(body, text="3. Pasos de la secuencia", font=("Segoe UI", 10, "bold")).grid(row=2, column=0, sticky="w")

        timeline = ttk.Frame(body)
        timeline.grid(row=3, column=0, sticky="nsew", pady=(4, 7))
        timeline.columnconfigure(0, weight=1)
        timeline.rowconfigure(0, weight=1)
        self.timeline = ttk.Treeview(timeline, columns=("type", "detail"), height=1, selectmode="browse")
        self.timeline.heading("#0", text="#")
        self.timeline.heading("type", text="Acción")
        self.timeline.heading("detail", text="Detalle")
        self.timeline.column("#0", width=38, stretch=False, anchor="center")
        self.timeline.column("type", width=112, stretch=False)
        self.timeline.column("detail", width=220)
        self.timeline.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(timeline, command=self.timeline.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.timeline.configure(yscrollcommand=scroll.set)
        self.timeline.bind("<Double-1>", lambda _event: self._edit())
        self.timeline.bind("<<TreeviewSelect>>", self._preview_step)

        self.preview = tk.StringVar(value="Selecciona un paso para ver su acción.")
        ttk.Label(body, textvariable=self.preview, wraplength=350).grid(row=4, column=0, sticky="w")

        row = ttk.Frame(body)
        row.grid(row=5, column=0, sticky="ew")
        ttk.Button(row, text="+ Añadir paso…", command=self._step_form).pack(side="left", padx=(0, 9))
        for label, action in (
            ("Editar…", self._edit), ("Duplicar", self._duplicate),
            ("Subir", lambda: self._move(-1)), ("Bajar", lambda: self._move(1)), ("Quitar", self._remove),
        ):
            ttk.Button(row, text=label, command=action).pack(side="left", padx=(0, 4))

        row = ttk.Frame(body)
        row.grid(row=6, column=0, sticky="ew", pady=(12, 0))
        row.columnconfigure(1, weight=1)
        save = ttk.Button(row, text="Guardar", command=self._save)
        save.grid(row=0, column=0, sticky="w")
        ttk.Button(row, text="Entrenar frase de voz…", command=self._voice).grid(row=1, column=0, sticky="w", pady=(4, 0))
        ttk.Button(row, text="Ejecutar todo", command=self._run).grid(row=0, column=1, sticky="e")
        ttk.Button(row, text="Probar paso", command=self._test_step).grid(row=1, column=1, sticky="e", pady=(4, 0))

        row = ttk.Frame(body)
        row.grid(row=7, column=0, sticky="ew", pady=(12, 0))
        ttk.Label(row, text="Atajo global (opcional)").pack(side="left", padx=(0, 8))
        ttk.Entry(row, textvariable=self.hotkey, width=17).pack(side="left")
        ttk.Label(row, text="Ej. Ctrl+Alt+M").pack(side="left", padx=(8, 0))
        self.hotkey.trace_add("write", lambda *_: self._change())

        ttk.Separator(panel).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(14, 8))
        ttk.Label(panel, textvariable=self.status, wraplength=730).grid(
            row=4, column=0, columnspan=2, sticky="ew",
        )
        style_editor(self.window, save)
        self._load()
        self._refresh_library()
        self.window.update_idletasks()
        area = work_area(self.window)
        self.window.minsize(
            min(max(760, self.window.winfo_reqwidth()), area[2] - area[0] - 40),
            min(max(490, self.window.winfo_reqheight()), area[3] - area[1] - 40),
        )

    def _change(self):
        self.dirty = True

    def _may_discard(self):
        return not self.dirty or messagebox.askyesno(
            "Cambios pendientes", "¿Descartar los cambios sin guardar?", parent=self.window,
        )

    def _close(self):
        if self._may_discard():
            self.window.destroy()

    def _refresh_library(self):
        self.library.delete(0, "end")
        try:
            self.saved = tas.load_sequences()
        except ValueError as exc:
            self.saved = {}
            self.status.set(str(exc))
        self.library_ids = sorted(self.saved, key=lambda key: self.saved[key]["name"].casefold())
        for key in self.library_ids:
            self.library.insert("end", self.saved[key]["name"])
        if self.sequence_id in self.library_ids:
            self.library.selection_set(self.library_ids.index(self.sequence_id))

    def _open_selected(self, _event=None):
        selection = self.library.curselection()
        if not selection:
            return
        key = self.library_ids[selection[0]]
        if key == self.sequence_id:
            return
        if self._may_discard():
            self._load(key, self.saved[key])
        else:
            self.library.selection_clear(0, "end")
            if self.sequence_id in self.library_ids:
                self.library.selection_set(self.library_ids.index(self.sequence_id))

    def _load(self, key=None, data=None):
        self.sequence_id = key
        self.name.set(data["name"] if data else "")
        hotkey = data.get("hotkey", "") if data else ""
        self.hotkey.set(hotkey)
        self.target = data["window"] if data else None
        self.steps = list(data["steps"]) if data else []
        self._show_target()
        self._refresh_steps()
        self.dirty = False
        self.status.set("Pulsa F8 para detener la secuencia." if data else
                        "Pon un nombre, captura la ventana de destino y añade el primer paso.")
        if hotkey and self.hotkeys and not self.hotkeys.active(key, hotkey):
            self.status.set(f"{hotkey} no está activo. Cámbialo o pulsa Guardar para volver a intentarlo.")

    def _new(self):
        if self._may_discard():
            self.library.selection_clear(0, "end")
            self._load()

    def _delete(self):
        if self.sequence_id is None or not messagebox.askyesno(
            "Eliminar secuencia", f"¿Eliminar «{self.saved[self.sequence_id]['name']}»?", parent=self.window,
        ):
            return
        try:
            tas.delete_sequence(self.sequence_id, bind_hotkey=self.bind_hotkey)
        except (OSError, ValueError) as exc:
            self.status.set(str(exc))
        else:
            self._load()
            self._refresh_library()
            self.status.set("Secuencia eliminada.")

    def _show_target(self):
        self.target_label.set(self.target["title"] if self.target else "Ventana de destino sin capturar")

    def _capture_after(self, prompt, capture, apply):
        if self.pending:
            return
        self.pending = True
        self.status.set(prompt)
        messagebox.showinfo("Preparar captura", prompt, parent=self.window)
        self.window.withdraw()

        def finish():
            try:
                apply(capture())
            except Exception as exc:
                self.status.set(str(exc))
            finally:
                self.pending = False
                self.window.deiconify()
                self.window.lift()

        self.window.after(3000, finish)

    def _capture_target(self):
        if self.steps and self.target and not messagebox.askyesno(
            "Cambiar destino", "Si eliges otra ventana, se quitarán los clics y las esperas por condición.",
            parent=self.window,
        ):
            return

        def apply(target):
            if self.target:
                old_identity = self.target.get("identity")
                same_window = (old_identity == target.get("identity") if old_identity
                               else self.target["title"] == target["title"])
                if not same_window or self.target["exe"].casefold() != target["exe"].casefold():
                    self.steps = [step for step in self.steps if step["kind"] not in
                                  {"click", "wait_control", "wait_visual"}]
                    self._refresh_steps()
            self.target = target
            self._show_target()
            self._change()
            self.status.set("Ventana capturada.")

        self._capture_after("Tras aceptar, activa la ventana de destino. Se capturará en 3 segundos.",
                            tas.capture_window, apply)

    def _selected_step(self):
        selected = self.timeline.selection()
        return int(selected[0]) if selected else None

    def _preview_step(self, _event=None):
        index = self._selected_step()
        if index is None or index >= len(self.steps):
            self.preview.set("Selecciona un paso para ver su acción.")
            return
        step = self.steps[index]
        if step["kind"] == "click":
            point = step["point"]
            detail = f"Clic en X {point['x']}, Y {point['y']} respecto a la ventana."
        elif step["kind"] == "key":
            detail = f"Presionar {step['keys'].upper()}."
        elif step["kind"] == "text":
            detail = f"Escribir «{self._text_preview(step['text'])}» en el campo activo."
        elif step["kind"] == "wait_control":
            detail = f"Esperar hasta {step['timeout']:g} s a que «{step['name']}» esté visible y habilitado."
        elif step["kind"] == "wait_visual":
            point = step["point"]
            detail = f"Esperar hasta {step['timeout']:g} s a que coincida la imagen en X {point['x']}, Y {point['y']}."
        else:
            detail = f"Esperar {step['seconds']:g} segundos."
        self.preview.set(f"Paso {index + 1}: {detail}")

    def _require_step(self):
        index = self._selected_step()
        if index is None:
            self.status.set("Selecciona un paso.")
        return index

    def _refresh_steps(self, selected=None):
        self.timeline.delete(*self.timeline.get_children())
        for index, step in enumerate(self.steps):
            kind = step["kind"]
            if kind == "click":
                point = step["point"]
                label, detail = "Clic", f"X {point['x']} · Y {point['y']}"
            elif kind == "key":
                label, detail = "Teclas", step["keys"].upper()
            elif kind == "text":
                label, detail = "Texto", self._text_preview(step["text"])
            elif kind == "wait_control":
                label, detail = "Esperar control", f"{step['name']} · Máx. {step['timeout']:g} s"
            elif kind == "wait_visual":
                point = step["point"]
                label, detail = "Esperar imagen", f"X {point['x']} · Y {point['y']} · Máx. {step['timeout']:g} s"
            else:
                label, detail = "Espera", f"{step['seconds']:g} s"
            self.timeline.insert("", "end", str(index), text=str(index + 1), values=(label, detail))
        if selected is not None and selected < len(self.steps):
            self.timeline.selection_set(str(selected))
            self.timeline.see(str(selected))

    def _set_step(self, step, index):
        if index is None:
            if len(self.steps) >= 30:
                self.status.set("Cada secuencia admite hasta 30 pasos.")
                return
            index = len(self.steps)
            self.steps.append(step)
        else:
            self.steps[index] = step
        self._change()
        self._refresh_steps(index)
        self.status.set("Paso actualizado.")

    @staticmethod
    def _text_preview(text):
        return text if len(text) <= 52 else f"{text[:49]}…"

    def _step_form(self, index=None):
        if self.pending:
            return
        if index is None and len(self.steps) >= 30:
            self.status.set("Cada secuencia admite hasta 30 pasos.")
            return
        step = self.steps[index] if index is not None else {}
        labels = {
            "Clic con el cursor": "cursor",
            "Clic por coordenadas": "click",
            "Pulsar teclas": "key",
            "Escribir texto": "text",
            "Esperar tiempo fijo": "wait",
            "Esperar un control": "wait_control",
            "Esperar una imagen": "wait_visual",
        }
        hints = {
            "cursor": "Activa la ventana y deja el cursor sobre el control. Zero guardará el punto sin pulsarlo.",
            "click": "Introduce X e Y en píxeles desde la esquina superior izquierda de la ventana.",
            "key": "Escribe una tecla o un atajo. Por ejemplo: Ctrl+S, Enter o Tab.",
            "text": "Zero escribirá esta línea en el campo activo. Añade un clic antes si necesitas seleccionar el campo.",
            "wait": "Indica cuántos segundos debe esperar Zero antes del paso siguiente.",
            "wait_control": "Zero sigue cuando encuentre un único control de Windows con ese nombre, visible y habilitado.",
            "wait_visual": "Marca un punto de la ventana cuando se vea como debe verse para continuar. Zero solo observará ese punto.",
        }
        dialog = tk.Toplevel(self.window)
        dialog.title("Zero · Editar paso" if step else "Zero · Añadir paso")
        dialog.transient(self.window)
        dialog.resizable(False, False)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        body = ttk.Frame(dialog, padding=18)
        body.pack()
        choice = tk.StringVar(master=dialog, value=next(
            label for label, kind in labels.items() if kind == step.get("kind", "cursor")
        ))
        picker = ttk.Combobox(body, state="readonly", textvariable=choice, values=tuple(labels), width=40)
        picker.pack(fill="x")
        help_text = tk.StringVar(master=dialog)
        ttk.Label(body, textvariable=help_text, wraplength=350, justify="left").pack(fill="x", pady=(8, 12))
        fields = ttk.Frame(body)
        fields.pack(fill="x")
        value = tk.StringVar(master=dialog)
        extra = tk.StringVar(master=dialog)
        label_one = ttk.Label(fields)
        label_two = ttk.Label(fields, text="Y")
        first = ttk.Entry(fields, textvariable=value, width=22)
        second = ttk.Entry(fields, textvariable=extra, width=12)
        fields.columnconfigure(1, weight=1)
        error = tk.StringVar(master=dialog)
        ttk.Label(body, textvariable=error, wraplength=350).pack(fill="x", pady=(6, 2))

        def show_fields(_event=None):
            kind = labels[choice.get()]
            help_text.set(hints[kind])
            error.set("")
            for widget in (label_one, label_two, first, second):
                widget.grid_remove()
            point = step.get("point", {})
            value.set({
                "click": str(point.get("x", "")), "key": step.get("keys", ""),
                "text": step.get("text", ""), "wait": str(step.get("seconds", 0.5)),
                "wait_control": step.get("name", ""), "wait_visual": str(step.get("timeout", 10)),
            }.get(kind, ""))
            extra.set(str(step.get("timeout", 10) if kind == "wait_control" else point.get("y", "")))
            if kind != "cursor":
                label_one.configure(text={"click": "X", "key": "Teclas", "text": "Texto", "wait": "Segundos",
                                          "wait_control": "Nombre", "wait_visual": "Máx. (s)"}[kind])
                label_one.grid(row=0, column=0, sticky="w", padx=(0, 6))
                first.grid(row=0, column=1, sticky="ew")
                if kind in {"click", "wait_control"}:
                    label_two.configure(text="Y" if kind == "click" else "Máx. (s)")
                    label_two.grid(row=0, column=2, padx=(8, 6))
                    second.grid(row=0, column=3)
                if _event is not None:
                    first.focus_set()

        def save(_event=None):
            kind = labels[choice.get()]
            if kind in {"cursor", "click"}:
                if self.target is None:
                    error.set("Captura primero la ventana de destino en el editor.")
                    return
                try:
                    coordinates = (int(value.get()), int(extra.get())) if kind == "click" else None
                    if coordinates and min(coordinates) < 0:
                        raise ValueError
                except ValueError:
                    error.set("Introduce coordenadas X e Y enteras y positivas.")
                    return
                dialog.destroy()
                self._mark_click(index, coordinates)
                return
            try:
                if kind in {"wait", "wait_control", "wait_visual"}:
                    try:
                        seconds = float((extra if kind == "wait_control" else value).get().replace(",", "."))
                    except ValueError:
                        raise ValueError("Escribe los segundos como número. Por ejemplo, 0,5.") from None
                    if kind in {"wait_visual", "wait_control"} and self.target is None:
                        raise ValueError("Captura primero la ventana de destino en el editor.")
                    if kind == "wait_visual":
                        if not 0.1 <= seconds <= 60:
                            raise ValueError("El tiempo máximo debe estar entre 0,1 y 60 segundos.")
                        dialog.destroy()
                        self._mark_click(index, None, timeout=seconds)
                        return
                    data = ({"kind": kind, "seconds": seconds} if kind == "wait"
                            else {"kind": kind, "timeout": seconds, "name": value.get()})
                elif kind == "key":
                    data = {"kind": kind, "keys": value.get()}
                else:
                    data = {"kind": kind, "text": value.get()}
                prepared = tas.validate_step(data)
            except ValueError as exc:
                error.set(str(exc))
                return
            dialog.destroy()
            self._set_step(prepared, index)

        picker.bind("<<ComboboxSelected>>", show_fields)
        dialog.bind("<Return>", save)
        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(8, 0))
        confirm = ttk.Button(buttons, text="Guardar paso" if step else "Añadir paso", command=save)
        confirm.pack(side="right")
        ttk.Button(buttons, text="Cancelar", command=dialog.destroy).pack(side="right", padx=(0, 6))
        show_fields()
        style_editor(dialog, confirm)
        dialog.grab_set()
        picker.focus_set()

    def _mark_click(self, index, coordinates, *, timeout=None):
        target = self.target
        prompt = ("Tras aceptar, activa la ventana de destino. Se comprobarán las coordenadas en 3 segundos."
                  if coordinates is not None else
                  "Tras aceptar, activa la ventana y deja el puntero sobre el objetivo. No hagas clic.")
        if timeout is not None:
            prompt = "Tras aceptar, activa la ventana y deja el puntero sobre la imagen que Zero deberá esperar."

        def capture():
            step = tas.capture_click(target, coordinates)
            if timeout is not None:
                step = tas.validate_step({"kind": "wait_visual", "point": step["point"], "timeout": timeout})
            return step

        self._capture_after(prompt, capture,
                            lambda step: self._set_step(step, index))

    def _edit(self):
        index = self._require_step()
        if index is not None:
            self._step_form(index)

    def _duplicate(self):
        index = self._require_step()
        if index is not None:
            self._set_step(self.steps[index], None)

    def _move(self, delta):
        index = self._require_step()
        if index is not None and 0 <= index + delta < len(self.steps):
            self.steps[index], self.steps[index + delta] = self.steps[index + delta], self.steps[index]
            self._change()
            self._refresh_steps(index + delta)

    def _remove(self):
        index = self._require_step()
        if index is not None:
            self.steps.pop(index)
            self._change()
            self._refresh_steps(max(0, index - 1))

    def _save(self):
        try:
            self.sequence_id = tas.save_sequence({
                "name": self.name.get(), "window": self.target, "steps": self.steps, "hotkey": self.hotkey.get(),
            }, self.sequence_id, bind_hotkey=self.bind_hotkey)
        except (OSError, ValueError) as exc:
            self.status.set(str(exc))
            return False
        self._refresh_library()
        hotkey = self.saved.get(self.sequence_id, {}).get("hotkey", "")
        self.hotkey.set(hotkey)
        self.dirty = False
        self.status.set(f"Secuencia guardada. Pulsa {hotkey} para ejecutarla." if hotkey else "Secuencia guardada.")
        return True

    def _voice(self):
        if self._save():
            self.open_voice(tas.sequence_command(self.sequence_id))

    def _test_step(self):
        index = self._require_step()
        if index is not None:
            self._run(index + 1)

    def _run(self, step=None):
        if self.pending:
            return
        if (self.dirty or self.sequence_id is None) and not self._save():
            return
        action = f"el paso {step}" if step else "la secuencia"
        if not messagebox.askokcancel(
            "Ejecutar TAS", f"Se ejecutará {action} en {self.target['title']}.\n"
            "Zero intentará activar esa ventana. Pulsa F8 para detener.",
            parent=self.window,
        ):
            return
        self.pending = True
        command = tas.sequence_command(self.sequence_id, step)
        self.window.withdraw()
        progress_window = tk.Toplevel(self.window)
        progress_window.title("Zero · TAS")
        from core.app_settings import apply_panel_opacity

        apply_panel_opacity(progress_window)
        progress_window.attributes("-topmost", True)
        progress_window.protocol("WM_DELETE_WINDOW", progress_window.withdraw)
        progress_window.geometry(f"+{max(0, progress_window.winfo_screenwidth() - 300)}+40")
        progress_label = tk.Label(progress_window, text="Preparando secuencia…", padx=16, pady=10)
        progress_label.pack()
        result = queue.SimpleQueue()

        def worker():
            try:
                message = self.execute(command, lambda phase: result.put(("progress", phase)))
            except Exception as exc:
                message = str(exc)
            result.put(("done", message))

        def poll():
            try:
                kind, message = result.get_nowait()
            except queue.Empty:
                self.window.after(150, poll)
                return
            if kind == "progress":
                if message.startswith("tas_step:"):
                    _, number, total = message.split(":")
                    self.status.set(f"Ejecutando paso {number} de {total}…")
                    progress_label.configure(text=f"Ejecutando paso {number} de {total} · F8 detiene")
                self.window.after(150, poll)
                return
            self.pending = False
            progress_window.destroy()
            self.window.deiconify()
            self.window.lift()
            self.status.set(message)

        threading.Thread(target=worker, daemon=True).start()
        self.window.after(150, poll)
