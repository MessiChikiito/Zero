"""Secuencia fija de teclado y ratón para la aplicación de Discord."""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import time
from pathlib import Path, PureWindowsPath

from core.discord_rpc import DiscordRPCError, join_linked_channel, join_linked_discord, leave_linked_discord
from core.voice_intent import DISCORD_CHANNELS, DISCORD_QUESTION
from tools import autonomy
from tools.windows_control import focus_window_handle, foreground_window_state, window_at_point


_SWITCHER_PROMPTS = {
    "a donde quieres ir", "where would you like to go",
    "busca servidores canales o md", "search servers channels or dms",
}
_VOICE_HEADINGS = {"buscando canales de voz", "searching voice channels", "voice channels"}
_SERVER = "los papus"
_OCR_SCRIPT = Path(__file__).with_name("discord_ocr.ps1")


def _discord_window():
    import win32api
    import win32con
    import win32process
    from pywinauto import Desktop

    matching = []
    for window in Desktop(backend="win32").windows():
        title = window.window_text().casefold()
        if title != "discord" and not title.endswith(" - discord"):
            continue
        process = win32api.OpenProcess(
            win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ,
            False, window.process_id(),
        )
        try:
            executable = win32process.GetModuleFileNameEx(process, 0)
        finally:
            process.Close()
        if PureWindowsPath(executable).name.casefold() == "discord.exe":
            matching.append(window)
    return matching[0] if len(matching) == 1 else None


def _screen_one_source(labels, monitor_count):
    numbered = {"pantalla 1", "screen 1", "display 1", "monitor 1"}
    matches = [index for index, label in enumerate(labels) if label in numbered]
    if not matches and monitor_count == 1:
        desktop = {"pantalla completa", "toda la pantalla", "entire screen", "full screen",
                   "pantalla principal", "primary screen", "primary display"}
        matches = [index for index, label in enumerate(labels) if label in desktop]
    return matches[0] if len(matches) == 1 else None


_SHARE_LABELS = {"compartir pantalla", "compartir tu pantalla", "comparte tu pantalla",
                 "share screen", "share your screen", "start screen share"}
_SCREEN_TABS = {"pantalla completa", "pantallas", "entire screen", "screens", "displays"}
_STOP_STREAM = {"dejar de transmitir", "dejar de compartir pantalla", "stop streaming", "stop sharing"}
_LEAVE_LABELS = {"desconectar", "disconnect"}
_SCREEN_SHARE_LOCK = threading.Lock()
_SHARE_FOCUS_CHANGED = (
    "Discord tomó el foco al abrir el selector. Zero canceló antes de transmitir. "
    "Deja Discord abierto detrás de tu juego y vuelve a decir la orden."
)


def _wait_for_control(find, *, timeout=3.0):
    deadline = time.monotonic() + timeout
    while not autonomy.stopped():
        result = find()
        if result is not None or time.monotonic() >= deadline:
            return result
        time.sleep(0.15)
    return None


