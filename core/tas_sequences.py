"""Secuencias TAS locales creadas explícitamente desde el editor."""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
import time
import uuid
from pathlib import Path, PureWindowsPath

from core.discord_tas import PATCH_LENGTH, _matches_patch, _patch_at, capture_point, physical_pixels
from core.voice_intent import normalize
from tools import autonomy
from tools.windows_control import focus_window_handle, foreground_window_state, window_at_point

PATH = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero" / "tas-sequences-v1.json"
_PREFIX = "ejecuta tas "
_STEP_COMMAND = re.compile(r"ejecuta paso ([1-9][0-9]?) de tas (.+)")
_ID = re.compile(r"[a-f0-9]{32}")
_BLOCKED_APPS = {
    "cmd.exe", "powershell.exe", "pwsh.exe", "windowsterminal.exe", "openconsole.exe",
    "conhost.exe", "regedit.exe", "taskmgr.exe", "lockapp.exe", "logonui.exe",
}
_KEY_NAMES = {
    "enter", "tab", "esc", "space", "backspace", "delete", "up", "down", "left",
    "right", "home", "end", "pageup", "pagedown", *(f"f{i}" for i in range(1, 13) if i != 8),
}
_MODIFIERS = {"ctrl", "alt", "shift"}


class TASStopped(RuntimeError):
    pass


def validate_keys(text):
    keys = [key.strip().lower() for key in text.split("+")]
    if (
        not 1 <= len(keys) <= 3 or len(set(keys)) != len(keys)
        or any(key not in _MODIFIERS for key in keys[:-1])
        or (keys[-1] not in _KEY_NAMES and not re.fullmatch(r"[a-z0-9]", keys[-1]))
        or (keys[-1] in {"tab", "esc", "f4"} and "alt" in keys[:-1])
        or set(keys) in ({"ctrl", "esc"}, {"ctrl", "alt", "delete"})
    ):
        raise ValueError("Usa una tecla o un atajo de la app, por ejemplo Ctrl+S. F8 queda para detener.")
    return "+".join(keys)


def _valid_app(window):
    return (
        isinstance(window, dict) and isinstance(window.get("title"), str) and bool(window["title"].strip())
        and isinstance(window.get("exe"), str) and PureWindowsPath(window["exe"]).is_absolute()
        and PureWindowsPath(window["exe"]).name.casefold().endswith(".exe")
        and PureWindowsPath(window["exe"]).name.casefold() not in _BLOCKED_APPS
        and window["title"].strip().casefold() != "zero"
        and not window["title"].strip().casefold().startswith("zero ·")
    )


def validate_step(step):
    kind = step["kind"]
    if kind == "key":
        return {"kind": kind, "keys": validate_keys(step["keys"])}
    if kind == "text":
        text = step["text"]
        if not isinstance(text, str) or not text.strip() or len(text) > 500 or not text.isprintable():
            raise ValueError("Escribe entre 1 y 500 caracteres en una sola línea.")
        return {"kind": kind, "text": text}
    if kind == "wait":
        seconds = float(step["seconds"])
        if not math.isfinite(seconds) or not 0.05 <= seconds <= 15:
            raise ValueError("Cada espera debe durar entre 0,05 y 15 segundos.")
        return {"kind": kind, "seconds": seconds}
    if kind == "click":
        point = step["point"]
        x, y, width, height = (point[key] for key in ("x", "y", "width", "height"))
        patch = point["patch"]
        if (
            all(type(value) is int for value in (x, y, width, height))
            and 24 <= x < width - 24 and 12 <= y < height - 12
            and isinstance(patch, str) and re.fullmatch(rf"[0-9a-f]{{{PATCH_LENGTH * 2}}}", patch)
        ):
            return {"kind": kind, "point": {"x": x, "y": y, "width": width, "height": height, "patch": patch}}
    raise ValueError("El paso no es válido. Vuelve a crearlo en el editor.")


def _validate_sequence(sequence):
    name = sequence["name"].strip()
    window = sequence["window"]
    raw = sequence["steps"]
    if not (3 <= len(name) <= 56 and normalize(name).strip(" .") and "\n" not in name):
        raise ValueError("Escribe un nombre de 3 a 56 caracteres.")
    if not _valid_app(window):
        raise ValueError("Captura primero la ventana de destino.")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 30:
        raise ValueError("Añade entre 1 y 30 pasos.")
    steps = [validate_step(step) for step in raw]
    if sum(step.get("seconds", 0) for step in steps) > 120:
        raise ValueError("Las esperas de una secuencia pueden durar hasta 120 segundos en total.")
    return {"name": name, "window": window, "steps": steps}


