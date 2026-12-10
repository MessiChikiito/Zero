"""Cambia el estado de presencia de los clientes de escritorio."""

import os
import re
import threading
import time
from pathlib import Path

from core.voice_intent import normalize
from tools import autonomy

_LOCK = threading.Lock()
_PROFILE_LABELS = {"administrar perfil y estado", "manage profile and status"}
_STATUS_PREFIXES = ("tu estado:", "your status:")


def _discord_presence(steam_invisible):
    import pyautogui
    import pythoncom
    import win32con
    import win32gui
    from pywinauto import Desktop
    from pywinauto.uia_defines import NoPatternInterfaceError

    from core.discord_routine import _discord_window, _wait_for_control
    from core.discord_tas import physical_pixels
    from tools.windows_control import focus_window_handle, window_at_point

    pythoncom.CoInitialize()
    try:
        window = _discord_window()
        if window is None:
            raise RuntimeError("abre Discord de escritorio e inicia sesión")
        handle = window.handle
        previous = win32gui.GetForegroundWindow()
        minimized = win32gui.IsIconic(handle)
        focus_window_handle(handle)
        desktop = Desktop(backend="uia")

        def find(kind, predicate, *, visible=True):
            controls = desktop.window(handle=handle).wrapper_object().descendants(control_type=kind)
            found = [control for control in controls if predicate(control)
                     and control.is_enabled() and (not visible or control.is_visible())]
            return found[0] if len(found) == 1 else None

        def click(control):
            if autonomy.stopped() or win32gui.GetForegroundWindow() != handle:
                raise RuntimeError("Discord perdió el foco o se detuvo la orden")
            try:
                control.invoke()
            except NoPatternInterfaceError:
                bounds = control.rectangle()
                point = bounds.mid_point()
                if bounds.width() <= 0 or bounds.height() <= 0 or window_at_point(point.x, point.y) != handle:
                    raise RuntimeError("otra ventana cubre el control de Discord") from None
                control.click_input()

        def profile():
            # Chromium a veces marca este botón lateral como fuera de pantalla pese a conservar su rectángulo.
            return find("Button", lambda control: normalize(control.window_text()) in _PROFILE_LABELS, visible=False)

        def status():
            return find("Button", lambda control: control.window_text().casefold().startswith(_STATUS_PREFIXES))

        def open_profile():
            button = status()
            if button is None:
                profile_button = _wait_for_control(profile)
                if profile_button is not None:
                    click(profile_button)
                    button = _wait_for_control(status)
            if button is None:
                raise RuntimeError("no encontré el menú de estado del perfil")
            return button

        def matches_status(button, labels):
            value = normalize(button.window_text().partition(":")[2])
            return any(value == label or value.startswith(label + " ") for label in labels)

        try:
            with physical_pixels():
                button = open_profile()
                discord_invisible = matches_status(button, {"invisible"})
                invisible = not (steam_invisible and discord_invisible)
                state = "invisible" if invisible else "online"
                labels = {"invisible"} if invisible else {"en linea", "online"}
                if matches_status(button, labels):
                    return invisible
                def select():
                    return find("MenuItem", lambda control: (
                        control.element_info.automation_id == f"set-status-submenu-{state}"))

                option = select()
                if option is None:
                    click(button)
                    option = _wait_for_control(select)
                if option is None:
                    raise RuntimeError("no encontré el estado pedido en Discord")
                click(option)

                def updated_or_closed():
                    current = status()
                    if current is None:
                        return "closed"
                    return "updated" if matches_status(current, labels) else None

                observed = _wait_for_control(updated_or_closed)
                if observed == "closed":
                    open_profile()
                    observed = _wait_for_control(updated_or_closed)
                if observed != "updated":
                    raise RuntimeError("Discord no mostró el estado pedido después del cambio")
                return invisible
        finally:
            if win32gui.GetForegroundWindow() == handle:
                try:
                    with physical_pixels():
                        for _ in range(2):
                            if win32gui.GetForegroundWindow() != handle or status() is None:
                                break
                            pyautogui.press("esc")
                except (RuntimeError, pyautogui.FailSafeException):
                    pass
                finally:
                    if minimized:
                        win32gui.ShowWindow(handle, win32con.SW_MINIMIZE)
                    if previous and previous != handle and win32gui.IsWindow(previous):
                        try:
                            focus_window_handle(previous)
                        except RuntimeError:
                            pass
    finally:
        pythoncom.CoUninitialize()


def _steam_profile():
    import psutil
    import winreg

    if not any((process.info["name"] or "").casefold() == "steam.exe"
               for process in psutil.process_iter(["name"])):
        raise RuntimeError("abre Steam e inicia sesión")
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as steam:
            root = Path(winreg.QueryValueEx(steam, "SteamPath")[0])
            with winreg.OpenKey(steam, "ActiveProcess") as active:
                account = winreg.QueryValueEx(active, "ActiveUser")[0]
        if not account:
            raise RuntimeError("inicia sesión en Steam")
        return root / "userdata" / str(account) / "config" / "localconfig.vdf", account
    except OSError as exc:
        raise RuntimeError("no pude identificar tu cuenta activa en Steam") from exc


def _steam_status(profile):
    prefs, account = profile
    pattern = rf'^\s*"FriendStoreLocalPrefs_{account}"\s+"[^\r\n]*?\\"ePersonaState\\"\s*:\s*(\d+)'
    try:
        match = re.search(pattern, prefs.read_text(encoding="utf-8", errors="replace"), re.M)
    except OSError:
        return None
    return int(match[1]) if match else None


def _set_steam_presence(profile, invisible):
    state = "invisible" if invisible else "online"
    os.startfile(f"steam://friends/status/{state}")
    expected = 7 if invisible else 1
    deadline = time.monotonic() + 4
    while not autonomy.stopped():
        if _steam_status(profile) == expected:
            return True
        if time.monotonic() >= deadline:
            break
        time.sleep(0.2)
    return False


def toggle_presence():
    if not _LOCK.acquire(blocking=False):
        return "Ya hay un cambio de estado en curso.", "blocked"
    try:
        steam_error = discord_error = None
        steam_profile = None
        invisible = True
        try:
            steam_profile = _steam_profile()
        except RuntimeError as exc:
            steam_error = str(exc)
        try:
            invisible = _discord_presence(steam_profile is not None and _steam_status(steam_profile) == 7)
        except RuntimeError as exc:
            discord_error = str(exc)
        except Exception as exc:
            discord_error = f"error al cambiar el estado ({type(exc).__name__})"

        state = "Invisible" if invisible else "En línea"
        discord = f"Discord: {discord_error}." if discord_error else f"Discord: {state} confirmado."
        verified = False
        if steam_profile is not None:
            try:
                verified = _set_steam_presence(steam_profile, invisible)
            except OSError as exc:
                steam_error = f"error al solicitar el estado ({type(exc).__name__})"
        if steam_error:
            steam = f"Steam: {steam_error}."
        elif verified:
            steam = f"Steam: {state} confirmado."
        else:
            steam = f"Steam: solicité {state}, pendiente de verificación."
        status = "blocked" if discord_error or steam_error else "verified" if verified else "sent"
        return f"{discord}\n{steam}", status
    finally:
        _LOCK.release()