def _share_screen_in_window(current_window, monitor_count, *, background, took_focus, preview=False, stop=False):
    from comtypes import COMError
    from pywinauto.uia_defines import NoPatternInterfaceError

    from core.voice_intent import normalize

    discord = current_window()

    def name(control):
        return normalize(control.window_text()).strip(" .")

    def controls(container, kind):
        return [control for control in container.descendants(control_type=kind)
                if control.is_visible() and control.is_enabled()]

    def matches_button(button, labels):
        return name(button) in labels or any(name(child) in labels for child in button.children(control_type="Text"))

    def supports_toggle(button):
        try:
            button.iface_toggle
        except NoPatternInterfaceError:
            return False
        return True

    def share_button():
        named = [button for button in controls(discord, "Button") if matches_button(button, _SHARE_LABELS)]
        # Chromium expone el texto de ayuda como hermano del botón sin nombre.
        described = []
        for label in controls(discord, "Text"):
            if name(label) not in _SHARE_LABELS or label.element_info.element.CurrentAriaRole != "description":
                continue
            parent = label.parent()
            if parent is None:
                continue
            previous = None
            for sibling in parent.children():
                if sibling.element_info == label.element_info:
                    if (previous is not None and previous.element_info.control_type == "Button"
                            and not name(previous) and previous.is_visible() and previous.is_enabled()):
                        described.append(previous)
                    break
                previous = sibling
        if background:
            # La barra de la llamada solo expone Invoke; el botón del panel de voz
            # ofrece Toggle y abre el selector sin activar Discord.
            candidates = [button for button in named + described if supports_toggle(button)]
            if len(candidates) == 1:
                return candidates[0]
        if named:
            return named[0] if len(named) == 1 else None
        return described[0] if len(described) == 1 else None

    def stop_button(container):
        return next((button for button in controls(container, "Button") if name(button) in _STOP_STREAM), None)

    if stop:
        button = stop_button(discord)
        if button is None:
            return "Discord no muestra ninguna transmisión tuya activa.", "not_streaming"
        if autonomy.stopped() or took_focus():
            return "Zero canceló la orden antes de detener el directo.", "stopped"
        try:
            button.iface_invoke.Invoke()
        except COMError:
            pass

        def stream_ended():
            try:
                return True if stop_button(current_window()) is None else None
            except COMError:
                return None

        if _wait_for_control(stream_ended):
            return "Discord confirmó que el directo terminó.", "verified"
        return "No pude confirmar que Discord detuviera el directo.", "unverified"

    def screen_tab():
        matches = [tab for tab in controls(discord, "TabItem") if name(tab) in _SCREEN_TABS]
        return matches[0] if len(matches) == 1 else None

    def show_screens(tab):
        try:
            tab.iface_selection_item.Select()
        except NoPatternInterfaceError:
            tab.iface_invoke.Invoke()

    if took_focus():
        return _SHARE_FOCUS_CHANGED, "focus_changed"
    if stop_button(discord) is not None:
        return "Ya hay una transmisión activa en Discord.", "already_streaming"

    tab = screen_tab()
    if tab is None:
        button = _wait_for_control(share_button)
        if button is None:
            return "No encontré el botón Compartir pantalla en una llamada activa de Discord.", "share_button"
        if autonomy.stopped():
            return "Compartir pantalla se detuvo.", "stopped"
        if took_focus():
            return _SHARE_FOCUS_CHANGED, "focus_changed"
        try:
            toggle = button.iface_toggle
        except NoPatternInterfaceError:
            if background:
                return "Discord no ofrece un control de transmisión en segundo plano en esta ventana.", "share_button"
            button.iface_invoke.Invoke()
        else:
            # El patrón Toggle abre el selector de Discord sin activar la ventana.
            if toggle.CurrentToggleState == 0:
                toggle.Toggle()

        tab = _wait_for_control(screen_tab)
    if took_focus():
        return _SHARE_FOCUS_CHANGED, "focus_changed"
    if autonomy.stopped():
        return "Compartir pantalla se detuvo.", "stopped"
    if tab is None:
        return "Discord no abrió la pestaña Pantalla completa.", "screen_tab"

    show_screens(tab)
    dialog = tab.parent()
    for _ in range(4):
        if dialog is None or dialog.element_info.control_type == "Window":
            break
        dialog = dialog.parent()
    if dialog is None or dialog.element_info.control_type != "Window":
        return "No pude identificar el selector de monitores de Discord.", "screen_dialog"

    def screen_one():
        buttons = controls(dialog, "Button")
        index = _screen_one_source([name(button) for button in buttons], monitor_count)
        return buttons[index] if index is not None else None

    monitor = _wait_for_control(screen_one)
    if took_focus():
        return _SHARE_FOCUS_CHANGED, "focus_changed"
    if autonomy.stopped():
        return "Compartir pantalla se detuvo.", "stopped"
    if monitor is None:
        return "Discord no mostró una opción única para Pantalla 1.", "screen_one"
    if preview:
        return "Discord mostró Pantalla 1 en el selector, sin iniciar la transmisión.", "ready"

    # En el selector actual, pulsar la fuente ya inicia Go Live.
    try:
        monitor.iface_invoke.Invoke()
    except COMError:
        # Chromium puede destruir el selector al procesar la acción.
        pass

    def active_stream():
        took_focus()
        try:
            return stop_button(current_window())
        except COMError:
            # Discord reconstruye su árbol de accesibilidad al pasar a En vivo.
            return None

    if _wait_for_control(active_stream) is not None:
        if took_focus():
            return "Pantalla 1 está en directo. Discord tomó el foco al iniciar la transmisión.", "verified_focus_changed"
        return "Discord confirmó que Pantalla 1 está en directo.", "verified"
    return "No pude confirmar si Discord puso Pantalla 1 en directo.", "unverified"


