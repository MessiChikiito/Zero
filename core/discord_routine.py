"""Secuencia fija de teclado y ratón para la aplicación de Discord."""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
from pathlib import Path, PureWindowsPath

from core.discord_rpc import join_linked_discord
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
