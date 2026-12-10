"""Envía la pista escogida al canal general de Los Papus."""

import threading
import time

from core.discord_routine import _discord_window
from core.opera_routine import _controls, _name, _url, _wait
from core.voice_intent import normalize
from tools.windows_control import focus_window_handle


CHANNEL_PATH = "/channels/1304198582257057862/1304198583385329686"
_SEND_LOCK = threading.Lock()


def _channel(window):
    if _name(window) != "general los papus discord":
        return None
    for page in _controls(window, "Document"):
        address = _url(page)
        if address.hostname == "discord.com" and address.path == CHANNEL_PATH:
            return page
    return None


def _composer(page):
    if page is None:
        return None
    matches = [control for control in _controls(page, "Edit")
               if normalize(control.element_info.name) in {"mensaje general", "message general"}]
    return matches[0] if len(matches) == 1 else None


def _value(control):
    return control.iface_value.CurrentValue.replace("\ufeff", "").replace("\u200b", "").strip()


def _posted_ids(page, message):
    if page is None:
        return set()
    posted = set()
    for item in page.descendants(control_type="ListItem"):
        automation_id = item.element_info.automation_id or ""
        if automation_id.startswith("chat-messages-") and message in (item.element_info.name or ""):
            posted.add(automation_id)
    return posted


def _commit_editor():
    from pywinauto.keyboard import send_keys

    send_keys("{ENTER}", pause=0)


def send_song(song, *, focus_observed=None):
    from os import startfile

    import pythoncom
    import win32gui
    from pywinauto import Desktop
    from pywinauto.keyboard import KeyAction

    from core.discord_tas import physical_pixels

    message = f"m!play {song.url}"
    with _SEND_LOCK, physical_pixels():
        pythoncom.CoInitialize()
        previous = win32gui.GetForegroundWindow()
        hwnd = None
        focus_started = None

        def restore_focus():
            nonlocal focus_started
            if focus_started is None:
                return
            started, focus_started = focus_started, None
            if win32gui.IsWindow(previous) and win32gui.GetForegroundWindow() == hwnd:
                try:
                    focus_window_handle(previous)
                except RuntimeError:
                    pass
            if focus_observed is not None:
                focus_observed(time.monotonic() - started, win32gui.GetForegroundWindow() == previous)

        try:
            desktop = Desktop(backend="uia")
            native = _discord_window()
            if native is None:
                return "Abre Discord de escritorio en #general de Los Papus.", "error"
            hwnd = native.handle
            window = desktop.window(handle=hwnd).wrapper_object()

            def channel():
                return _channel(window)

            page = channel()
            if page is None:
                if previous != hwnd:
                    focus_started = time.monotonic()
                startfile(f"discord://-{CHANNEL_PATH}")
                page = _wait(channel, timeout=7)
            entry = _composer(page)
            if entry is None:
                return "No pude verificar el editor de #general de Los Papus.", "error"
            if _value(entry):
                return "#general de Los Papus ya tiene un borrador. Guárdalo o bórralo antes de pedir la canción.", "error"
            previous_posts = _posted_ids(page, message)
            if win32gui.GetForegroundWindow() != hwnd:
                if previous != hwnd and focus_started is None:
                    focus_started = time.monotonic()
                focus_window_handle(hwnd)
            entry.set_focus()
            if not _wait(entry.has_keyboard_focus, timeout=2):
                return "Discord no enfocó el editor de #general.", "error"
            if win32gui.GetForegroundWindow() != hwnd or channel() is None or _value(entry):
                return "Discord cambió de canal o de foco antes de escribir.", "error"
            for char in message:
                if win32gui.GetForegroundWindow() != hwnd:
                    return "Discord perdió el foco. El comando quedó sin enviar.", "error"
                KeyAction(char).run()

            def ready():
                if win32gui.GetForegroundWindow() != hwnd:
                    return None
                current = _composer(channel())
                if current is not None and current.has_keyboard_focus() and _value(current) == message:
                    return current
                return None

            if _wait(ready, timeout=2) is None or win32gui.GetForegroundWindow() != hwnd:
                return "No pude verificar el comando en #general. Quedó sin enviarse.", "error"
            _commit_editor()
            restore_focus()
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                if _posted_ids(channel(), message) - previous_posts:
                    return f"Discord publicó «{song.title}» en #general de Los Papus.", "verified"
                time.sleep(0.2)
            return "Envié el comando una vez. Discord no confirmó si se publicó.", "sent"
        finally:
            try:
                restore_focus()
            finally:
                pythoncom.CoUninitialize()