def _discord_microphone(current_window, muted, took_focus):
    from comtypes import COMError
    from pywinauto.uia_defines import NoPatternInterfaceError

    from core.voice_intent import normalize

    labels = {"silenciar", "mute", "activar sonido", "reactivar sonido", "activar microfono", "unmute",
              "dejar de silenciar", "quitar silencio", "reactivar microfono", "desactivar silencio"}

    def microphone():
        matches = [button for button in current_window().descendants(control_type="Button")
                   if normalize(button.window_text()) in labels and button.is_visible() and button.is_enabled()]
        return matches[0].iface_toggle if len(matches) == 1 else None

    desired = int(muted)
    control = _wait_for_control(microphone)
    if control is None:
        return "No encontré el control del micrófono de Discord.", "no_microphone"
    if took_focus() or autonomy.stopped():
        return "Zero canceló el cambio del micrófono.", "stopped"
    state = control.CurrentToggleState
    if state not in (0, 1):
        return "Discord no indicó el estado del micrófono.", "unverified"
    if state != desired:
        control.Toggle()

    def confirmed():
        try:
            button = microphone()
            return True if button is not None and button.CurrentToggleState == desired else None
        except (COMError, NoPatternInterfaceError):
            return None

    if _wait_for_control(confirmed):
        state = "silenciado" if muted else "activo"
        return f"Micrófono {state} en Discord.", "verified"
    return "No pude confirmar el estado del micrófono en Discord.", "unverified"


def _stop_discord_camera(current_window, took_focus):
    from comtypes import COMError
    from core.voice_intent import normalize

    on_labels = {"apagar la camara", "apagar camara", "desactivar camara", "desactivar la camara",
                 "detener video", "stop video", "turn off camera", "turn off video"}
    off_labels = {"encender la camara", "encender camara", "activar la camara", "turn on camera",
                  "turn on video", "start video"}

    def camera_button(labels):
        matches = [button for button in current_window().descendants(control_type="Button")
                   if normalize(button.window_text()) in labels and button.is_visible() and button.is_enabled()]
        return matches[0] if len(matches) == 1 else None

    button = camera_button(on_labels)
    if button is None or took_focus() or autonomy.stopped():
        return "Discord no mostró un control activo para apagar su cámara.", "camera_unreleased"
    try:
        button.iface_invoke.Invoke()
    except COMError:
        pass  # El control anterior puede quedar obsoleto al apagar la cámara.

    def camera_off():
        try:
            return camera_button(off_labels)
        except COMError:
            return None

    if _wait_for_control(camera_off) is not None:
        return "Discord confirmó que apagó su cámara.", "verified"
    return "Discord no confirmó que apagó su cámara.", "camera_unreleased"


def _leave_discord_in_window(current_window):
    """Pulsa «Desconectar» en el panel de voz y confirma que desaparece."""
    from comtypes import COMError
    from pywinauto.uia_defines import NoPatternInterfaceError

    from core.voice_intent import normalize

    def disconnect_button():
        try:
            matches = [
                button for button in current_window().descendants(control_type="Button")
                if normalize(button.window_text()).strip(" .") in _LEAVE_LABELS
                and button.is_visible() and button.is_enabled()
            ]
        except (COMError, NoPatternInterfaceError):
            return None
        return matches[0] if matches else None

    button = _wait_for_control(disconnect_button, timeout=2.0)
    if button is None:
        return "No estás en una llamada de Discord.", "not_connected"
    if autonomy.stopped():
        return "Zero canceló la salida de la llamada.", "stopped"
    try:
        button.iface_invoke.Invoke()
    except (COMError, NoPatternInterfaceError, AttributeError):
        return "No pude pulsar Desconectar en Discord.", "accessibility"

    def disconnected():
        try:
            return True if disconnect_button() is None else None
        except (COMError, NoPatternInterfaceError):
            return None

    if _wait_for_control(disconnected, timeout=4.0):
        return "Discord confirmó que saliste de la llamada.", "verified"
    return "No pude confirmar que salieras de la llamada.", "unverified"