def load_sequences():
    try:
        if PATH.stat().st_size > 2_000_000:
            raise ValueError
        document = json.loads(PATH.read_text(encoding="utf-8"))
        if not isinstance(document, dict):
            raise ValueError
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise ValueError("No pude leer las secuencias TAS locales.") from None
    saved = {}
    for key, data in document.items():
        if _ID.fullmatch(key):
            try:
                saved[key] = _validate_sequence(data)
            except (TypeError, KeyError, ValueError, AttributeError):
                continue
    return saved


def _write_sequences(sequences):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=PATH.parent, mode="w", encoding="utf-8", delete=False,
    ) as file:
        json.dump(sequences, file, ensure_ascii=False, indent=2)
        temporary = Path(file.name)
    try:
        temporary.replace(PATH)
    finally:
        temporary.unlink(missing_ok=True)


def save_sequence(sequence, sequence_id=None):
    saved = load_sequences()
    if sequence_id is not None and sequence_id not in saved:
        raise ValueError("La secuencia ya no existe. Créala de nuevo.")
    sequence = _validate_sequence(sequence)
    label = normalize(sequence["name"]).strip(" .")
    if _ID.fullmatch(label):
        raise ValueError("Usa un nombre descriptivo para la secuencia.")
    if any(normalize(data["name"]).strip(" .") == label for key, data in saved.items() if key != sequence_id):
        raise ValueError("Ya existe una secuencia con ese nombre.")
    key = sequence_id or uuid.uuid4().hex
    _write_sequences({**saved, key: sequence})
    return key


def delete_sequence(sequence_id):
    sequences = load_sequences()
    if sequences.pop(sequence_id, None) is not None:
        _write_sequences(sequences)


def sequence_command(sequence_id, step=None):
    return f"ejecuta paso {step} de tas {sequence_id}" if step else f"{_PREFIX}{sequence_id}"


def parse_command(text):
    plain = normalize(text).strip(" .")
    match = _STEP_COMMAND.fullmatch(plain)
    if match:
        return match[2], int(match[1])
    if plain.startswith(_PREFIX):
        return plain.removeprefix(_PREFIX), None
    return None


def find_sequence(target):
    saved = load_sequences()
    if _ID.fullmatch(target):
        return target, saved.get(target)
    matches = [(key, sequence) for key, sequence in saved.items()
               if normalize(sequence["name"]).strip(" .") == target]
    return matches[0] if len(matches) == 1 else (None, None)


def resolve_voice_sequence(text):
    parsed = parse_command(text)
    if not parsed or parsed[1] is not None:
        return None
    try:
        key, sequence = find_sequence(parsed[0])
    except ValueError:
        return None
    return sequence_command(key) if sequence is not None else None


def _window_process(handle):
    import win32api
    import win32con
    import win32process

    _, pid = win32process.GetWindowThreadProcessId(handle)
    process = win32api.OpenProcess(win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ, False, pid)
    try:
        executable = win32process.GetModuleFileNameEx(process, 0)
        started = win32process.GetProcessTimes(process)["CreationTime"].isoformat()
        return executable, {"handle": handle, "pid": pid, "started": started}
    finally:
        process.Close()


def capture_window():
    handle, title, _ = foreground_window_state()
    executable, identity = _window_process(handle)
    window = {"title": title, "exe": executable, "identity": identity}
    if not _valid_app(window):
        raise ValueError("Activa la aplicación de destino antes de capturar.")
    return window


def _read_window_process(handle):
    import pywintypes

    try:
        return _window_process(handle)
    except pywintypes.error:
        return "", None


def _live_target_handle(target):
    import win32gui

    saved = target.get("identity")
    handle = saved.get("handle") if isinstance(saved, dict) else None
    if type(handle) is int and 0 < handle < 2**63 and win32gui.IsWindowVisible(handle):
        executable, identity = _read_window_process(handle)
        if identity == saved and executable.casefold() == target["exe"].casefold():
            return handle
    return None


def _same_window(handle, title, target):
    return title == target["title"] and _read_window_process(handle)[0].casefold() == target["exe"].casefold()


def _find_target_window(target, active, title):
    import win32gui

    live = _live_target_handle(target)
    if live is not None:
        return live
    if _same_window(active, title, target):
        return active
    matches = []

    def collect(handle, _):
        if win32gui.IsWindowVisible(handle) and _same_window(handle, win32gui.GetWindowText(handle), target):
            matches.append(handle)
        return True

    win32gui.EnumWindows(collect, None)
    return matches[0] if len(matches) == 1 else None


