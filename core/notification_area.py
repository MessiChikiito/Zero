"""Icono y menú de Zero en el área de notificación de Windows."""

from functools import partial
from pathlib import Path

import win32api
import win32con
import win32gui


WINDOW_CLASS = "ZeroNotificationArea"
ICON_ID = 1
CALLBACK = win32con.WM_APP + 1
NOTIFYICON_VERSION_4 = 4
NIF_SHOWTIP = 0x80
NIN_SELECT = win32con.WM_USER
NIN_KEYSELECT = NIN_SELECT + 1


class NotificationArea:
    def __init__(self, root, actions, log, dispatch):
        self.root = root
        self.actions = actions
        self.log = log
        self.dispatch = dispatch
        self.instance = win32api.GetModuleHandle(None)
        self.taskbar_created = win32gui.RegisterWindowMessage("TaskbarCreated")
        self.present = False
        self.modern = False
        self.retry = None
        self.hwnd = self.icon = 0

        window_class = win32gui.WNDCLASS()
        window_class.hInstance = self.instance
        window_class.lpszClassName = WINDOW_CLASS
        window_class.lpfnWndProc = self._window_message
        atom = win32gui.RegisterClass(window_class)
        try:
            self.hwnd = win32gui.CreateWindowEx(
                win32con.WS_EX_TOOLWINDOW, atom, "Zero", win32con.WS_POPUP,
                0, 0, 0, 0, 0, 0, self.instance, None,
            )
            self.icon = win32gui.LoadImage(
                0, str(Path(__file__).with_name("zero.ico")), win32con.IMAGE_ICON, 0, 0,
                win32con.LR_LOADFROMFILE | win32con.LR_DEFAULTSIZE,
            )
            self._add_icon()
        except Exception:
            self.close()
            raise

    def _add_icon(self):
        if self.retry is not None:
            self.root.after_cancel(self.retry)
            self.retry = None
        flags = win32gui.NIF_MESSAGE | win32gui.NIF_ICON | win32gui.NIF_TIP | NIF_SHOWTIP
        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_ADD, (self.hwnd, ICON_ID, flags, CALLBACK, self.icon, "Zero"))
        except win32gui.error:
            # Al iniciar sesión, Explorer puede tardar en crear el área de notificación.
            self.retry = self.root.after(2000, self._add_icon)
            return
        self.present = True
        try:
            data = (self.hwnd, ICON_ID, 0, 0, None, "", "", NOTIFYICON_VERSION_4)
            win32gui.Shell_NotifyIcon(win32gui.NIM_SETVERSION, data)
        except win32gui.error:
            self.modern = False
        else:
            self.modern = True
        self.log("icono de Zero en el área de notificación activo")

    def _window_message(self, hwnd, message, wparam, lparam):
        # Tk's message pump can reenter this Win32 callback. Leave Tcl calls to
        # the overlay's event loop after Windows returns from the callback.
        if message == self.taskbar_created:
            self.present = False
            self.dispatch(self._add_icon)
            return 0
        if message == CALLBACK:
            event = lparam & 0xFFFF
            select = (NIN_SELECT, NIN_KEYSELECT, win32con.WM_LBUTTONUP) if self.modern else (win32con.WM_LBUTTONUP,)
            context = win32con.WM_CONTEXTMENU if self.modern else win32con.WM_RBUTTONUP
            if event in select:
                self.dispatch(self.actions[0][1])
            elif event == context:
                if self.modern:
                    # Con la versión 4, Windows entrega la posición del icono en wParam.
                    x, y = ((part ^ 0x8000) - 0x8000 for part in (wparam & 0xFFFF, (wparam >> 16) & 0xFFFF))
                else:
                    x, y = win32gui.GetCursorPos()
                self.dispatch(partial(self._show_menu, x, y))
            return 0
        return win32gui.DefWindowProc(hwnd, message, wparam, lparam)

    def _show_menu(self, x, y):
        menu = win32gui.CreatePopupMenu()
        try:
            for command, (label, _) in enumerate(self.actions, start=1):
                if command == len(self.actions):
                    win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
                win32gui.AppendMenu(menu, win32con.MF_STRING, command, label)
            win32gui.SetMenuDefaultItem(menu, 1, False)
            win32gui.SetForegroundWindow(self.hwnd)
            flags = win32con.TPM_RETURNCMD | win32con.TPM_NONOTIFY | win32con.TPM_RIGHTBUTTON
            command = win32gui.TrackPopupMenu(menu, flags, x, y, 0, self.hwnd, None)
        except win32gui.error as exc:
            self.log(f"Menú del área de notificación de Zero: {exc}")
        else:
            if command:
                self.dispatch(self.actions[command - 1][1])
        finally:
            win32gui.PostMessage(self.hwnd, win32con.WM_NULL, 0, 0)
            win32gui.DestroyMenu(menu)

    def close(self):
        if self.retry is not None:
            self.root.after_cancel(self.retry)
            self.retry = None
        if self.present:
            try:
                win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (self.hwnd, ICON_ID))
            except win32gui.error:
                pass
            self.present = False
        if self.hwnd:
            win32gui.DestroyWindow(self.hwnd)
            self.hwnd = 0
        if self.icon:
            win32gui.DestroyIcon(self.icon)
            self.icon = 0
        win32gui.UnregisterClass(WINDOW_CLASS, self.instance)