def _leave_discord_call_in_window():
    import pythoncom
    import pywintypes
    import win32con
    import win32gui
    from comtypes import COMError
    from pywinauto import Desktop
    from pywinauto.uia_defines import NoPatternInterfaceError

    pythoncom.CoInitialize()
    handle = None
    restored = False
    try:
        if autonomy.stopped():
            return "Salir de la llamada se detuvo.", "stopped"
        window = _discord_window()
        if window is None:
            return "Discord de escritorio no está abierto.", "no_window"
        handle = window.handle
        if win32gui.IsIconic(handle):
            win32gui.ShowWindow(handle, win32con.SW_SHOWNOACTIVATE)
            restored = not win32gui.IsIconic(handle)
            if not restored:
                return "Discord sigue minimizado y no expone el panel de voz.", "minimized"
        desktop = Desktop(backend="uia")

        def current_window():
            return desktop.window(handle=handle).wrapper_object()

        return _leave_discord_in_window(current_window)
    except (OSError, RuntimeError, pywintypes.error, pythoncom.com_error, COMError, NoPatternInterfaceError) as exc:
        return f"No pude usar el panel de voz de Discord ({type(exc).__name__}).", "accessibility"
    finally:
        try:
            if restored and handle is not None and win32gui.IsWindow(handle) and (
                    win32gui.GetForegroundWindow() != handle):
                win32gui.ShowWindow(handle, win32con.SW_SHOWMINNOACTIVE)
        except pywintypes.error:
            pass
        finally:
            pythoncom.CoUninitialize()


def leave_discord_call():
    """Sale de la llamada por RPC y, si el vínculo no responde, por el panel de voz."""
    try:
        result = leave_linked_discord(_check_running)
    except (DiscordRPCError, OSError):
        result = None
    if result is not None and result[1] in {"verified", "not_connected"}:
        return result

    fallback = _leave_discord_call_in_window()
    autonomy.audit("DISCORD_LEAVE_FALLBACK", fallback[1])
    if result is None or result[1] == "not_linked" or fallback[1] == "verified":
        return fallback
    return result


def share_discord_screen(*, preview=False, stop=False, call_action=None):
    """Selecciona Pantalla 1 por accesibilidad y comprueba el estado de Go Live."""
    if not _SCREEN_SHARE_LOCK.acquire(blocking=False):
        return "Zero ya está atendiendo otra orden de Discord.", "busy"
    try:
        if call_action == "leave":
            return leave_discord_call()
        return _share_discord_screen(preview=preview, stop=stop, call_action=call_action)
    finally:
        _SCREEN_SHARE_LOCK.release()


