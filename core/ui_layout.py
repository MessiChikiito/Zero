"""Escala de la interfaz y encaje de las ventanas en el área útil del monitor."""



from __future__ import annotations



import ctypes

import os

from ctypes import wintypes



_PER_MONITOR_V2 = -4
_SPI_GETWORKAREA = 0x0030
_MONITOR_DEFAULTTONEAREST = 2
_DPI_EFFECTIVE = 0
_GA_ROOT = 2
_LOGPIXELSX = 88
_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_APPWINDOW = 0x00040000


def mark_tool_window(window):
    """Saca una ventana flotante de la barra de tareas y de Alt+Tab.

    Los overlays de Zero (barra del reproductor, PiP, cuadro de voz, selectores)
    son parte del escritorio: no deben dejar un botón en la barra de tareas.
    """
    try:
        window.attributes("-toolwindow", True)
        return True
    except Exception:
        pass
    try:
        import win32gui

        handle = win32gui.GetAncestor(window.winfo_id(), _GA_ROOT)
        if not handle:
            return False
        estilo = win32gui.GetWindowLong(handle, _GWL_EXSTYLE)
        nuevo = (estilo | _WS_EX_TOOLWINDOW) & ~_WS_EX_APPWINDOW
        if nuevo != estilo:
            win32gui.SetWindowLong(handle, _GWL_EXSTYLE, nuevo)
            win32gui.SetWindowPos(handle, 0, 0, 0, 0, 0,
                                  0x0002 | 0x0001 | 0x0004 | 0x0010 | 0x0020)
        return True
    except Exception:
        return False





class MONITORINFO(ctypes.Structure):

    _fields_ = (

        ("cbSize", wintypes.DWORD),

        ("rcMonitor", wintypes.RECT),

        ("rcWork", wintypes.RECT),

        ("dwFlags", wintypes.DWORD),

    )





_aware = None





def dpi_awareness() -> int:

    """0 = sin DPI awareness, 1 = sistema, 2 = por monitor."""

    if os.name != "nt":

        return 0

    try:

        value = ctypes.c_int()

        if ctypes.windll.shcore.GetProcessDpiAwareness(None, ctypes.byref(value)) == 0:

            return value.value

    except (AttributeError, OSError):

        pass

    return 0





def enable_dpi_awareness() -> bool:

    """Declara el proceso aware por monitor (texto nítido, tamaño estable)."""

    global _aware

    if _aware is not None:

        return _aware

    if os.name != "nt":

        _aware = False

        return False

    _aware = dpi_awareness() != 0

    if _aware:

        return True

    try:

        user32 = ctypes.windll.user32

        set_context = getattr(user32, "SetProcessDpiAwarenessContext", None)

        if set_context is not None:

            _aware = bool(set_context(ctypes.c_void_p(_PER_MONITOR_V2)))

        if not _aware:

            try:

                _aware = ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0

            except (AttributeError, OSError):

                _aware = bool(user32.SetProcessDPIAware())

    except (AttributeError, OSError):

        _aware = False

    return _aware





def _root_handle(window):

    try:

        handle = ctypes.windll.user32.GetAncestor(ctypes.c_void_p(window.winfo_id()), _GA_ROOT)

    except (AttributeError, OSError, TypeError):

        return 0

    return int(handle or 0)





def system_scale(window=None) -> float:

    """Factor del monitor: 1.0 al 100 %, 1.5 al 150 %."""

    if os.name != "nt":

        return 1.0

    dpi = 0

    try:

        user32 = ctypes.windll.user32

        if window is not None:

            getter = getattr(user32, "GetDpiForWindow", None)

            handle = _root_handle(window)

            if getter is not None and handle:

                dpi = int(getter(ctypes.c_void_p(handle)))

        if not dpi:

            getter = getattr(user32, "GetDpiForSystem", None)

            if getter is not None:

                dpi = int(getter())

        if not dpi:

            device = user32.GetDC(0)

            try:

                dpi = int(ctypes.windll.gdi32.GetDeviceCaps(device, _LOGPIXELSX))

            finally:

                user32.ReleaseDC(0, device)

    except (AttributeError, OSError, TypeError):

        dpi = 0

    return dpi / 96 if dpi > 0 else 1.0





