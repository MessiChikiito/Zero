"""Presenta la supernova encima del monitor sin tomar foco ni interceptar clics."""

import ctypes
import os
import struct

import cv2
import numpy as np
from PIL import Image, ImageGrab, ImageOps

from core.supernova import IGNITION, MAX_SHAKE_PIXELS, SHAKE_DURATION, Supernova, shake_offset


class SupernovaOverlay:
    def __init__(self, parent, bounds):
        self.bounds = bounds
        left, top, right, bottom = bounds
        self.size = right - left, bottom - top
        # Capturar antes de mostrar la capa evita fotografiar el efecto y atascar el impacto.
        try:
            desktop = ImageGrab.grab(bbox=bounds, all_screens=True)
        except (OSError, RuntimeError):
            desktop = None
        self.fallback_reason = None
        self._high_resolution = False
        if os.name == "nt":
            try:
                from core.supernova_gl import GlassSupernova
                self._surface = GlassSupernova(bounds, desktop)
            except Exception as exc:
                self.fallback_reason = str(exc)
                self._surface = _SoftwareSupernova(parent, bounds, desktop)
            self._high_resolution = ctypes.windll.winmm.timeBeginPeriod(1) == 0
        else:
            self._surface = _SoftwareSupernova(parent, bounds, desktop)

    def draw(self, elapsed):
        self._surface.draw(elapsed)

    def close(self):
        try:
            self._surface.close()
        finally:
            if self._high_resolution:
                ctypes.windll.winmm.timeEndPeriod(1)
                self._high_resolution = False


class _SoftwareSupernova:
    def __init__(self, parent, bounds, desktop):
        left, top, right, bottom = bounds
        self.size = width, height = right - left, bottom - top
        self.scene = Supernova(self.size)
        self._desktop = None
        if desktop is not None:
            overscan = 2 * MAX_SHAKE_PIXELS
            self._desktop = ImageOps.fit(desktop, (width + overscan, height + overscan),
                                         Image.Resampling.BILINEAR)
        self._surface = _WindowsSurface(bounds) if os.name == "nt" else _TkSurface(parent, bounds)

    def draw(self, elapsed):
        frame = self.scene.render(elapsed)
        age = elapsed - IGNITION
        if 0 <= age < SHAKE_DURATION and self._desktop is not None:
            dx, dy = shake_offset(elapsed, self.size)
            width, height = self.size
            left, top = MAX_SHAKE_PIXELS - dx, MAX_SHAKE_PIXELS - dy
            shaken = self._desktop.crop((left, top, left + width, top + height)).convert("RGBA")
            shaken.putalpha(round(255 * min(1, (1 - age / SHAKE_DURATION) * 2.6)))
            light = Image.fromarray(cv2.resize(np.asarray(frame), self.size, interpolation=cv2.INTER_LINEAR))
            shaken.alpha_composite(light)
            frame = shaken
        elif age >= SHAKE_DURATION:
            self._desktop = None
        self._surface.draw(frame)

    def close(self):
        self._desktop = None
        self._surface.close()


class _WindowsSurface:
    def __init__(self, bounds):
        import win32con
        import win32gui

        left, top, right, bottom = bounds
        self.origin = left, top
        self.size = width, height = right - left, bottom - top
        self.handle = self._dc = self._bitmap = self._previous = 0
        self._visible = False
        try:
            flags = (win32con.WS_EX_LAYERED | win32con.WS_EX_TRANSPARENT | win32con.WS_EX_NOACTIVATE
                     | win32con.WS_EX_TOPMOST | win32con.WS_EX_TOOLWINDOW)
            self.handle = win32gui.CreateWindowEx(flags, "Static", "", win32con.WS_POPUP,
                                                   left, top, width, height, 0, 0, 0, None)
            self._dc = win32gui.CreateCompatibleDC(0)
            # BITMAPINFOHEADER de 32 bits, con filas de arriba abajo y alfa premultiplicado.
            header = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
            self._bits = ctypes.c_void_p()
            create_bitmap = ctypes.WinDLL("gdi32", use_last_error=True).CreateDIBSection
            create_bitmap.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                                      ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.c_ulong)
            create_bitmap.restype = ctypes.c_void_p
            self._bitmap = create_bitmap(self._dc, header, 0, ctypes.byref(self._bits), None, 0)
            if not self._bitmap:
                raise ctypes.WinError(ctypes.get_last_error())
            self._previous = win32gui.SelectObject(self._dc, self._bitmap)
        except Exception:
            self.close()
            raise

    def draw(self, frame):
        import win32con
        import win32gui

        pixels = np.asarray(frame.convert("RGBa"))
        if frame.size != self.size:
            pixels = cv2.resize(pixels, self.size, interpolation=cv2.INTER_LINEAR)
        bitmap = cv2.cvtColor(pixels, cv2.COLOR_RGBA2BGRA)
        ctypes.memmove(self._bits, bitmap.ctypes.data, bitmap.nbytes)
        win32gui.UpdateLayeredWindow(self.handle, 0, self.origin, self.size, self._dc, (0, 0), 0,
                                     (win32con.AC_SRC_OVER, 0, 255, win32con.AC_SRC_ALPHA), win32con.ULW_ALPHA)
        if not self._visible:
            win32gui.ShowWindow(self.handle, win32con.SW_SHOWNOACTIVATE)
            self._visible = True

    def close(self):
        import win32gui

        if self.handle:
            win32gui.DestroyWindow(self.handle)
            self.handle = 0
        if self._previous:
            win32gui.SelectObject(self._dc, self._previous)
        if self._bitmap:
            win32gui.DeleteObject(self._bitmap)
            self._bitmap = 0
        if self._dc:
            win32gui.DeleteDC(self._dc)
            self._dc = self._previous = 0


class _TkSurface:
    def __init__(self, parent, bounds):
        import tkinter as tk
        from PIL import ImageTk

        left, top, right, bottom = bounds
        width, height = right - left, bottom - top
        self.window = tk.Toplevel(parent)
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.geometry(f"{width}x{height}{left:+d}{top:+d}")
        self.size = width, height
        self.photo = ImageTk.PhotoImage("RGBA", size=self.size, master=self.window)
        tk.Label(self.window, image=self.photo, bg="#100b24", bd=0, highlightthickness=0).pack()

    def draw(self, frame):
        self.photo.paste(frame.resize(self.size, Image.Resampling.BILINEAR))

    def close(self):
        if self.window.winfo_exists():
            self.window.destroy()