def _share_discord_screen(*, preview, stop, call_action):
    import pythoncom
    import pywintypes
    import win32api
    import win32con
    import win32gui
    from comtypes import COMError
    from pywinauto import Desktop
    from pywinauto.uia_defines import NoPatternInterfaceError

    pythoncom.CoInitialize()

    handle = None
    restored = prevent_activation = False
    try:
        if autonomy.stopped():
            return "Compartir pantalla se detuvo.", "stopped"
        window = _discord_window()
        if window is None:
            return "Discord de escritorio no está abierto.", "no_window"
        handle = window.handle
        background = win32gui.GetForegroundWindow() != handle
        focus_changed = False

        def took_focus():
            nonlocal focus_changed
            focus_changed |= background and win32gui.GetForegroundWindow() == handle
            return focus_changed

        if background:
            flags = win32gui.GetWindowLong(handle, win32con.GWL_EXSTYLE)
            if not flags & win32con.WS_EX_NOACTIVATE:
                win32gui.SetWindowLong(handle, win32con.GWL_EXSTYLE, flags | win32con.WS_EX_NOACTIVATE)
                prevent_activation = True
        if win32gui.IsIconic(handle):
            win32gui.ShowWindow(handle, win32con.SW_SHOWNOACTIVATE)
            restored = not win32gui.IsIconic(handle)
            if not restored:
                return "Discord sigue minimizado y no expone el selector.", "minimized"
            win32gui.SetWindowPos(handle, win32con.HWND_BOTTOM, 0, 0, 0, 0,
                                  win32con.SWP_NOACTIVATE | win32con.SWP_NOSIZE | win32con.SWP_NOMOVE)
        desktop = Desktop(backend="uia")

        def current_window():
            return desktop.window(handle=handle).wrapper_object()

        if call_action in {"mute", "unmute"}:
            return _discord_microphone(current_window, call_action == "mute", took_focus)
        if call_action == "camera_off":
            return _stop_discord_camera(current_window, took_focus)
        return _share_screen_in_window(
            current_window, len(win32api.EnumDisplayMonitors()), background=background,
            took_focus=took_focus, preview=preview, stop=stop,
        )
    except (OSError, RuntimeError, pywintypes.error, pythoncom.com_error, COMError, NoPatternInterfaceError) as exc:
        return f"No pude usar el selector de Discord ({type(exc).__name__}).", "accessibility"
    finally:
        try:
            if handle is not None and win32gui.IsWindow(handle):
                if restored and win32gui.GetForegroundWindow() != handle:
                    win32gui.ShowWindow(handle, win32con.SW_SHOWMINNOACTIVE)
                if prevent_activation:
                    flags = win32gui.GetWindowLong(handle, win32con.GWL_EXSTYLE)
                    win32gui.SetWindowLong(handle, win32con.GWL_EXSTYLE, flags & ~win32con.WS_EX_NOACTIVATE)
        except pywintypes.error:
            pass
        finally:
            pythoncom.CoUninitialize()


def _read_visible_text(bounds):
    from PIL import ImageGrab

    with tempfile.TemporaryDirectory(prefix="zero-discord-") as directory:
        screenshot = Path(directory) / "window.png"
        ImageGrab.grab(bbox=bounds, all_screens=True).save(screenshot)
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(_OCR_SCRIPT),
             "-ImagePath", str(screenshot)],
            capture_output=True, encoding="utf-8", check=True, timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    return [line["words"] for line in json.loads(result.stdout)]


def _label(words) -> str:
    from core.voice_intent import normalize

    return normalize(" ".join(word["text"] for word in words)).strip(" .")


def _channel_position(lines, channel: str) -> tuple[int, int] | None:
    headings = [words[0] for words in lines if _label(words) in _VOICE_HEADINGS]
    if len(headings) != 1:
        return None
    heading = headings[0]
    candidates = []
    server_labels = [
        words[index]
        for words in lines
        for index in range(len(words) - 1)
        if _label(words[index:index + 2]) == _SERVER
        and (index + 2 == len(words) or words[index + 2]["x"] < words[index]["x"])
    ]
    for words in lines:
        if len(words) > 1 and words[0]["text"] in {"d)", "d))"} and words[0]["w"] <= 24:
            words = words[1:]
        word = words[0]
        if _label([word]) != channel:
            continue
        if len(words) > 1 and _label(words[1:]) != _SERVER:
            continue
        if not (heading["y"] < word["y"] and heading["x"] - 20 < word["x"] < heading["x"] + 100):
            continue
        if any(server["x"] > word["x"] + word["w"] + 40
               and abs(server["y"] - word["y"]) <= max(4, word["h"] / 2)
               for server in server_labels):
            candidates.append((round(word["x"] + word["w"] / 2), round(word["y"] + word["h"] / 2)))
    return candidates[0] if len(candidates) == 1 else None


def _sidebar_position(lines, channel: str, width: int):
    headings = [
        words[0] for words in lines if _label(words).removesuffix(" v") in {"canales de voz", "voice channels"}
        and words[0]["x"] < width * 0.20
    ]
    if len(headings) != 1:
        return None
    heading = headings[0]
    matches = []
    for words in lines:
        if _label(words) not in {channel, f"d {channel}"}:
            continue
        word = words[-1]
        if abs(word["x"] - heading["x"]) <= 70 and 0 < word["y"] - heading["y"] < 250:
            matches.append((round(word["x"] + word["w"] / 2), round(word["y"] + word["h"] / 2)))
    return matches[0] if len(matches) == 1 else None