def capture_click(target, relative=None):
    import win32gui

    with physical_pixels():
        handle, title, bounds = foreground_window_state()
        live = _live_target_handle(target)
        if not (handle == live if live is not None else _same_window(handle, title, target)):
            raise ValueError("Activa primero la ventana que capturaste.")
        if relative is None:
            x, y = win32gui.GetCursorPos()
        else:
            x, y = bounds[0] + relative[0], bounds[1] + relative[1]
        return {"kind": "click", "point": capture_point(handle, bounds, x, y, application="la aplicación")}


class _Keys:
    def __init__(self, sender):
        self.sender = sender
        self.held = []

    def press(self, keys, check):
        try:
            for key in keys.split("+"):
                check()
                self.held.append(key)
                self.sender.keyDown(key, _pause=False)
        finally:
            self.release_all()

    def release_all(self):
        # El backend de Windows libera incluso si se activó el failsafe del ratón.
        while self.held:
            self.sender.platformModule._keyUp(self.held.pop())


def replay(sequence, step=None, *, progress=None):
    import pyautogui
    import win32api
    import win32con

    target = sequence["window"]
    steps = sequence["steps"]
    if step is not None:
        if not 1 <= step <= len(steps):
            raise ValueError("Ese paso ya no existe.")
        steps = [steps[step - 1]]

    def check_stop():
        if autonomy.stopped() or autonomy.budget_exceeded() or win32api.GetAsyncKeyState(win32con.VK_F8) & 0x8001:
            raise TASStopped("Secuencia TAS detenida.")

    with physical_pixels():
        deadline = time.monotonic() + 12
        attempted = None
        while True:
            check_stop()
            try:
                handle, title, bounds = foreground_window_state()
            except RuntimeError:
                # Windows puede quedarse momentáneamente sin ventana activa al cambiar el foco.
                handle, title = None, ""
            candidate = _find_target_window(target, handle, title)
            if candidate is not None and candidate == handle:
                break
            if candidate is not None and candidate != attempted:
                check_stop()
                attempted = candidate
                try:
                    focus_window_handle(candidate)
                except RuntimeError:
                    # La ventana puede cerrarse mientras se solicita el foco.
                    pass
                else:
                    time.sleep(0.1)
                    continue
            if progress is not None:
                progress("tas_focus")
            if time.monotonic() >= deadline:
                raise RuntimeError("No se activó la ventana guardada. Ábrela e inténtalo de nuevo.")
            time.sleep(0.1)
        if progress is not None:
            progress("acting")

        def check_window():
            check_stop()
            active, _, current = foreground_window_state()
            if active != handle or current != bounds:
                raise RuntimeError("La ventana TAS perdió el foco o cambió de tamaño o posición.")

        keys = _Keys(pyautogui)
        for index, action in enumerate(steps):
            number = step if step is not None else index + 1
            if progress is not None:
                progress(f"tas_step:{number}:{len(sequence['steps'])}")
            check_window()
            try:
                if action["kind"] == "wait":
                    until = time.monotonic() + action["seconds"]
                    while time.monotonic() < until:
                        check_window()
                        time.sleep(min(0.05, max(0, until - time.monotonic())))
                elif action["kind"] == "key":
                    keys.press(action["keys"], check_window)
                elif action["kind"] == "text":
                    from pywinauto.keyboard import KeyAction

                    units = action["text"].encode("utf-16-le")
                    for offset in range(0, len(units), 2):
                        check_window()
                        KeyAction(chr(int.from_bytes(units[offset:offset + 2], "little"))).run()
                else:
                    left, top, right, bottom = bounds
                    point = action["point"]
                    x, y = left + point["x"], top + point["y"]
                    if ((right - left, bottom - top) != (point["width"], point["height"])
                            or window_at_point(x, y) != handle
                            or not _matches_patch(bytes.fromhex(point["patch"]), _patch_at(x, y))):
                        raise RuntimeError(f"El punto de clic en X {point['x']}, Y {point['y']} cambió.")
                    check_window()
                    if window_at_point(x, y) != handle:
                        raise RuntimeError("Otra ventana cubre el punto de clic.")
                    pyautogui.click(x, y)
            except pyautogui.FailSafeException:
                raise TASStopped("El ratón activó la parada de seguridad.") from None
            except TASStopped:
                raise
            except RuntimeError as exc:
                raise RuntimeError(f"Paso {number}: {exc}") from exc
        check_stop()


def run_command(target, step, progress=None):
    try:
        _, sequence = find_sequence(target)
        if sequence is None:
            return "No encontré esa secuencia TAS guardada.", "blocked"
        replay(sequence, step, progress=progress)
    except TASStopped as exc:
        return str(exc), "stopped"
    except (OSError, RuntimeError, ValueError) as exc:
        return str(exc), "blocked"
    if step is not None:
        return f"Ejecuté el paso {step} de «{sequence['name']}».", "unverified"
    return f"Ejecuté la secuencia «{sequence['name']}».", "unverified"
