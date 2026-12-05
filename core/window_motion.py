"""Transiciones de ventana con duración fija y cadencia del monitor."""

from __future__ import annotations

import ctypes
import math
import os
import time
import tkinter as tk


def smootherstep(progress: float) -> float:
    """Acelera y frena sin saltos de velocidad al inicio y al final."""
    progress = min(1.0, max(0.0, progress))
    return progress ** 3 * (progress * (progress * 6 - 15) + 10)


def display_refresh_rate(window) -> int:
    if os.name == "nt":
        import pywintypes
        import win32api
        import win32con
        import win32gui

        try:
            hwnd = win32gui.GetAncestor(window.winfo_id(), win32con.GA_ROOT)
            monitor = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
            device = win32api.GetMonitorInfo(monitor)["Device"]
            rate = win32api.EnumDisplaySettings(device, win32con.ENUM_CURRENT_SETTINGS).DisplayFrequency
            if rate > 1:
                return rate
        except (pywintypes.error, OSError):
            pass
    return 60


def animate_frames(window, duration_ms, paint, *, motion=True, on_done=None):
    """Dibuja con el reloj real. Los cuadros que llegan tarde no se acumulan."""
    if not motion or duration_ms <= 0:
        paint(1.0)
        if on_done is not None:
            on_done()
        return lambda: None

    period = 1 / display_refresh_rate(window)
    duration = duration_ms / 1000
    timer = ctypes.windll.winmm if os.name == "nt" else None
    high_resolution = timer is not None and timer.timeBeginPeriod(1) == 0
    started = time.perf_counter()
    job = None
    destroyed = None
    finished = False

    def release():
        nonlocal finished
        if not finished:
            finished = True
            if high_resolution:
                timer.timeEndPeriod(1)
            if destroyed is not None:
                try:
                    window.unbind("<Destroy>", destroyed)
                except tk.TclError:
                    pass

    def step(first=False):
        nonlocal job
        job = None
        if finished:
            return
        elapsed = 0 if first else time.perf_counter() - started
        try:
            paint(smootherstep(elapsed / duration))
            if elapsed >= duration:
                release()
                if on_done is not None:
                    on_done()
                return
            spent = time.perf_counter() - started
            next_frame = min(duration, (math.floor(spent / period) + 1) * period)
            job = window.after(max(1, math.ceil((next_frame - spent) * 1000)), step)
        except tk.TclError:
            release()
        except Exception:
            release()
            raise

    def cancel():
        nonlocal job
        release()
        if job is not None:
            try:
                window.after_cancel(job)
            except tk.TclError:
                pass
            job = None

    def on_destroy(event):
        if event.widget is window:
            cancel()

    destroyed = window.bind("<Destroy>", on_destroy, add="+")
    step(first=True)
    return cancel


def chat_window_painter(window):
    """Mueve la ventana sin solicitar un nuevo layout de Tk en cada cuadro."""
    if os.name == "nt" and window.overrideredirect():
        import pywintypes
        import win32con
        import win32gui

        hwnd = win32gui.GetAncestor(window.winfo_id(), win32con.GA_ROOT)
        flags = (win32con.SWP_NOACTIVATE | win32con.SWP_NOZORDER | win32con.SWP_NOSIZE
                 | win32con.SWP_NOSENDCHANGING)
    else:
        hwnd = None
    last_position = last_alpha = None

    def paint(x, y, alpha):
        nonlocal hwnd, last_position, last_alpha
        position = (round(x), y)
        opacity = round(alpha * 255)
        if hwnd:
            try:
                if last_position != position:
                    win32gui.SetWindowPos(hwnd, 0, *position, 0, 0, flags)
                if last_alpha != opacity:
                    win32gui.SetLayeredWindowAttributes(hwnd, 0, opacity, win32con.LWA_ALPHA)
                last_position, last_alpha = position, opacity
                return
            except pywintypes.error:
                last_position = last_alpha = None
                hwnd = None
        if last_position != position:
            window.geometry(f"+{position[0]}+{position[1]}")
        if last_alpha != opacity:
            window.attributes("-alpha", alpha)
        last_position, last_alpha = position, opacity

    return paint