def _voice_connection_visible(lines, channel, width, height):
    """Reconoce el panel inferior de conexión y su destino en la misma zona."""
    visible = []
    for words in lines:
        if not words:
            continue
        first = words[0]
        if first["x"] < width * 0.4 and first["y"] > height * 0.55:
            visible.append((_label(words), first["y"]))
    indicators = [y for label, y in visible if label in {
        "voz conectada", "conectado a voz", "conectada a voz", "voice connected",
    }]
    destinations = [y for label, y in visible if label in {
        f"{channel} los papus", f"{channel} / los papus",
    }]
    return any(0 <= destination - indicator <= 80 for indicator in indicators for destination in destinations)


def _connection_result(handle, channel):
    from core.discord_tas import physical_pixels

    try:
        with physical_pixels():
            bounds = _check_focus(handle)
            lines = _read_visible_text(bounds)
            _check_focus(handle, bounds)
            if _voice_connection_visible(lines, channel, bounds[2] - bounds[0], bounds[3] - bounds[1]):
                return f"Conectado a «{channel.title()}» en Los Papus.", "verified"
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        pass
    return f"Seleccioné «{channel.title()}» en Los Papus. Conexión sin verificar.", "unverified"


def _wait_for_connection(handle, channel):
    deadline = time.monotonic() + 5
    while True:
        _check_running()
        result = _connection_result(handle, channel)
        if result[1] == "verified" or time.monotonic() >= deadline:
            return result
        time.sleep(0.4)


def _check_running():
    if autonomy.stopped() or autonomy.budget_exceeded():
        raise RuntimeError("Se detuvo la rutina de Discord.")


def _check_focus(handle, bounds=None):
    _check_running()
    current_handle, _, current_bounds = foreground_window_state()
    if current_handle != handle:
        raise RuntimeError("Windows dejó otra ventana en primer plano.")
    if bounds is not None and current_bounds != bounds:
        raise RuntimeError("La ventana de Discord cambió de posición o tamaño.")
    return current_bounds


def _wait_for_discord_focus(handle, progress):
    import pywintypes
    import win32con
    import win32gui

    _check_running()
    if foreground_window_state()[0] == handle:
        return
    focus_window_handle(handle)
    time.sleep(0.15)
    if foreground_window_state()[0] == handle:
        _check_running()
        return

    _check_running()
    if progress is not None:
        progress("discord_focus")
    autonomy.audit("DISCORD_WAITING_FOR_FOCUS")
    try:
        win32gui.FlashWindowEx(handle, win32con.FLASHW_TRAY, 5, 0)
    except pywintypes.error:
        pass
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        _check_running()
        if foreground_window_state()[0] == handle:
            autonomy.audit("DISCORD_FOCUS_CONFIRMED")
            if progress is not None:
                progress("acting")
            return
        time.sleep(0.1)
    raise RuntimeError("No llegó el foco a Discord. Cambia a Discord con Alt+Tab y vuelve a intentarlo.")


