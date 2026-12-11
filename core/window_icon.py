"""Icono de Zero para la barra de tareas, el navegador y las ventanas Tk."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path


ICON_PATH = Path(__file__).with_name("zero.ico")
# Mismo identificador en todos los procesos de Zero: la barra de tareas los
# agrupa como la misma aplicación en lugar de mostrar el icono de Python.
APP_ID = "Zero.Desktop.Assistant"
_icon = None
_form_icon = None


def register_app_user_model_id(app_id=APP_ID, display_name="Zero") -> None:
    """Registra el identificador para que la barra de tareas use el icono de Zero."""
    if os.name != "nt" or not ICON_PATH.exists():
        return
    try:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{app_id}") as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, display_name)
            winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(ICON_PATH))
    except OSError:
        pass


def set_app_user_model_id(app_id=APP_ID) -> None:
    if os.name != "nt":
        return
    try:
        shell32 = ctypes.windll.shell32
        shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = (ctypes.c_wchar_p,)
        shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
        shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass
    register_app_user_model_id(app_id)


def apply_tk_icon(window, *, default=True) -> None:
    """Win32 no admite iconphoto en Tk; el .ico también alimenta la barra de tareas."""
    if not ICON_PATH.exists():
        return
    try:
        window.iconbitmap(str(ICON_PATH))
        if default:
            window.iconbitmap(default=str(ICON_PATH))
    except Exception:
        pass


def apply_form_icon(form) -> None:
    """Form.Icon se reaplica si WinForms recrea el handle por los estilos de ventana."""
    global _form_icon
    if not ICON_PATH.exists():
        return
    try:
        from System.Drawing import Icon

        if _form_icon is None:
            _form_icon = Icon(str(ICON_PATH))
        form.Icon = _form_icon
    except Exception:
        try:
            apply_window_icon(form.Handle.ToInt64())
        except Exception:
            pass


def apply_window_icon(hwnd) -> None:
    """WM_SETICON es seguro desde cualquier hilo, también en WebView2."""
    global _icon
    if os.name != "nt" or not ICON_PATH.exists():
        return
    try:
        import win32con
        import win32gui

        hwnd = int(hwnd)
        if not hwnd:
            return
        if _icon is None:
            _icon = win32gui.LoadImage(
                0, str(ICON_PATH), win32con.IMAGE_ICON, 0, 0,
                win32con.LR_LOADFROMFILE | win32con.LR_DEFAULTSIZE,
            )
        if not _icon:
            return
        for kind in (win32con.ICON_BIG, win32con.ICON_SMALL, 2):
            win32gui.SendMessage(hwnd, win32con.WM_SETICON, kind, _icon)
    except Exception:
        pass