def ui_factor(window=None) -> float:

    from core.app_settings import ui_scale



    return system_scale(window) * ui_scale() / 100





def scale(value, window=None) -> int:

    return round(value * ui_factor(window))





def apply_tk_scaling(root) -> float:

    """Ajusta la escala de Tk a la del monitor para que las fuentes crezcan igual."""

    factor = ui_factor(root)

    try:

        root.tk.call("tk", "scaling", factor * 96 / 72)

    except Exception:

        pass

    return factor





def work_area(window=None) -> tuple[int, int, int, int]:
    """Área útil (sin barra de tareas) del monitor donde está la ventana."""

    if os.name == "nt":

        try:

            user32 = ctypes.windll.user32

            handle = _root_handle(window) if window is not None else 0

            if handle:

                monitor = user32.MonitorFromWindow(ctypes.c_void_p(handle), _MONITOR_DEFAULTTONEAREST)

                info = MONITORINFO()

                info.cbSize = ctypes.sizeof(MONITORINFO)

                if monitor and user32.GetMonitorInfoW(ctypes.c_void_p(monitor), ctypes.byref(info)):

                    work = info.rcWork

                    return work.left, work.top, work.right, work.bottom

            rect = wintypes.RECT()

            if user32.SystemParametersInfoW(_SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):

                return rect.left, rect.top, rect.right, rect.bottom

        except (AttributeError, OSError):

            pass

    if window is not None:

        return 0, 0, window.winfo_screenwidth(), window.winfo_screenheight()

    return 0, 0, 1920, 1080





def monitor_rects() -> list[dict]:
    """Rectángulos de todos los monitores, el principal primero."""
    if os.name != "nt":
        return [{"rect": (0, 0, 1920, 1080), "work": (0, 0, 1920, 1040), "primary": True}]
    found: list[dict] = []
    try:
        user32 = ctypes.windll.user32

        def callback(handle, _dc, _rect, _data):
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if user32.GetMonitorInfoW(ctypes.c_void_p(handle), ctypes.byref(info)):
                monitor = info.rcMonitor
                work = info.rcWork
                found.append({
                    "rect": (monitor.left, monitor.top, monitor.right, monitor.bottom),
                    "work": (work.left, work.top, work.right, work.bottom),
                    "primary": bool(info.dwFlags & 1),
                })
            return True

        proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                       ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
        user32.EnumDisplayMonitors(None, None, proc_type(callback), 0)
    except (AttributeError, OSError):
        return [{"rect": (0, 0, 1920, 1080), "work": (0, 0, 1920, 1040), "primary": True}]
    if not found:
        return [{"rect": (0, 0, 1920, 1080), "work": (0, 0, 1920, 1040), "primary": True}]
    found.sort(key=lambda item: (not item["primary"], item["rect"][0], item["rect"][1]))
    return found