def join_discord_voice(channel: str | None, *, progress=None) -> tuple[str, str]:
    if channel is None:
        return DISCORD_QUESTION, "blocked"
    if channel not in DISCORD_CHANNELS:
        return "Elige Juegos o Hablar en Los Papus.", "blocked"
    if autonomy.stopped():
        return "Se detuvo la rutina de Discord.", "blocked"

    try:
        linked_result = join_linked_discord(channel, _check_running)
    except RuntimeError as exc:
        autonomy.audit("DISCORD_RPC_BLOCKED", channel)
        return str(exc), "blocked"
    except OSError:
        autonomy.audit("DISCORD_RPC_BLOCKED", channel)
        return "No pude acceder a la autorización local de Discord.", "blocked"
    if linked_result is not None:
        autonomy.audit("DISCORD_RPC", f"{channel}: {linked_result[1]}")
        return linked_result

    try:
        import pyautogui
    except (ImportError, OSError):
        return "No pude iniciar el control de teclado y ratón para Discord.", "blocked"

    try:
        from tools.apps import open_application

        window = _discord_window()
        if window is None:
            open_application("discord")
            deadline = time.monotonic() + 10
            while window is None and time.monotonic() < deadline and not autonomy.stopped():
                time.sleep(0.3)
                window = _discord_window()
        if window is None:
            return "No encontré una ventana de la aplicación de Discord.", "blocked"

        _wait_for_discord_focus(window.handle, progress)
        _check_focus(window.handle)
        from core.discord_tas import TASPointChanged, load_points, physical_pixels, replay

        points = load_points()
        if "servidor" in points and channel in points:
            try:
                with physical_pixels():
                    bounds = _check_focus(window.handle)
                    replay(points, channel, window.handle, bounds)
            except TASPointChanged:
                autonomy.audit("DISCORD_TAS_FALLBACK", channel)
            else:
                autonomy.audit("DISCORD_TAS", channel)
                return _wait_for_connection(window.handle, channel)

        with physical_pixels():
            bounds = _check_focus(window.handle)
            if window.window_text().casefold().endswith("| los papus - discord"):
                row = _sidebar_position(_read_visible_text(bounds), channel, bounds[2] - bounds[0])
                _check_focus(window.handle, bounds)
                if row is not None:
                    x, y = bounds[0] + row[0], bounds[1] + row[1]
                    if window_at_point(x, y) == window.handle:
                        pyautogui.click(x, y)
                        autonomy.audit("DISCORD_SIDEBAR", channel)
                        return _wait_for_connection(window.handle, channel)
            for _ in range(3):
                _check_focus(window.handle, bounds)
                pyautogui.hotkey("ctrl", "k")
                time.sleep(0.8)
                _check_focus(window.handle, bounds)
                prompt = _read_visible_text(bounds)
                _check_focus(window.handle, bounds)
                if any(_label(words) in _SWITCHER_PROMPTS for words in prompt if words):
                    break
            else:
                return "No pude confirmar que se abriera el selector rápido de Discord.", "blocked"

            pyautogui.write(f"!{channel}", interval=0.05)
            time.sleep(0.8)
            _check_focus(window.handle, bounds)
            row = _channel_position(_read_visible_text(bounds), channel)
            _check_focus(window.handle, bounds)
            if row is None:
                time.sleep(0.25)
                _check_focus(window.handle, bounds)
                row = _channel_position(_read_visible_text(bounds), channel)
                _check_focus(window.handle, bounds)
            if row is None:
                pyautogui.press("esc")
                return f"No pude identificar «{channel.title()}» de Los Papus en el selector de voz.", "blocked"
            x, y = bounds[0] + row[0], bounds[1] + row[1]
            if window_at_point(x, y) != window.handle:
                return "Otra ventana está cubriendo el resultado de Discord.", "blocked"
            pyautogui.click(x, y)
            return _wait_for_connection(window.handle, channel)
    except pyautogui.FailSafeException:
        autonomy.audit("DISCORD_STOPPED", channel)
        return "Se detuvo el TAS de Discord con la parada de seguridad del ratón.", "stopped"
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        autonomy.audit("DISCORD_BLOCKED", f"{channel}: {exc}")
        return f"No pude ejecutar la rutina de Discord: {exc}", "blocked"


def join_discord_channel(destination) -> tuple[str, str]:
    """Entra en un canal de voz de cualquier servidor usando el vínculo RPC."""
    if autonomy.stopped():
        return "Se detuvo la rutina de Discord.", "blocked"
    try:
        linked = join_linked_channel(destination, _check_running)
    except RuntimeError as exc:
        autonomy.audit("DISCORD_RPC_BLOCKED", destination.label)
        return str(exc), "blocked"
    except OSError:
        autonomy.audit("DISCORD_RPC_BLOCKED", destination.label)
        return "No pude acceder a la autorización local de Discord.", "blocked"
    if linked is None:
        return "Vincula Discord en Configuración para unirte a canales de otros servidores.", "not_linked"
    autonomy.audit("DISCORD_RPC", f"{destination.channel} @ {destination.guild}: {linked[1]}")
    return linked
