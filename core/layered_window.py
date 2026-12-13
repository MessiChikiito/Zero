"""Ventanas con alfa por píxel para fundidos suaves (UpdateLayeredWindow).

Tk solo permite una transparencia uniforme por ventana, así que los bordes de la
tarjeta se cortan. Con una ventana *layered* se puede pintar un degradado que
pasa de opaco a transparente píxel a píxel, que es lo que hace Windows en sus
propios paneles flotantes.
"""

from __future__ import annotations

import ctypes
import tkinter as tk
from ctypes import wintypes

import win32con
import win32gui
from PIL import Image, ImageChops

_ULW_ALPHA = 0x00000002
_AC_SRC_OVER = 0x00
_AC_SRC_ALPHA = 0x01
_WS_EX_LAYERED = 0x00080000
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_NOACTIVATE = 0x08000000
_WS_EX_TRANSPARENT = 0x00000020
_SWP_NOMOVE = 0x0002
_SWP_NOSIZE = 0x0001
_SWP_NOACTIVATE = 0x0010
_HWND_TOPMOST = -1
_SW_HIDE = 0
_SW_SHOWNOACTIVATE = 4


class _BlendFunction(ctypes.Structure):
    _fields_ = (("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte))


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = (("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD))


class _BitmapInfo(ctypes.Structure):
    _fields_ = (("bmiHeader", _BitmapInfoHeader), ("bmiColors", wintypes.DWORD * 3))


def premultiplied(image):
    """Píxeles BGRA premultiplicados, como espera UpdateLayeredWindow."""
    rgba = image.convert("RGBA")
    red, green, blue, alpha = rgba.split()
    red = ImageChops.multiply(red, alpha)
    green = ImageChops.multiply(green, alpha)
    blue = ImageChops.multiply(blue, alpha)
    return Image.merge("RGBA", (blue, green, red, alpha)).tobytes()


class LayeredImage:
    """Ventana sin marco, siempre encima, que muestra una imagen con alfa real."""

    def __init__(self, master, x, y, width, height):
        self.width, self.height = int(width), int(height)
        self._closed = False
        self.failed = False
        self.window = tk.Toplevel(master)
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        # Se crea fuera de la pantalla: Tk pinta un fondo gris hasta el primer
        # UpdateLayeredWindow, y una ventana oculta no acepta esa llamada.
        self.window.geometry(f"{self.width}x{self.height}+{-self.width - 400}+{-self.height - 400}")
        self.window.update_idletasks()
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        self._user32.GetDC.argtypes = (wintypes.HWND,)
        self._user32.GetDC.restype = wintypes.HDC
        self._user32.ReleaseDC.argtypes = (wintypes.HWND, wintypes.HDC)
        self._user32.ReleaseDC.restype = ctypes.c_int
        self._user32.UpdateLayeredWindow.argtypes = (
            wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
            ctypes.POINTER(wintypes.SIZE), wintypes.HDC, ctypes.POINTER(wintypes.POINT),
            wintypes.DWORD, ctypes.POINTER(_BlendFunction), wintypes.DWORD,
        )
        self._user32.UpdateLayeredWindow.restype = wintypes.BOOL
        self._user32.SetWindowPos.argtypes = (
            wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, wintypes.UINT,
        )
        self._user32.SetWindowPos.restype = wintypes.BOOL
        self._user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
        self._gdi32.CreateCompatibleDC.argtypes = (wintypes.HDC,)
        self._gdi32.CreateCompatibleDC.restype = wintypes.HDC
        self._gdi32.CreateDIBSection.argtypes = (
            wintypes.HDC, ctypes.POINTER(_BitmapInfo), wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
        )
        self._gdi32.CreateDIBSection.restype = wintypes.HBITMAP
        self._gdi32.SelectObject.argtypes = (wintypes.HDC, wintypes.HGDIOBJ)
        self._gdi32.SelectObject.restype = wintypes.HGDIOBJ
        self._gdi32.DeleteObject.argtypes = (wintypes.HGDIOBJ,)
        self._gdi32.DeleteDC.argtypes = (wintypes.HDC,)
        self.hwnd = win32gui.GetAncestor(self.window.winfo_id(), win32con.GA_ROOT)
        if not self.hwnd:
            raise OSError("No pude obtener la ventana del fundido.")
        ex_style = win32gui.GetWindowLong(self.hwnd, win32con.GWL_EXSTYLE)
        # TRANSPARENT: los clics atraviesan el fundido hasta la barra de tareas.
        win32gui.SetWindowLong(
            self.hwnd, win32con.GWL_EXSTYLE,
            ex_style | _WS_EX_LAYERED | _WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE
            | _WS_EX_TRANSPARENT,
        )
        self._screen = self._user32.GetDC(None)
        self._memory = self._gdi32.CreateCompatibleDC(self._screen)
        info = _BitmapInfo()
        info.bmiHeader.biSize = ctypes.sizeof(_BitmapInfoHeader)
        info.bmiHeader.biWidth = self.width
        info.bmiHeader.biHeight = -self.height
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0
        self._bits = ctypes.c_void_p()
        self._bitmap = self._gdi32.CreateDIBSection(
            self._memory, ctypes.byref(info), 0, ctypes.byref(self._bits), None, 0,
        )
        if not self._bitmap:
            raise OSError("No pude crear el búfer del fundido.")
        self._gdi32.SelectObject(self._memory, self._bitmap)
        self._size = self.width * self.height * 4
        self._blend = _BlendFunction(_AC_SRC_OVER, 0, 255, _AC_SRC_ALPHA)
        self._point = wintypes.POINT(int(x), int(y))
        self._area = wintypes.SIZE(self.width, self.height)
        self._origin = wintypes.POINT(0, 0)
        self._position = None

    def update(self, image, x=None, y=None):
        if self._closed:
            return
        if image.size != (self.width, self.height):
            image = image.resize((self.width, self.height), Image.Resampling.BILINEAR)
        self.update_raw(premultiplied(image), x, y)

    def update_raw(self, raw, x=None, y=None):
        """Pinta píxeles BGRA ya premultiplicados (evita reprocesar el hueco)."""
        if self._closed or len(raw) != self._size:
            return
        ctypes.memmove(self._bits, raw, self._size)
        if x is not None and y is not None and (int(x), int(y)) != self._position:
            self._position = (int(x), int(y))
            self._point = wintypes.POINT(*self._position)
            self.window.geometry(f"+{self._position[0]}+{self._position[1]}")
        painted = self._user32.UpdateLayeredWindow(
            self.hwnd, self._screen, ctypes.byref(self._point), ctypes.byref(self._area),
            self._memory, ctypes.byref(self._origin), 0, ctypes.byref(self._blend), _ULW_ALPHA,
        )
        if not painted:
            # Sin contenido válido la ventana mostraría un bloque gris opaco.
            self.failed = True
            self.hide()

    def raise_above(self):
        if self._closed:
            return
        self._user32.SetWindowPos(self.hwnd, _HWND_TOPMOST, 0, 0, 0, 0,
                                  _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE)

    def hide(self):
        if self._closed:
            return
        self._user32.ShowWindow(self.hwnd, _SW_HIDE)

    def show(self):
        if self._closed:
            return
        self._user32.ShowWindow(self.hwnd, _SW_SHOWNOACTIVATE)
        self.raise_above()

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self._gdi32.DeleteObject(self._bitmap)
            self._gdi32.DeleteDC(self._memory)
            self._user32.ReleaseDC(None, self._screen)
        except OSError:
            pass
        try:
            self.window.destroy()
        except tk.TclError:
            pass
