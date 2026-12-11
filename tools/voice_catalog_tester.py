import json
import queue
import threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk

root_path = Path(__file__).resolve().parents[1]
from dotenv import load_dotenv
load_dotenv(root_path / ".env")
import sounddevice as sd
from core.fast_actions import match_fast_action
from core.moonshine_asr import load_transcriber, transcribe
from core.voice_profile import input_device
from core.wake_word import spoken_command
from core.window_icon import APP_ID, apply_tk_icon, set_app_user_model_id
from tools.apps import installed_voice_names

cases = []
report = root_path / "logs" / "voice_catalog_trials.json"
saved = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
def main():
    set_app_user_model_id(APP_ID)
    root = tk.Tk()
    root.title("Zero · Pruebas del catálogo de voz")
    apply_tk_icon(root)
    root.geometry("820x580+45+100")
    root.minsize(690,450)
    frame = ttk.Frame(root,padding=18)
    frame.pack(fill="both",expand=True)
    ttk.Label(frame,text="Prueba las aplicaciones por voz",font=("Segoe UI",19,"bold")).pack(anchor="w")
    ttk.Label(frame,text="Elige un nombre, graba la orden y revisa qué entendió Tiny. La prueba no abre nada.").pack(anchor="w",pady=(3,10))
    query = tk.StringVar()
    group = tk.StringVar(value="Todos")
    filters = ttk.Frame(frame)
    filters.pack(fill="x")
    ttk.Entry(filters,textvariable=query).pack(side="left",fill="x",expand=True,padx=(0,8))
    ttk.Combobox(filters,textvariable=group,state="readonly",values=("Todos","Aplicaciones","Steam"),width=16).pack(side="left")
    list_area=ttk.Frame(frame)
    list_area.pack(fill="both",expand=True,pady=8)
    names=tk.Listbox(list_area,height=12,exportselection=False)
    bar=ttk.Scrollbar(list_area,command=names.yview)
    names.configure(yscrollcommand=bar.set)
    bar.pack(side="right",fill="y")
    names.pack(side="left",fill="both",expand=True)
    prompt=tk.StringVar(value="")
    state=tk.StringVar(value="Preparando Moonshine Tiny…")
    details=tk.StringVar(value="")
    count=tk.StringVar(value="")
    ttk.Label(frame,textvariable=prompt,font=("Segoe UI",13,"bold"),wraplength=720).pack(anchor="w")
    ttk.Label(frame,textvariable=details,wraplength=720).pack(anchor="w",pady=(3,4))
    ttk.Label(frame,textvariable=state,wraplength=720).pack(anchor="w")
    footer=ttk.Frame(frame)
    footer.pack(fill="x",pady=(10,0))
    ttk.Label(footer,textvariable=count).pack(side="right")
    events=queue.SimpleQueue()
    filtered=[]
    model=None
    busy=False

    def current():
        indices=names.curselection()
        return filtered[indices[0]] if indices else None

    def display(*_):
        selected=current()
        record.configure(state="normal" if model is not None and selected and not busy else "disabled")
        if selected:
            prompt.set(selected["frase"])
            item=saved.get(selected["frase"])
            details.set(f"Último intento: {item['transcrito']} · {item['resultado']}" if item else "")

    def redraw(*_):
        old=current()
        text=query.get().strip().casefold()
        filtered[:] = [item for item in cases if (group.get()=="Todos" or item["grupo"]==group.get())
                       and text in item["nombre"].casefold()]
        names.delete(0,"end")
        for item in filtered:
            result=saved.get(item["frase"],{}).get("resultado","pendiente")
            names.insert("end",f"{item['nombre']}  ·  {item['grupo']}  ·  {result}")
        if filtered:
            index=filtered.index(old) if old in filtered else 0
            names.selection_set(index)
            names.see(index)
        else:
            prompt.set("Sin resultados")
            details.set("")
        current_phrases = {item["frase"] for item in cases}
        count.set(f"{len(current_phrases & saved.keys())} de {len(cases)} probados")
        display()

    def next_pending():
        indices = names.curselection()
        start = indices[0] + 1 if indices else 0
        for index in list(range(start, len(filtered))) + list(range(start)):
            if filtered[index]["frase"] not in saved:
                names.selection_clear(0,"end")
                names.selection_set(index)
                names.see(index)
                display()
                return
        state.set("Ya probaste todos los nombres de esta vista.")

    def run_trial():
        nonlocal busy
        item=current()
        if busy or model is None or item is None:
            return
        busy=True
        display()
        state.set("Abriendo micrófono…")
        def work():
            try:
                device,info=input_device(sd)
                rate=int(info["default_samplerate"])
                with sd.RawInputStream(samplerate=rate,channels=1,dtype="int16",device=device) as stream:
                    events.put(("recording",None))
                    data,overflow=stream.read(rate*4)
                if overflow:
                    raise RuntimeError("Se perdió parte del audio. Repite el intento.")
                heard=transcribe(model,bytes(data),rate)
                command=spoken_command(heard)
                action=match_fast_action(command) if command else None
                expected_action = match_fast_action(item["orden"]) if item["orden"] else None
                if not action:
                    result = "sin coincidencia"
                elif expected_action and all(
                    action[key] == expected_action[key] for key in ("tool", "arguments")
                ):
                    result = "acertó"
                else:
                    result = "otro destino"
                events.put(("result",{"frase":item["frase"],"transcrito":heard or "Sin texto",
                                       "orden":command,"esperado":item["orden"],"resultado":result}))
            except Exception as exc:
                events.put(("error",str(exc)))
        threading.Thread(target=work,daemon=True).start()

    record=ttk.Button(footer,text="Grabar intento",command=run_trial,state="disabled")
    record.pack(side="left")
    ttk.Button(footer,text="Siguiente pendiente",command=next_pending).pack(side="left",padx=(8,0))
    names.bind("<<ListboxSelect>>",display)
    query.trace_add("write",redraw)
    group.trace_add("write",redraw)
    redraw()

    def prepare():
        try:
            recognizer = load_transcriber()
            apps, games = installed_voice_names()
            available = []
            for group_name, entries in (("Aplicaciones", apps), ("Steam", games)):
                for name in entries:
                    phrase = f"Abre {name}" if group_name == "Aplicaciones" else f"Juega a {name} en Steam"
                    available.append({"grupo": group_name, "nombre": name, "frase": phrase,
                                      "orden": spoken_command(phrase)})
            events.put(("ready", (recognizer, available)))
        except Exception as exc:
            events.put(("error",str(exc)))

    def drain():
        nonlocal model,busy
        try:
            while True:
                kind,value=events.get_nowait()
                if kind=="ready":
                    model, loaded_cases = value
                    cases[:] = loaded_cases
                    state.set("Pulsa Grabar intento y espera a «Habla ahora».")
                    redraw()
                elif kind=="recording":
                    state.set("Habla ahora. Di la frase una vez.")
                elif kind=="result":
                    busy=False
                    saved[value["frase"]]=value
                    report.write_text(json.dumps(saved,ensure_ascii=False,indent=2),encoding="utf-8")
                    state.set(f"Entendió: {value['transcrito']}  ·  Ruta: {value['orden'] or 'ninguna'}")
                    redraw()
                else:
                    busy=False
                    state.set(value)
                    display()
        except queue.Empty:
            root.after(80,drain)

    threading.Thread(target=prepare,daemon=True).start()
    root.after(80,drain)
    root.mainloop()


if __name__ == "__main__":
    main()