def monitor_dpi(index=0) -> int:
    """DPI efectivo de un monitor (96 = 100 %); 96 por defecto si no se sabe."""
    if os.name != "nt":
        return 96
    try:
        rects = monitor_rects()
        info = rects[index] if 0 <= index < len(rects) else rects[0]
        left, top, right, bottom = info["rect"]
        user32 = ctypes.windll.user32
        user32.MonitorFromPoint.argtypes = (wintypes.POINT, wintypes.DWORD)
        user32.MonitorFromPoint.restype = wintypes.HMONITOR
        handle = user32.MonitorFromPoint(
            wintypes.POINT((left + right) // 2, (top + bottom) // 2), _MONITOR_DEFAULTTONEAREST)
        if handle:
            dpi = ctypes.c_uint()
            dpi_y = ctypes.c_uint()
            getter = ctypes.windll.shcore.GetDpiForMonitor
            getter.argtypes = (wintypes.HMONITOR, ctypes.c_int,
                               ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint))
            getter.restype = ctypes.c_long
            if (getter(handle, _DPI_EFFECTIVE, ctypes.byref(dpi),
                       ctypes.byref(dpi_y)) == 0) and dpi.value >= 48:
                return int(dpi.value)
    except (AttributeError, OSError, TypeError):
        pass
    return 96


def monitor_geometry(window=None) -> tuple[int, int, int, int]:
    """Rectángulo completo del monitor donde está la ventana."""
    if os.name == "nt":
        try:
            user32 = ctypes.windll.user32
            handle = _root_handle(window) if window is not None else 0
            if handle:
                monitor = user32.MonitorFromWindow(ctypes.c_void_p(handle), _MONITOR_DEFAULTTONEAREST)
                info = MONITORINFO()
                info.cbSize = ctypes.sizeof(MONITORINFO)
                if monitor and user32.GetMonitorInfoW(ctypes.c_void_p(monitor), ctypes.byref(info)):
                    rect = info.rcMonitor
                    return rect.left, rect.top, rect.right, rect.bottom
        except (AttributeError, OSError):
            pass
    return 0, 0, *work_area(window)[2:]


def anchor_position(anchor, width, height, area, margin, offset=(0, 0)):

    left, top, right, bottom = area

    dx, dy = offset

    if anchor == "top-left":

        return left + margin + dx, top + margin + dy

    if anchor == "top-right":

        return right - width - margin + dx, top + margin + dy

    if anchor == "bottom-left":

        return left + margin + dx, bottom - height - margin + dy

    if anchor == "bottom-right":

        return right - width - margin + dx, bottom - height - margin + dy

    return left + (right - left - width) // 2 + dx, top + (bottom - top - height) // 2 + dy





def clamp_rect(width, height, x, y, area, margin=0):

    left, top, right, bottom = area

    width = min(width, max(1, right - left - 2 * margin))

    height = min(height, max(1, bottom - top - 2 * margin))

    x = min(max(x, left + margin), right - width - margin)

    y = min(max(y, top + margin), bottom - height - margin)

    return width, height, x, y





def fit(window, width, height, *, anchor="center", margin=24,

        min_width=None, min_height=None, offset=(0, 0)):

    """Aplica tamaño y posición que siempre caben en el área útil."""

    factor = ui_factor(window)

    area = work_area(window)

    wanted_w = round(width * factor)

    wanted_h = round(height * factor)

    x, y = anchor_position(anchor, wanted_w, wanted_h, area, margin, offset)

    final_w, final_h, x, y = clamp_rect(wanted_w, wanted_h, x, y, area, margin)

    window.geometry(f"{final_w}x{final_h}+{x}+{y}")

    if min_width is not None or min_height is not None:

        window.minsize(

            min(round((min_width or width) * factor), final_w),

            min(round((min_height or height) * factor), final_h),

        )

    return final_w, final_h





def place(window, width, height, x, y, *, margin=0, min_width=None, min_height=None):

    """Coloca una ventana en coordenadas concretas, siempre dentro del monitor."""

    factor = ui_factor(window)

    area = work_area(window)

    final_w, final_h, x, y = clamp_rect(

        round(width * factor), round(height * factor), round(x), round(y), area, margin,

    )

    window.geometry(f"{final_w}x{final_h}+{x}+{y}")

    if min_width is not None or min_height is not None:

        window.minsize(

            min(round((min_width or width) * factor), final_w),

            min(round((min_height or height) * factor), final_h),

        )

    return final_w, final_h





class Debouncer:

    """Agrupa ráfagas de eventos (resize, rueda) en una sola llamada."""



    def __init__(self, widget, delay_ms, callback):

        self.widget = widget

        self.delay = delay_ms

        self.callback = callback

        self._job = None

        try:
            widget.bind("<Destroy>", self._destroyed, add="+")
        except Exception:
            pass


    def _destroyed(self, event):
        if event.widget is self.widget:
            self.cancel()

    def schedule(self, *args, **kwargs):

        self.cancel()

        try:
            self._job = self.widget.after(self.delay, lambda: self._run(args, kwargs))
        except Exception:
            self._job = None


    def _run(self, args, kwargs):

        self._job = None

        self.callback(*args, **kwargs)



    def cancel(self):

        if self._job is not None:

            try:

                self.widget.after_cancel(self._job)

            except Exception:

                pass

            self._job = None

def window_dpi(window=None) -> int:
    """DPI efectivo del monitor de la ventana (96 = 100 %)."""
    if os.name != "nt":
        return 96
    try:
        user32 = ctypes.windll.user32
        handle = _root_handle(window) if window is not None else 0
        getter = getattr(user32, "GetDpiForWindow", None)
        if handle and getter is not None:
            dpi = int(getter(ctypes.c_void_p(handle)))
            if dpi > 0:
                return dpi
    except (AttributeError, OSError, TypeError):
        pass
    return round(system_scale(window) * 96)


def on_battery() -> bool:
    """True si el equipo portátil no está conectado a la corriente."""
    if os.name != "nt":
        return False
    try:
        import ctypes

        class PowerStatus(ctypes.Structure):
            _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                        ("BatteryLifePercent", ctypes.c_ubyte), ("Reserved1", ctypes.c_ubyte),
                        ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]

        status = PowerStatus()
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
            return False
        return status.ACLineStatus == 0 and status.BatteryFlag not in (128, 255)
    except Exception:
        return False


