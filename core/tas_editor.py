"""Editor de secuencias TAS de Windows para Zero."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from core import tas_sequences as tas
from core.editor_style import style_editor


class TASEditor:
    def __init__(self, root, execute, open_voice):
        self.execute = execute
        self.open_voice = open_voice
        self.sequence_id = None
        self.target = None
        self.steps = []
        self.dirty = False
        self.pending = False
        self.window = tk.Toplevel(root)
        self.window.title("Zero · Secuencias TAS")
        self.window.geometry("830x560")
        self.window.protocol("WM_DELETE_WINDOW", self._close)
        self.window.columnconfigure(0, weight=1)
        self.window.rowconfigure(0, weight=1)

        panel = ttk.Frame(self.window, padding=20)
        panel.grid(sticky="nsew")
        panel.columnconfigure(1, weight=1)
        panel.rowconfigure(2, weight=1)
        ttk.Label(panel, text="Secuencias TAS", font=("Segoe UI", 22, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w",
        )
        ttk.Label(panel, text="Crea una secuencia para una aplicación y ejecútala desde Zero.").grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(2, 16),
        )

        library = ttk.Frame(panel)
        library.grid(row=2, column=0, sticky="ns", padx=(0, 18))
        library.columnconfigure(0, weight=1)
        library.rowconfigure(1, weight=1)
        ttk.Label(library, text="Secuencias guardadas", font=("Segoe UI", 10, "bold")).grid(row=0, sticky="w")
        self.library = tk.Listbox(
            library, width=22, height=1, exportselection=False, borderwidth=0, highlightthickness=1,
            background="#171d2a", foreground="#eef1f8", selectbackground="#83e3cb",
            selectforeground="#0c1b1a", highlightbackground="#39445a",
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
        self.target_label = tk.StringVar()
        self.status = tk.StringVar()
        row = ttk.Frame(body)
        row.grid(row=0, column=0, sticky="ew")
        ttk.Label(row, text="Nombre").pack(side="left", padx=(0, 8))
        ttk.Entry(row, textvariable=self.name).pack(side="left", fill="x", expand=True)
        self.name.trace_add("write", lambda *_: self._change())

        row = ttk.Frame(body)
        row.grid(row=1, column=0, sticky="ew", pady=(9, 14))
        ttk.Label(row, textvariable=self.target_label, wraplength=310).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Capturar ventana", command=self._capture_target).pack(side="right")
        ttk.Label(body, text="Pasos", font=("Segoe UI", 10, "bold")).grid(row=2, column=0, sticky="w")

        timeline = ttk.Frame(body)
        timeline.grid(row=3, column=0, sticky="nsew", pady=(4, 7))
        timeline.columnconfigure(0, weight=1)
        timeline.rowconfigure(0, weight=1)
        self.timeline = ttk.Treeview(timeline, columns=("type", "detail"), height=1, selectmode="browse")
        self.timeline.heading("#0", text="#")
        self.timeline.heading("type", text="Acción")
        self.timeline.heading("detail", text="Detalle")
        self.timeline.column("#0", width=38, stretch=False, anchor="center")
        self.timeline.column("type", width=82, stretch=False)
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
        for index, (label, action) in enumerate((
            ("+ Clic", self._mark_click),
            ("+ Teclas", lambda: self._key_step(None)),
            ("+ Espera", lambda: self._wait_step(None)),
            ("Editar", self._edit),
            ("Subir", lambda: self._move(-1)),
            ("Bajar", lambda: self._move(1)),
            ("Quitar", self._remove),
        )):
            ttk.Button(row, text=label, command=action).grid(
                row=index // 4, column=index % 4, sticky="ew", padx=(0, 4), pady=(0, 4),
            )

        row = ttk.Frame(body)
        row.grid(row=6, column=0, sticky="ew", pady=(12, 0))
        row.columnconfigure(1, weight=1)
        save = ttk.Button(row, text="Guardar", command=self._save)
        save.grid(row=0, column=0, sticky="w")
        ttk.Button(row, text="Asignar voz…", command=self._voice).grid(row=1, column=0, sticky="w", pady=(4, 0))
        ttk.Button(row, text="Ejecutar todo", command=self._run).grid(row=0, column=1, sticky="e")
        ttk.Button(row, text="Probar paso", command=self._test_step).grid(row=1, column=1, sticky="e", pady=(4, 0))

        ttk.Separator(panel).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(14, 8))
        ttk.Label(panel, textvariable=self.status, wraplength=730).grid(
            row=4, column=0, columnspan=2, sticky="ew",
        )
        style_editor(self.window, save)
        self._load()
        self._refresh_library()
        self.window.update_idletasks()
        self.window.minsize(max(760, self.window.winfo_reqwidth()), max(490, self.window.winfo_reqheight()))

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
        self.target = data["window"] if data else None
        self.steps = list(data["steps"]) if data else []
        self._show_target()
        self._refresh_steps()
        self.dirty = False
        self.status.set("Zero activa la ventana guardada. F8 detiene la ejecución.")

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
            tas.delete_sequence(self.sequence_id)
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
            "Cambiar destino", "Si eliges otra ventana, se quitarán los clics de la anterior.",
            parent=self.window,
        ):
            return

        def apply(target):
            if self.target:
                old_identity = self.target.get("identity")
                same_window = (old_identity == target.get("identity") if old_identity
                               else self.target["title"] == target["title"])
                if not same_window or self.target["exe"].casefold() != target["exe"].casefold():
                    self.steps = [step for step in self.steps if step["kind"] != "click"]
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

    def _mark_click(self, index=None):
        if self.target is None:
            self.status.set("Captura primero la ventana de destino.")
            return
        self._capture_after(
            "Tras aceptar, activa la ventana y deja el puntero sobre el objetivo. No hagas clic.",
            lambda: tas.capture_click(self.target),
            lambda step: self._set_step(step, index),
        )

    def _key_step(self, index):
        keys = simpledialog.askstring(
            "Teclas", "Escribe una tecla o combinación. Ejemplos Ctrl+S, Enter",
            initialvalue=self.steps[index]["keys"] if index is not None else "", parent=self.window,
        )
        if keys is not None:
            try:
                self._set_step({"kind": "key", "keys": tas.validate_keys(keys)}, index)
            except ValueError as exc:
                self.status.set(str(exc))

    def _wait_step(self, index):
        seconds = simpledialog.askfloat(
            "Espera", "Segundos de espera", minvalue=0.05, maxvalue=15,
            initialvalue=self.steps[index]["seconds"] if index is not None else 0.5, parent=self.window,
        )
        if seconds is not None:
            self._set_step({"kind": "wait", "seconds": seconds}, index)

    def _edit(self):
        index = self._require_step()
        if index is not None:
            {"click": self._mark_click, "key": self._key_step, "wait": self._wait_step}[self.steps[index]["kind"]](index)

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
                "name": self.name.get(), "window": self.target, "steps": self.steps,
            }, self.sequence_id)
        except (OSError, ValueError) as exc:
            self.status.set(str(exc))
            return False
        self.dirty = False
        self._refresh_library()
        self.status.set("Secuencia guardada.")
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