def watch_dpi(window, callback, interval_ms=800, slow_interval_ms=None, should_slow=None):
    """Avisa cuando la ventana pasa a un monitor con otro DPI.

    Con `should_slow` (por ejemplo, overlay oculto o portátil con batería) se
    revisa menos a menudo para no gastar CPU en reposo.
    """
    state = {"dpi": window_dpi(window), "job": None, "cancelled": False}

    def next_interval():
        if slow_interval_ms is None or should_slow is None:
            return interval_ms
        try:
            return slow_interval_ms if should_slow() else interval_ms
        except Exception:
            return interval_ms

    def check():
        state["job"] = None
        if state["cancelled"]:
            return
        current = window_dpi(window)
        if current and current != state["dpi"]:
            ratio = current / state["dpi"]
            state["dpi"] = current
            apply_tk_scaling(window)
            try:
                callback(ratio)
            except Exception:
                pass
        if not state["cancelled"]:
            try:
                state["job"] = window.after(next_interval(), check)
            except Exception:
                state["job"] = None

    def cancel():
        state["cancelled"] = True
        if state["job"] is not None:
            try:
                window.after_cancel(state["job"])
            except Exception:
                pass
            state["job"] = None

    try:
        window.bind("<Destroy>", lambda event: cancel() if event.widget is window else None, add="+")
        state["job"] = window.after(interval_ms, check)
    except Exception:
        pass
    return cancel


def place_pixels(window, width, height, x, y, *, margin=0, min_width=None, min_height=None):
    """Coloca la ventana con tamaños ya en píxeles, dentro del monitor."""
    area = work_area(window)
    final_w, final_h, x, y = clamp_rect(int(width), int(height), int(x), int(y), area, margin)
    window.geometry(f"{final_w}x{final_h}+{x}+{y}")
    if min_width is not None or min_height is not None:
        window.minsize(min(int(min_width), final_w), min(int(min_height), final_h))
    return final_w, final_h


def resize_window_by(window, ratio, *, margin=12):
    """Escala el tama?o actual de la ventana al nuevo DPI sin salirse del monitor."""
    try:
        width = round(window.winfo_width() * ratio)
        height = round(window.winfo_height() * ratio)
        x, y = window.winfo_x(), window.winfo_y()
    except Exception:
        return None
    return place_pixels(window, width, height, x, y, margin=margin)


def rescale_widget_fonts(root, scaling):
    """Rehace las fuentes en puntos de una ventana con la escala nueva.

    Guarda el tamaño original en puntos de cada widget para que repetir la
    operación al cambiar varias veces de monitor no acumule escalado.
    """
    from tkinter import font as tkfont

    pending = [root]
    while pending:
        widget = pending.pop()
        try:
            pending.extend(widget.winfo_children())
        except Exception:
            pass
        try:
            spec = widget.cget("font")
        except Exception:
            continue
        if not spec:
            continue
        try:
            actual = tkfont.Font(root=widget, font=spec).actual()
        except Exception:
            continue
        points = widget.__dict__.get("_zero_font_points")
        if points is None:
            points = actual.get("size")
            if not isinstance(points, int) or points <= 0:
                # Ya está en píxeles (o no se puede leer): no se vuelve a escalar.
                continue
            widget._zero_font_points = points
        try:
            widget.configure(font=tkfont.Font(
                root=widget, family=actual["family"], size=-max(6, round(points * scaling)),
                weight=actual["weight"], slant=actual["slant"],
                underline=actual["underline"], overstrike=actual["overstrike"],
            ))
        except Exception:
            continue
