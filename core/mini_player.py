"""Reproductor compacto de Zero: barra sobre la barra de tareas y ventana PiP.

La barra se funde con la barra de tareas mediante un degradado hacia el color
real medido en pantalla, se pinta con los colores de la carátula y puede
reaccionar al volumen de la música. La PiP es la tarjeta flotante con la barra
de progreso y el resto de controles.
"""

from __future__ import annotations

import ctypes
import json
import os
import queue
import threading
import time
import tkinter as tk
from ctypes import wintypes
from io import BytesIO
from tkinter import font as tkfont

import httpx
from PIL import Image, ImageTk

from core import album_backdrop, app_settings, layered_window, ui_layout, ui_theme
from core.window_state import remember

STRIP_HEIGHT = 48
STRIP_WIDTH = 620
PIP_WIDTH, PIP_HEIGHT = 360, 122
POLL_MS = 700
GUARD_MS = 16
ALPHA_MS = 140
IDLE_MS = 16
# Tope de fotogramas por bucle: más sería memoria (cada uno ocupa su copia de Tk).
FRAME_CAP = 140
MARQUEE_MS = 90
MARQUEE_HOLD = 6
_EVENT_SYSTEM_FOREGROUND = 0x0003
_EVENT_SYSTEM_LAST = 0x0017
_WINEVENT_OUTOFCONTEXT = 0x0000
_WINEVENT_SKIPOWNPROCESS = 0x0002
FEATHER_WIDTH = 96
FEATHER_ALPHA_STEP = 0.02
# Juegos de símbolos del reproductor: cada uno con su familia, tamaño y color.
ICON_FAMILIES = ("Segoe Fluent Icons", "Segoe MDL2 Assets")
GLYPH_VOLUME = "\uE767"
GLYPH_MUTE = "\uE74F"
GLYPH_VOLUME_STEPS = ((0.34, "\uE993"), (0.67, "\uE994"), (1.01, "\uE995"))
_FLUENT_GLYPHS = {
    "prev": "\uE892", "play": "\uE768", "pause": "\uE769", "next": "\uE893",
    "shuffle": "\uE8B1", "heart": "\uEB51", "heart_on": "\uE00B", "copy": "\uE8C8",
    "open": "\uE8A7", "close": "\uE711", "gallery": "\uE790", "volume": GLYPH_VOLUME,
}
_SYMBOL_GLYPHS = {
    "prev": "\u23ee", "play": "\u25b6", "pause": "\u23f8", "next": "\u23ed",
    "shuffle": "\u21c4", "heart": "\u2661", "heart_on": "\u2665", "copy": "\u29c9",
    "open": "\u2922", "close": "\u2715", "gallery": "\u2726", "volume": GLYPH_VOLUME,
}
# Cyberpunk: bloques y chevrones gruesos, en cian de neón, tipo terminal.
_CYBER_GLYPHS = {
    "prev": "\u25c0\u25c0", "play": "\u25b6", "pause": "\u275a\u275a",
    "next": "\u25b6\u25b6", "shuffle": "\u2928", "heart": "\u25c7", "heart_on": "\u25c6",
    "copy": "\u29c9", "open": "\u2922", "close": "\u2715", "gallery": "\u25a6",
    "volume": GLYPH_VOLUME,
}
_VOLUME_BARS = ("\u25af\u25af\u25af", "\u25ae\u25af\u25af", "\u25ae\u25ae\u25af",
                "\u25ae\u25ae\u25ae")
ICON_THEMES = {
    "fluent": {"label": "Fluent (Windows)", "size": 12, "step": 27, "colour": None,
               "glyphs": _FLUENT_GLYPHS, "volume": "steps", "bold": False},
    "cyber": {"label": "Cyberpunk", "size": 11, "step": 31, "colour": "#6ff3ff",
              "glyphs": _CYBER_GLYPHS, "volume": "bars", "bold": True},
    "clasico": {"label": "Clásico", "size": 11, "step": 27, "colour": None,
                "glyphs": _SYMBOL_GLYPHS, "volume": "steps", "bold": False},
}
ICON_THEME_KEYS = tuple(ICON_THEMES)
# Color que Tk vuelve transparente para redondear las esquinas de la ventanita.
TRANSPARENT_KEY = "#010203"


def icon_family(root):
    """Familia tipográfica con los iconos de Windows, con respaldo."""
    try:
        families = set(tkfont.families(root))
    except tk.TclError:
        return "Segoe UI Symbol"
    for family in ICON_FAMILIES:
        if family in families:
            return family
    return "Segoe UI Symbol"


def theme_family(theme, root):
    """Familia del juego pedido: los de Windows si existen, si no los de símbolos."""
    info = ICON_THEMES.get(theme, ICON_THEMES["fluent"])
    if info["glyphs"] is _FLUENT_GLYPHS:
        return icon_family(root)
    return "Segoe UI Symbol"


def glyphs_for(theme="fluent", root=None):
    """Juego de iconos del tema; en Fluent cae a símbolos si no hay fuente."""
    info = ICON_THEMES.get(theme, ICON_THEMES["fluent"])
    if info["glyphs"] is _FLUENT_GLYPHS and root is not None:
        if icon_family(root) not in ICON_FAMILIES:
            return dict(_SYMBOL_GLYPHS)
    return dict(info["glyphs"])


def volume_glyph(level, theme="fluent"):
    """Icono de volumen según el nivel (o barras, en el juego cyberpunk)."""
    theme = theme if theme in ICON_THEMES else "fluent"
    if ICON_THEMES[theme]["volume"] == "bars":
        if level is None:
            return _VOLUME_BARS[2]
        if level <= 0.001:
            return _VOLUME_BARS[0]
        if level < 0.34:
            return _VOLUME_BARS[1]
        if level < 0.67:
            return _VOLUME_BARS[2]
        return _VOLUME_BARS[3]
    if level is None:
        return GLYPH_VOLUME
    if level <= 0.001:
        return GLYPH_MUTE
    for limit, glyph in GLYPH_VOLUME_STEPS:
        if level < limit:
            return glyph
    return GLYPH_VOLUME


def brighter(colour, factor=1.7, extra=10):
    """Aclara un color hex: el deslizador tiene que despegarse del fondo."""
    text = str(colour or "").lstrip("#")
    if len(text) != 6:
        return colour
    try:
        rgb = tuple(int(text[index:index + 2], 16) for index in (0, 2, 4))
    except ValueError:
        return colour
    return "#%02x%02x%02x" % tuple(min(255, round(channel * factor + extra))
                                   for channel in rgb)
# Varias barras (una por monitor) comparten la misma consulta al navegador.
_STATE_LOCK = threading.Lock()
_STATE_CACHE = {"at": 0.0, "reply": None}


def _shared_state():
    """Consulta el estado una sola vez por ciclo, lo compartan las barras que haya."""
    with _STATE_LOCK:
        age = time.monotonic() - _STATE_CACHE["at"]
        if _STATE_CACHE["reply"] is not None and age < POLL_MS / 1000.0:
            return _STATE_CACHE["reply"]
        from core.zero_browser import zero_browser

        try:
            reply = zero_browser.request("now")
        except Exception:
            reply = ("No pude consultar el navegador.", "error")
        _STATE_CACHE["at"] = time.monotonic()
        _STATE_CACHE["reply"] = reply
        return reply
# Ventanas del escritorio que nunca cuentan como «app a pantalla completa».
_SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                  "Windows.UI.Core.CoreWindow", "MultitaskingViewFrame", "TaskListThumbnailWnd",
                  "XamlExplorerHostIslandWindow", "TopLevelWindowForOverrideredirect"}
# Procesos del propio Windows: aunque su ventana cubra la pantalla, no son una app.
_SHELL_PROCESSES = {"explorer.exe", "startmenuexperiencehost.exe", "searchhost.exe",
                    "shellexperiencehost.exe", "textinputhost.exe", "applicationframehost.exe",
                    "lockapp.exe", "sihost.exe", "dwm.exe"}
_DWMWA_CLOAKED = 14
_MONITOR_DEFAULTTONEAREST = 2
_GA_ROOT = 2
_PATTERN_LABELS = {
    "particulas": "Partículas", "burbujas": "Burbujas", "estrellas": "Estrellas",
    "constelacion": "Constelación", "meteoros": "Meteoros", "orbitas": "Órbitas",
    "confeti": "Confeti", "bokeh": "Bokeh", "malla": "Malla", "tunel_luz": "Túnel de luz",
    "anillos": "Anillos", "olas_2d": "Olas 2D", "cuadros": "Cuadros",
    "torbellino": "Torbellino", "lluvia": "Lluvia", "ondas_sonoras": "Ondas sonoras",
    "rejilla": "Rejilla", "chispas_viajeras": "Chispas viajeras", "petalos": "Pétalos",
    "hexagonos": "Hexágonos", "plasma": "Plasma", "destellos": "Destellos",
    "cintas": "Cintas", "rayos": "Rayos", "cubos": "Cubos", "espectro": "Espectro",
    "tunel_cuadros": "Túnel de cuadros", "nodos": "Nodos",
    "aurora": "Aurora", "onda": "Onda", "barrido": "Barrido", "pulso": "Pulso",
    "diagonal": "Diagonal", "latido": "Latido", "marea": "Marea", "cometa": "Cometa",
    "destello": "Destello", "espiral": "Espiral", "rebote": "Rebote", "olas": "Olas",
    "chispas": "Chispas", "neon": "Neón", "cortina": "Cortina", "tunel": "Túnel",
    "vapor": "Vapor", "pendulo": "Péndulo", "cascada": "Cascada", "giro": "Giro",
    "eco": "Eco", "velo": "Velo", "parpadeo": "Parpadeo", "serpiente": "Serpiente",
    "orbita": "Órbita", "fijo": "Fijo",
}
_PATTERN_GROUPS = (
    ("Partículas", ("particulas", "burbujas", "estrellas", "bokeh", "lluvia", "meteoros",
                    "petalos", "torbellino", "constelacion")),
    ("Formas", ("orbitas", "confeti", "cuadros", "malla", "tunel_luz", "anillos", "olas_2d",
                "hexagonos", "cubos", "tunel_cuadros")),
    ("Ondas", ("plasma", "cintas", "nodos", "ondas_sonoras", "rejilla", "espectro")),
    ("Brillos", ("chispas_viajeras", "destellos", "rayos", "barrido", "cometa", "destello",
                 "chispas", "eco", "orbita", "serpiente")),
    ("Suaves", ("aurora", "onda", "marea", "olas", "vapor", "velo")),
    ("Pulsos", ("pulso", "latido", "neon", "parpadeo", "giro")),
    ("Formas clásicas", ("diagonal", "cortina", "tunel", "rebote", "espiral", "pendulo",
                         "cascada")),
    ("Quieto", ("fijo",)),
)

_WINEVENTPROC = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND,
                                   wintypes.LONG, wintypes.LONG, wintypes.DWORD,
                                   wintypes.DWORD)
try:
    _USER32 = ctypes.WinDLL("user32", use_last_error=True)
    _USER32.SetWinEventHook.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.HINSTANCE,
                                       _WINEVENTPROC, wintypes.DWORD, wintypes.DWORD,
                                       wintypes.DWORD)
    _USER32.SetWinEventHook.restype = wintypes.HANDLE
    _USER32.UnhookWinEvent.argtypes = (wintypes.HANDLE,)
    _USER32.UnhookWinEvent.restype = wintypes.BOOL
except OSError:
    _USER32 = None


def _raise_handle(handle):
    """Pone una ventana por delante sin moverla ni robar el foco."""
    if not handle:
        return
    try:
        import win32con
        import win32gui

        win32gui.SetWindowPos(handle, win32con.HWND_TOPMOST, 0, 0, 0, 0,
                              win32con.SWP_NOMOVE | win32con.SWP_NOSIZE
                              | win32con.SWP_NOACTIVATE)
    except Exception:
        pass


def clock(seconds):
    total = max(0, int(seconds or 0))
    return f"{total // 60}:{total % 60:02d}"


def seek_seconds(fraction, duration):
    if not duration:
        return 0
    return max(0.0, min(float(duration), float(fraction) * float(duration)))


def window_handle(widget):
    try:
        import win32gui

        return win32gui.GetAncestor(widget.winfo_id(), _GA_ROOT)
    except Exception:
        return 0


def mark_tool_window(window):
    """Saca la ventana de la barra de tareas y de Alt+Tab: es parte del escritorio."""
    return ui_layout.mark_tool_window(window)


_PROCESS_NAMES = {}


def _process_name(handle):
    """Nombre del ejecutable dueño de una ventana, para distinguir el escritorio."""
    cached = _PROCESS_NAMES.get(handle)
    if cached is not None:
        return cached
    try:
        import psutil
        import win32process

        _, pid = win32process.GetWindowThreadProcessId(handle)
        name = psutil.Process(pid).name().casefold()
    except Exception:
        name = ""
    if len(_PROCESS_NAMES) > 32:
        _PROCESS_NAMES.clear()
    _PROCESS_NAMES[handle] = name
    return name


def _shell_fullscreen():
    """Windows informa si hay un juego o una presentación a pantalla completa."""
    if os.name != "nt":
        return False
    try:
        import ctypes

        state = ctypes.c_int()
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
            return False
        # 3 = juego D3D a pantalla completa, 4 = modo presentación.
        # 2 (ocupado) también salta con menús del sistema: se decide por geometría.
        return state.value in (3, 4)
    except (AttributeError, OSError):
        return False


def foreground_is_fullscreen(own=()):
    """True si la app en primer plano ocupa todo su monitor (juego, vídeo…)."""
    if os.name != "nt":
        return False
    if _shell_fullscreen():
        return True
    import ctypes
    from ctypes import wintypes

    from core.ui_layout import MONITORINFO

    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    handle = user32.GetForegroundWindow()
    if not handle or handle in own:
        return False
    try:
        import win32gui

        if not win32gui.IsWindowVisible(handle) or win32gui.IsIconic(handle):
            return False
        if win32gui.GetClassName(handle) in _SHELL_CLASSES:
            return False
        style = win32gui.GetWindowLong(handle, -20)  # GWL_EXSTYLE
        if style & 0x00000080:  # WS_EX_TOOLWINDOW
            return False
    except Exception:
        return False
    process = _process_name(handle)
    if process in _SHELL_PROCESSES or process in {"pythonw.exe", "python.exe"}:
        return False
    cloaked = ctypes.c_int()
    try:
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(
                handle, _DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0 and cloaked.value:
            return False
    except (AttributeError, OSError):
        pass
    rect = wintypes.RECT()
    if not user32.GetWindowRect(handle, ctypes.byref(rect)):
        return False
    monitor = user32.MonitorFromWindow(handle, _MONITOR_DEFAULTTONEAREST)
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if not monitor or not user32.GetMonitorInfoW(ctypes.c_void_p(monitor), ctypes.byref(info)):
        return False
    view = info.rcMonitor
    return (rect.left <= view.left and rect.top <= view.top
            and rect.right >= view.right and rect.bottom >= view.bottom)


class _AudioLevel:
    """Pico de la salida multimedia, suavizado, en un hilo propio."""

    def __init__(self):
        self.value = 0.0
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="zero-mini-level")
        self._thread.start()

    def stop(self):
        self._stop.set()
        self.value = 0.0
        self._thread = None

    def _run(self):
        try:
            import comtypes

            comtypes.CoInitialize()
        except Exception:
            pass
        meter = None
        while not self._stop.is_set():
            sample = 0.0
            try:
                meter = meter or self._meter()
                if meter is not None:
                    sample = float(meter.GetPeakValue())
            except Exception:
                meter = None
            self.value = 0.55 * self.value + 0.45 * sample
            self._stop.wait(0.08)

    @staticmethod
    def _meter():
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, EDataFlow, ERole, IAudioMeterInformation

        enumerator = AudioUtilities.GetDeviceEnumerator()
        endpoint = enumerator.GetDefaultAudioEndpoint(EDataFlow.eRender.value, ERole.eMultimedia.value)
        return endpoint.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None).QueryInterface(
            IAudioMeterInformation)


class MiniPlayer:
    """Barra integrada en la barra de tareas con una PiP de controles."""

    def __init__(self, root, on_close=None, *, monitor=0, with_pip=True):
        self.root = root
        self._root = root
        self._on_close = on_close
        self._monitor = max(0, int(monitor))
        self._pip_enabled = bool(with_pip)
        self._busy = False
        self._seeking = None
        self._state = {}
        self._status = ""
        self._status_job = None
        self._cover_url = ""
        self._cover_image = None
        self._photo = None
        self._photo_pip = None
        self._frames = []
        self._edge_frames = []
        self._wings = None
        self._wings_shown = False
        self._wings_failed = False
        self._index = 0
        self._phase = 0.0
        self._fingerprint = None
        self._frame_job = None
        self._static_edges = False
        self._job = None
        self._topmost_job = None
        self._foreground_hook = None
        self._hook_callback = None
        self._hook_failed = False
        self._guard_handles = []
        self._alpha_stamp = 0.0
        self._marquees = {"title": {}, "artist": {}}
        self._marquee_job = None
        self._title_y, self._artist_y = 14, 32
        self._palette = [(32, 62, 66), (17, 24, 24)]
        self._volume = None
        self._volume_dragging = False
        self._glass_photo = None
        self._inbox = queue.Queue()
        self._icon_theme = app_settings.mini_player_icons()
        self._apply_icon_theme(self._icon_theme)
        self._strip_shown = False
        self._alpha = 1.0
        self._opacity_percent = app_settings.mini_player_opacity()
        self._pattern = app_settings.mini_player_pattern(self._monitor)
        self._fps_setting = app_settings.mini_player_fps()
        self._speed = app_settings.mini_player_speed()
        self._width_setting = app_settings.mini_player_width(self._monitor)
        self._reactive = app_settings.mini_player_reactive()
        self._gain = app_settings.mini_player_audio_gain()
        self._level = _AudioLevel()
        self._edge = (32, 32, 32)
        self._fps = self._target_fps()
        self._factor = ui_layout.ui_factor(root)
        self._measure()
        self.strip = tk.Toplevel(root)
        self.pip = tk.Toplevel(root)
        for window in (self.strip, self.pip):
            window.withdraw()
            window.overrideredirect(True)
            window.attributes("-topmost", True)
            window.configure(bg=ui_theme.PANEL)
            # Sin botón en la barra de tareas ni en Alt+Tab: son parte del escritorio.
            mark_tool_window(window)
        self._build_strip()
        self._build_pip()
        self._build_strip_volume()
        self._place_strip()
        self._place_pip()
        remember(self.pip, "mini_pip")
        self._apply_opacity(self._opacity_percent)
        self._paint_static_backdrop()
        if self._reactive:
            self._level.start()
        self.strip.deiconify()
        self.strip.attributes("-topmost", True)
        self._strip_shown = True
        self._set_feathers_visible(True)
        threading.Thread(target=self._sample_taskbar, daemon=True, name="zero-mini-bar").start()
        self._tick()
        self._start_topmost()

    # ------------------------------------------------------------ geometry ---
    def px(self, value):
        return max(1, round(value * self._factor))

    def s(self, value):
        return max(1, round(value * self._bar_height / 48))

    def _measure(self):
        rects = ui_layout.monitor_rects()
        index = self._monitor if 0 <= self._monitor < len(rects) else 0
        area = rects[index]["work"]
        full = rects[index]["rect"]
        screen_width = full[2]
        screen_bottom = full[3]
        taskbar = max(0, screen_bottom - area[3])
        self._bar_height = taskbar or round(STRIP_HEIGHT * self._factor)
        self._strip_width = max(320, self.px(self._width_setting))
        self._feather_px = max(28, self.px(FEATHER_WIDTH))
        self._area = area
        self._screen_width = screen_width
        self._screen_bottom = screen_bottom

    def _place_strip(self):
        self._strip_x = self._area[0] + self.px(12)
        y = self._screen_bottom - self._bar_height
        self.strip.geometry(f"{self._strip_width}x{self._bar_height}+{self._strip_x}+{y}")
        self._place_wings()

    def _place_pip(self):
        width, height = self.px(PIP_WIDTH), self.px(PIP_HEIGHT)
        saved = app_settings.window_geometry("mini_pip")
        if saved:
            _, _, x, y = ui_layout.clamp_rect(width, height, saved[2], saved[3], self._area, 0)
        else:
            x = self._area[0] + self.px(12)
            y = self._screen_bottom - self._bar_height - height - self.px(8)
        self.pip.geometry(f"{width}x{height}+{x}+{y}")

    # ------------------------------------------------------------- fundido ---
    def _wing_origin(self):
        """Esquina de la franja única que pinta los dos degradados y el hueco."""
        return (self._strip_x - self._feather_px, self._screen_bottom - self._bar_height)

    def _wing_width(self):
        return self._feather_px * 2 + self._strip_width

    def _ensure_wings(self):
        """Una sola ventana con alfa por píxel: los dos fundidos a la vez.

        Con una sola ventana no puede pasar que se vea una franja sin la otra.
        """
        if self._wings is not None or self._wings_failed or not self.alive:
            return
        x, y = self._wing_origin()
        try:
            wings = layered_window.LayeredImage(
                self.root, x, y, self._wing_width(), self._bar_height)
        except Exception:
            self._wings_failed = True
            return
        self._wings = wings
        # UpdateLayeredWindow solo funciona con la ventana visible; nace fuera
        # de la pantalla, así que mostrarla todavía no enseña nada.
        wings.show()
        self._wings_shown = True
        self._refresh_guard_handles()

    def _place_wings(self):
        if self._wings is None or not self._wings_shown or not self._edge_frames:
            return
        frame = self._edge_frames[self._index % len(self._edge_frames)]
        raw = album_backdrop.wings_bytes(frame, self._feather_px, self._alpha, self._strip_width)
        x, y = self._wing_origin()
        self._wings.update_raw(raw, x, y)

    def _paint_feathers(self, index=None):
        """Continúa el fondo de la tarjeta fuera de ella, con alfa decreciente."""
        if not self._edge_frames:
            return
        self._ensure_wings()
        if self._wings is None or not self._wings_shown:
            return
        if index is not None:
            self._index = index % len(self._edge_frames)
        frame = self._edge_frames[self._index % len(self._edge_frames)]
        raw = album_backdrop.wings_bytes(frame, self._feather_px, self._alpha, self._strip_width)
        x, y = self._wing_origin()
        self._wings.update_raw(raw, x, y)
        if self._wings.failed:
            self._drop_wings()

    @staticmethod
    def _edges_are_static(frames):
        """¿Las columnas de los extremos son iguales en todo el bucle?"""
        if not frames:
            return False
        first = MiniPlayer._edge_bytes(frames[0])
        return all(MiniPlayer._edge_bytes(frame) == first for frame in frames)

    @staticmethod
    def _edge_image(frame):
        """Las dos columnas de los extremos: todo lo que necesitan los fundidos."""
        width, height = frame.size
        if width < 3:
            return frame.copy()
        edges = Image.new("RGB", (2, height))
        edges.paste(frame.crop((0, 0, 1, height)), (0, 0))
        edges.paste(frame.crop((width - 1, 0, width, height)), (1, 0))
        return edges

    @staticmethod
    def _edge_bytes(frame):
        width, height = frame.size
        if width < 2:
            return b""
        return (frame.crop((0, 0, 1, height)).tobytes()
                + frame.crop((width - 1, 0, width, height)).tobytes())

    def _drop_wings(self):
        self._wings_failed = True
        self._wings_shown = False
        if self._wings is not None:
            self._wings.close()
        self._wings = None
        self._refresh_guard_handles()

    def _set_feathers_visible(self, visible):
        if not visible:
            if self._wings is not None and self._wings_shown:
                self._wings.hide()
                self._wings_shown = False
            return
        self._ensure_wings()
        if self._wings is None:
            return
        if not self._wings_shown:
            self._wings.show()
            self._wings_shown = True
        self._paint_feathers()

    def _target_fps(self):
        """Frecuencia pedida: la del monitor o un tope; menos en batería."""
        screen = album_backdrop.refresh_rate()
        limit = self._fps_setting
        if not limit:
            return 30 if ui_layout.on_battery() else screen
        return min(screen, limit)

    def _sample_taskbar(self):
        """Mide el color de la barra a ambos lados de la tarjeta para fundirla."""
        top = self._area[3] + 6
        bottom = self._screen_bottom - 6
        right = min(self._strip_x + self._strip_width + 200, self._area[2] - 4)
        rects = [(self._area[0] + 2, top, self._area[0] + 10, bottom),
                 (self._strip_x + self._strip_width + 8, top, right, bottom)]
        colors = [album_backdrop.taskbar_color(rect) for rect in rects]
        self._edge = tuple(round(sum(color[channel] for color in colors) / len(colors))
                           for channel in range(3))
        self._inbox.put(("backdrop", None))

    @property
    def alive(self):
        try:
            return bool(self.strip.winfo_exists())
        except tk.TclError:
            return False

    @property
    def pip_visible(self):
        try:
            return bool(self.pip.winfo_exists()) and self.pip.state() == "normal"
        except tk.TclError:
            return False

    def show(self):
        self.strip.deiconify()
        self.strip.attributes("-topmost", True)
        self._strip_shown = True
        self._set_feathers_visible(True)
        self._start_frames()
        self._tick()
        self._start_topmost()

    def _apply_opacity(self, percent):
        base = min(1.0, max(0.2, float(percent) / 100))
        self._alpha = base
        for window in (self.strip, self.pip):
            try:
                window.attributes("-alpha", base)
            except tk.TclError:
                pass
        self._paint_feathers()

    def _pulse_alpha(self):
        """Con el sonido la tarjeta respira un poco, sin perder legibilidad."""
        if not self._reactive:
            target = self._opacity_percent / 100
        else:
            level = min(1.0, self._level.value * 2.2 * self._gain)
            target = min(1.0, (self._opacity_percent / 100) * (0.9 + 0.3 * level))
        if abs(target - self._alpha) < 0.012:
            return
        now = time.monotonic()
        if now - self._alpha_stamp < ALPHA_MS / 1000:
            return
        self._alpha_stamp = now
        self._alpha = target
        try:
            self.strip.attributes("-alpha", target)
            if self.pip_visible:
                self.pip.attributes("-alpha", target)
        except tk.TclError:
            pass

    def _update_visibility(self):
        """Se esconde ante una app a pantalla completa y no deja que la tape la barra."""
        own = {window_handle(self.strip), window_handle(self.pip)} - {0}
        hidden = foreground_is_fullscreen(own)
        if hidden and self._strip_shown:
            self.hide_strip_volume()
            self.strip.withdraw()
            self._strip_shown = False
            self._set_feathers_visible(False)
            # Oculto no hay nada que animar: el temporizador de fotogramas para.
            self._stop_frames()
        elif not hidden and not self._strip_shown:
            self.strip.deiconify()
            self.strip.attributes("-topmost", True)
            self._strip_shown = True
            self._set_feathers_visible(True)
            self._start_frames()
        elif not hidden and self._covered():
            self._raise_all()
        percent = app_settings.mini_player_opacity()
        if percent != self._opacity_percent:
            self._opacity_percent = percent
            self._apply_opacity(percent)
        pattern = app_settings.mini_player_pattern(self._monitor)
        if pattern != self._pattern:
            self._pattern = pattern
            self._rebuild_backdrop()
        limit = app_settings.mini_player_fps()
        if limit != self._fps_setting:
            self._fps_setting = limit
            self._fps = self._target_fps()
            self._rebuild_backdrop()
        speed = app_settings.mini_player_speed()
        if speed != self._speed:
            self._speed = speed
            # A otra velocidad cambian los fotogramas del bucle y el ritmo.
            self._rebuild_backdrop()
            self._start_frames()
        width = app_settings.mini_player_width(self._monitor)
        if width != self._width_setting:
            self._width_setting = width
            self._strip_width = max(320, self.px(width))
            self._place_strip()
            self.strip_canvas.configure(width=self._strip_width)
            self._layout_strip()
            self._rebuild_backdrop()
        gain = app_settings.mini_player_audio_gain()
        if gain != self._gain:
            self._gain = gain
        icons = app_settings.mini_player_icons()
        if icons != self._icon_theme:
            self._set_icon_theme(icons)
        reactive = app_settings.mini_player_reactive()
        if reactive != self._reactive:
            self._reactive = reactive
            if reactive:
                self._level.start()
            else:
                self._level.stop()
                self._apply_opacity(self._opacity_percent)

    def _start_topmost(self):
        """La barra de tareas también es «topmost»: hay que vigilar quién va encima."""
        if self._topmost_job is None and self.alive:
            self._topmost_job = self.strip.after(GUARD_MS, self._topmost_tick)
        self._refresh_guard_handles()
        self._install_foreground_hook()

    def _topmost_tick(self):
        self._topmost_job = None
        if not self.alive:
            return
        # Solo se reafirma si de verdad hay algo encima: reafirmar a ciegas cada
        # poco hacía que la tarjeta parpadease y se peleara con la barra.
        if self._strip_shown and self._covered():
            self._raise_all()
        self._topmost_job = self.strip.after(GUARD_MS, self._topmost_tick)

    def _covered(self):
        """¿La tapa la barra de tareas (o algo nuestro)? Eso sí se corrige."""
        # El handle viene cacheado: así este chequeo (62 veces por segundo) no
        # entra en Tcl y sale muy barato.
        handle = self._guard_handles[0] if self._guard_handles else window_handle(self.strip)
        if not handle:
            return False
        y = self._screen_bottom - max(1, self._bar_height // 2)
        x = self._strip_x + max(1, self._strip_width // 2)
        try:
            import win32con
            import win32gui

            above = win32gui.WindowFromPoint((x, y))
            if not above:
                return False
            root_handle = win32gui.GetAncestor(above, win32con.GA_ROOT)
            if root_handle == handle or root_handle in self._guard_handles:
                return False
            if self.pip is not None and root_handle == window_handle(self.pip):
                return False
            # La barra de tareas y el menú de inicio sí tapan la tarjeta.
            if win32gui.GetClassName(root_handle) in _SHELL_CLASSES:
                return True
            # Y ninguna ventana de Zero debe tapar el reproductor.
            return _process_name(root_handle) in {"pythonw.exe", "python.exe"}
        except Exception:
            return False

    def _raise_all(self):
        """Sube la tarjeta y sus fundidos a la vez: nunca se ven por separado."""
        self._raise_window(self.strip)
        if self._wings is not None:
            self._wings.raise_above()
        if self.pip_visible:
            self._raise_window(self.pip)
        if self._strip_volume_open:
            self._raise_window(self.strip_volume_window)
        # Reafirmar puede dejar la franja sin contenido: se repinta al momento.
        if self._edge_frames:
            self._paint_feathers()
        self._restore_cursor()

    def _restore_cursor(self):
        """Si el puntero se quedó sin forma al reordenar, se recupera al instante."""
        try:
            import win32api
            import win32con
            import win32gui

            flags, _handle, pos = win32gui.GetCursorInfo()
            if flags & 0x00000001:
                return
            inside = (self._strip_x <= pos[0] <= self._strip_x + self._strip_width
                      and self._screen_bottom - self._bar_height <= pos[1] <= self._screen_bottom)
            if inside:
                win32api.SetCursor(win32gui.LoadCursor(0, win32con.IDC_ARROW))
        except Exception:
            pass

    def _layered_handles(self):
        handles = [window_handle(self.strip)]
        if self._wings is not None:
            handles.append(self._wings.hwnd)
        return [handle for handle in handles if handle]

    def _refresh_guard_handles(self):
        self._guard_handles = self._layered_handles()

    def _install_foreground_hook(self):
        """Reacciona al instante cuando Windows activa la barra de tareas."""
        if self._foreground_hook is not None or self._hook_failed or _USER32 is None:
            return

        def callback(*_args):
            try:
                if not self._strip_shown:
                    return
                # Sin tocar Tk desde el callback de Windows: solo handles ya vistos.
                for handle in self._guard_handles:
                    _raise_handle(handle)
            except Exception:
                pass

        try:
            self._hook_callback = _WINEVENTPROC(callback)
            hook = _USER32.SetWinEventHook(
                _EVENT_SYSTEM_FOREGROUND, _EVENT_SYSTEM_LAST, None,
                self._hook_callback, 0, 0, _WINEVENT_OUTOFCONTEXT | _WINEVENT_SKIPOWNPROCESS,
            )
            self._foreground_hook = hook or None
        except Exception:
            self._hook_failed = True
            self._foreground_hook = None

    def _uninstall_foreground_hook(self):
        hook, self._foreground_hook = self._foreground_hook, None
        if hook is None or _USER32 is None:
            return
        try:
            _USER32.UnhookWinEvent(hook)
        except Exception:
            pass

    @staticmethod
    def _raise_window(window):
        """Vuelve a poner la ventana por delante sin robar el foco."""
        try:
            import win32con
            import win32gui

            handle = window_handle(window)
            if handle:
                win32gui.SetWindowPos(handle, win32con.HWND_TOPMOST, 0, 0, 0, 0,
                                      win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE)
        except Exception:
            pass

    def show_pip(self):
        if not self._pip_enabled or self.pip is None:
            return
        self.pip.deiconify()
        self.pip.lift()
        self.pip.attributes("-topmost", True)
        self.pip.update_idletasks()
        self._paint_pip_colours()

    # -------------------------------------------------------------- cristal ---
    def _bar_value(self):
        if self._seeking is not None:
            return max(0.0, min(1.0, self._seeking))
        state = self._state or {}
        duration = float(state.get("duration") or 0.0)
        position = float(state.get("position") or 0.0)
        return max(0.0, min(1.0, position / duration)) if duration > 0 else 0.0

    def _pip_tint(self):
        """Color del panel: el del álbum, oscurecido para que el texto se lea."""
        first = self._palette[0] if self._palette else (32, 62, 66)
        return tuple(max(0, min(255, round(channel * 0.45 + 10))) for channel in first)

    def _pip_widgets(self):
        return (self.pip_shell, self.pip_row, self.title, self.artist, self.elapsed,
                self.total, self.bar, self.back, self.play, self.forward, self.shuffle,
                self.like, self.copy, self.volume_button, self.pip_close,
                self.volume_panel)

    def _paint_pip_colours(self):
        """Colores del álbum en la PiP y cristal esmerilado detrás."""
        tint = self._pip_tint()
        colour = "#%02x%02x%02x" % tint
        for widget in self._pip_widgets():
            try:
                widget.configure(bg=colour)
            except tk.TclError:
                pass
        try:
            self.volume_panel.configure(highlightbackground=self._bar_colours()[1])
        except tk.TclError:
            pass
        self._paint_volume()
        self._apply_glass(tint)

    def _apply_glass(self, tint):
        """Copia difuminada de lo que hay detrás: efecto de cristal esmerilado."""
        if not self._pip_enabled or not self.pip_visible:
            return
        try:
            from PIL import ImageFilter, ImageGrab

            self.pip.update_idletasks()
            x, y = self.pip.winfo_rootx(), self.pip.winfo_rooty()
            width, height = self.px(PIP_WIDTH), self.px(PIP_HEIGHT)
            with ImageGrab.grab(bbox=(x, y, x + width, y + height), all_screens=True) as shot:
                frosted = shot.convert("RGB").filter(ImageFilter.GaussianBlur(self.px(9)))
            frosted = Image.blend(frosted, Image.new("RGB", frosted.size, tint), 0.62)
        except Exception:
            return
        try:
            self._glass_photo = ImageTk.PhotoImage(frosted, master=self.pip)
            self.glass.configure(image=self._glass_photo)
        except tk.TclError:
            return
        # Cada widget toma el color del cristal justo detrás de él.
        for widget in self._pip_widgets():
            if widget is self.volume_panel or widget is self.pip_shell:
                continue
            try:
                left = widget.winfo_rootx() - x
                top = widget.winfo_rooty() - y
                width_ = max(1, widget.winfo_width())
                height_ = max(1, widget.winfo_height())
                patch = frosted.crop((left, top, left + width_, top + height_))
                flat = patch.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
                widget.configure(bg="#%02x%02x%02x" % flat)
            except (tk.TclError, ValueError):
                continue

    # --------------------------------------------------------------- volumen ---
    def toggle_volume_panel(self):
        if self._volume_open:
            self.hide_volume_panel()
            return
        px = self.px
        x = self.volume_button.winfo_rootx() - self.pip.winfo_rootx()
        y = self.volume_button.winfo_rooty() - self.pip.winfo_rooty() - px(72)
        self.volume_panel.place(x=max(px(4), x - px(4)), y=max(px(4), y),
                                width=px(30), height=px(70))
        # lift() en un Canvas sube un elemento, no la ventana: se llama a Tcl.
        self.volume_panel.tk.call("raise", str(self.volume_panel))
        self._volume_open = True
        self._paint_pip_colours()

    def hide_volume_panel(self):
        if not self._volume_open:
            return
        self._volume_open = False
        self.volume_panel.place_forget()

    def _build_strip_volume(self):
        """Tarjeta flotante con el deslizador vertical, encima del botón del altavoz."""
        window = tk.Toplevel(self.strip)
        window.withdraw()
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        mark_tool_window(window)
        panel = tk.Canvas(window, width=self.s(38), height=self.s(118),
                          bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        panel.pack()
        # -transparentcolor deja ver el fondo por las esquinas redondeadas.
        try:
            window.attributes("-transparentcolor", TRANSPARENT_KEY)
        except tk.TclError:
            panel.configure(bg=ui_theme.PANEL)
        panel.bind("<ButtonPress-1>", self._volume_press)
        panel.bind("<B1-Motion>", self._volume_move)
        panel.bind("<ButtonRelease-1>", self._volume_release)
        window.bind("<Leave>", lambda _event: self._hide_strip_volume_when_idle())
        self.strip_volume_window = window
        self.strip_volume_panel = panel
        self._strip_volume_open = False

    def toggle_strip_volume(self):
        if self._strip_volume_open:
            self.hide_strip_volume()
            return
        s = self.s
        box = self.strip_canvas.bbox(self.strip_volume) or (0, 0, 0, 0)
        x = self.strip.winfo_rootx() + (box[0] + box[2]) // 2 - s(19)
        y = self.strip.winfo_rooty() - s(124)
        window = self.strip_volume_window
        window.geometry(f"{s(38)}x{s(118)}+{x}+{y}")
        window.deiconify()
        window.lift()
        window.attributes("-topmost", True)
        self._strip_volume_open = True
        self._paint_volume()

    def hide_strip_volume(self):
        if not self._strip_volume_open:
            return
        self._strip_volume_open = False
        try:
            self.strip_volume_window.withdraw()
        except tk.TclError:
            pass

    def _hide_strip_volume_when_idle(self):
        """Al salir del deslizador se cierra, salvo que se esté arrastrando."""
        if not self._volume_dragging:
            self.hide_strip_volume()

    def _volume_fraction(self, event):
        widget = event.widget
        height = max(1, widget.winfo_height())
        if widget is getattr(self, "strip_volume_panel", None):
            top, bottom = self.s(27), height - self.s(26)
        else:
            top, bottom = self.px(8), height - self.px(4)
        span = max(1.0, float(bottom - top))
        return max(0.0, min(1.0, (bottom - event.y) / span))

    def _volume_press(self, event):
        self._volume_dragging = True
        self._volume = self._volume_fraction(event)
        self._paint_volume()

    def _volume_move(self, event):
        if not self._volume_dragging:
            return
        self._volume = self._volume_fraction(event)
        self._paint_volume()

    def _volume_release(self, event):
        if not self._volume_dragging:
            return
        self._volume_dragging = False
        level = round(100 * self._volume_fraction(event))
        self._volume = level / 100
        self._paint_volume()
        self._send("volume", level)
        self._status_message(f"Volumen al {level}%.")

    def _paint_volume(self):
        button = getattr(self, "strip_volume", None)
        if button is not None:
            self.strip_canvas.itemconfigure(button, text=volume_glyph(self._volume, self._icon_theme))
        pip_button = getattr(self, "volume_button", None)
        if pip_button is not None:
            try:
                pip_button.configure(text=volume_glyph(self._volume, self._icon_theme))
            except tk.TclError:
                pass
        for panel, is_open in ((self.volume_panel, self._volume_open),
                               (getattr(self, "strip_volume_panel", None),
                                getattr(self, "_strip_volume_open", False))):
            if panel is not None and is_open:
                self._paint_volume_panel(panel)

    def _paint_volume_panel(self, canvas):
        level = 0.5 if self._volume is None else max(0.0, min(1.0, self._volume))
        width = canvas.winfo_width()
        height = canvas.winfo_height()
        width = width if width > 1 else canvas.winfo_reqwidth()
        height = height if height > 1 else canvas.winfo_reqheight()
        track, progress = self._bar_colours()
        is_strip = canvas is getattr(self, "strip_volume_panel", None)
        scale = self.s if is_strip else self.px
        middle = width / 2
        canvas.delete("all")
        if is_strip:
            self._paint_volume_card(canvas, level, width, height, track, progress)
            return
        radius = max(2, scale(2))
        canvas.create_line(middle, scale(8), middle, height - scale(4), fill=track,
                           width=scale(4), capstyle="round")
        top = scale(8) + (height - scale(12)) * (1 - level)
        canvas.create_line(middle, height - scale(4), middle, top, fill=progress,
                           width=scale(4), capstyle="round")
        canvas.create_oval(middle - radius * 2, top - radius * 2, middle + radius * 2,
                           top + radius * 2, fill=progress, outline="")
        canvas.create_text(middle, height - scale(1), text=f"{round(level * 100)}%",
                           fill=ui_theme.TEXT, font=("Segoe UI", scale(7)), anchor="s")
        try:
            canvas.configure(highlightbackground=self._bar_colours()[1])
        except tk.TclError:
            pass

    def _paint_volume_card(self, canvas, level, width, height, track, progress):
        """Tarjeta compacta con el altavoz, el deslizador y el porcentaje."""
        s = self.s
        margin = s(2)
        glow = brighter(progress, 2.2, 45)
        self._rounded_rect(canvas, margin, margin, width - margin, height - margin,
                           s(11), fill=ui_theme.SURFACE, outline=ui_theme.BORDER)
        canvas.create_text(width / 2, s(13), text=volume_glyph(level, self._icon_theme), fill=ui_theme.ACCENT,
                           font=(self._icon_family, s(14)))
        top_y, bottom_y = s(27), height - s(26)
        rail = s(4)
        canvas.create_line(width / 2, top_y, width / 2, bottom_y, fill=ui_theme.PANEL,
                           width=rail, capstyle="round")
        knob = top_y + (bottom_y - top_y) * (1 - level)
        canvas.create_line(width / 2, bottom_y, width / 2, knob, fill=glow,
                           width=rail, capstyle="round")
        radius = s(6)
        # Pomo claro con el aro del color del álbum: se ve sobre cualquier fondo.
        canvas.create_oval(width / 2 - radius, knob - radius, width / 2 + radius,
                           knob + radius, fill=ui_theme.TEXT, outline=glow,
                           width=max(1, s(2)))
        canvas.create_text(width / 2, height - s(8), text=f"{round(level * 100)}%",
                           fill=ui_theme.MUTED,
                           font=("Segoe UI", s(8), "bold"), anchor="s")

    @staticmethod
    def _rounded_rect(canvas, x0, y0, x1, y1, radius, **kwargs):
        """Rectángulo de esquinas redondeadas (el Canvas no trae uno)."""
        radius = max(1, min(radius, (x1 - x0) / 2, (y1 - y0) / 2))
        points = [
            x0 + radius, y0, x1 - radius, y0, x1, y0, x1, y0 + radius,
            x1, y1 - radius, x1, y1, x1 - radius, y1, x0 + radius, y1,
            x0, y1, x0, y1 - radius, x0, y0 + radius, x0, y0,
        ]
        return canvas.create_polygon(points, smooth=True, **kwargs)


    def hide_pip(self):
        self.pip.withdraw()

    def toggle_pip(self):
        if self.pip_visible:
            self.hide_pip()
        else:
            self.show_pip()

    def close(self, *, notify=True):
        self._stop_frames()
        self._stop_marquee()
        self._level.stop()
        for job in (self._job, self._topmost_job):
            if job is None:
                continue
            try:
                self.strip.after_cancel(job)
            except tk.TclError:
                pass
        self._job = self._topmost_job = None
        self._uninstall_foreground_hook()
        if self._wings is not None:
            self._wings.close()
        self._wings = None
        for window in (self.strip_volume_window, self.pip, self.strip):
            try:
                window.destroy()
            except tk.TclError:
                pass
        if notify and self._on_close is not None:
            self._on_close()

    # ------------------------------------------------------------------ ui ---
    def _apply_icon_theme(self, theme):
        """Fija familia, tamaño, color y glifos del juego de símbolos elegido."""
        theme = theme if theme in ICON_THEMES else "fluent"
        info = ICON_THEMES[theme]
        self._icon_theme = theme
        self._icon_family = theme_family(theme, self._root)
        self._glyphs = glyphs_for(theme, self._root)
        self._icon_size = info["size"]
        self._icon_step = info["step"]
        self._icon_bold = bool(info["bold"])
        self._icon_colour = info["colour"]

    def _icon_font(self, size=None, *, scale=None):
        size = self._icon_size if size is None else size
        scale = scale or self.s
        font = (self._icon_family, scale(size))
        return font + ("bold",) if self._icon_bold else font

    def _icon(self, parent, text, command, size, *, font=None, family=None):
        return tk.Button(
            parent, text=text, command=command, bg=ui_theme.PANEL, fg=ui_theme.TEXT,
            activebackground=ui_theme.SELECT, activeforeground=ui_theme.ACCENT,
            bd=0, relief="flat", padx=0, pady=0, highlightthickness=0, takefocus=0,
            cursor="hand2", font=(family or "Segoe UI Symbol", font or size),
        )

    def _build_strip(self):
        s = self.s
        canvas = self.strip_canvas = tk.Canvas(
            self.strip, width=self._strip_width, height=self._bar_height,
            bg=ui_theme.PANEL, highlightthickness=0, bd=0,
        )
        canvas.pack(fill="both", expand=True)
        self._bg_item = canvas.create_image(0, 0, anchor="nw")
        self.strip_cover = canvas.create_image(s(6), s(6), anchor="nw")
        self._title_font = tkfont.Font(root=self.strip, family="Segoe UI",
                                       size=-max(9, s(9)), weight="bold")
        self._artist_font = tkfont.Font(root=self.strip, family="Segoe UI", size=-max(8, s(8)))
        self.strip_title = canvas.create_text(
            0, s(14), text="Sin reproducción", fill=ui_theme.TEXT,
            font=self._title_font, anchor="w",
        )
        self.strip_artist = canvas.create_text(
            0, s(32), text="YouTube Music", fill=ui_theme.MUTED,
            font=self._artist_font, anchor="w",
        )
        # Copia que entra por la derecha cuando el texto no cabe (carrusel).
        self.strip_title_next = canvas.create_text(
            0, s(14), text="", fill=ui_theme.TEXT, font=self._title_font, anchor="w",
        )
        self.strip_artist_next = canvas.create_text(
            0, s(32), text="", fill=ui_theme.MUTED, font=self._artist_font, anchor="w",
        )
        g = self._glyphs
        self.strip_prev = self._strip_button(g["prev"], lambda: self._send("previous"), "prev")
        self.strip_play = self._strip_button(g["play"], self._toggle_play, "play")
        self.strip_next = self._strip_button(g["next"], lambda: self._send("next"), "next")
        self.strip_shuffle = self._strip_button(g["shuffle"], lambda: self._send("shuffle"),
                                                "shuffle")
        self.strip_like = self._strip_button(g["heart"], lambda: self._send("like"), "like")
        self.strip_copy = self._strip_button(g["copy"], self._copy_link, "copy")
        self.strip_volume = self._strip_button(
            volume_glyph(self._volume, self._icon_theme), self.toggle_strip_volume,
            "volume", always=True)
        self.strip_open = self._strip_button(g["open"], self.toggle_pip, "open", always=True)
        self.strip_bar_track = canvas.create_line(0, s(46), self._strip_width, s(46),
                                                  fill=ui_theme.SURFACE, width=max(1, s(2)))
        self.strip_bar = canvas.create_line(0, s(46), 0, s(46),
                                            fill=ui_theme.ACCENT, width=max(1, s(2)))
        self._strip_buttons = {"prev": self.strip_prev, "play": self.strip_play,
                               "next": self.strip_next, "shuffle": self.strip_shuffle,
                               "like": self.strip_like, "copy": self.strip_copy,
                               "volume": self.strip_volume}
        for item in (self.strip_cover, self.strip_title, self.strip_artist):
            canvas.tag_bind(item, "<Double-Button-1>", lambda _event: self.toggle_pip())
        canvas.bind("<Button-3>", self._show_pattern_menu)
        self._enabled = False
        self._like = False
        self._shuffle = False
        self._layout_strip()

    def _layout_strip(self):
        """Coloca carátula, texto a la izquierda y botones a la derecha."""
        s = self.s
        canvas = self.strip_canvas
        width = self._strip_width
        canvas.coords(self.strip_cover, s(6), s(6))
        step = s(self._icon_step)
        order = ("open", "copy", "volume", "like", "shuffle", "next", "play", "prev")
        controls = len(order) * step + s(24)
        left = s(50)
        right = max(s(120), width - controls)
        self._text_x = left
        self._text_max = max(s(80), right - left - s(8))
        self._title_y, self._artist_y = s(14), s(32)
        canvas.coords(self.strip_title, self._text_x, self._title_y)
        canvas.coords(self.strip_artist, self._text_x, self._artist_y)
        canvas.coords(self.strip_title_next, self._text_x, self._title_y)
        canvas.coords(self.strip_artist_next, self._text_x, self._artist_y)
        right_edge = width - s(20)
        # Iconos del mismo tamaño y mismo hueco: la fila se lee como un solo grupo.
        items = {"open": self.strip_open, "copy": self.strip_copy,
                 "volume": self.strip_volume, "like": self.strip_like,
                 "shuffle": self.strip_shuffle, "next": self.strip_next,
                 "play": self.strip_play, "prev": self.strip_prev}
        for index, key in enumerate(order):
            canvas.coords(items[key], right_edge - index * step, s(24))
        canvas.coords(self.strip_bar_track, 0, s(46), width, s(46))
        canvas.coords(self.strip_bar, 0, s(46), 0, s(46))

    def _strip_button(self, text, command, tag, *, size=None, always=False, family=None):
        canvas = self.strip_canvas
        s = self.s
        if family:
            font = (family, s(size or self._icon_size))
            if self._icon_bold:
                font = font + ("bold",)
        else:
            font = self._icon_font(size)
        item = canvas.create_text(0, s(24), text=text, fill=self._strip_button_colour(),
                                  font=font, anchor="center", tags=(f"strip-{tag}",),
                                  activefill=ui_theme.ACCENT)
        handler = (lambda _event, call=command: call()) if always else (
            lambda _event, call=command: self._press(call))
        canvas.tag_bind(f"strip-{tag}", "<Button-1>", handler)
        canvas.tag_bind(f"strip-{tag}", "<Enter>", lambda _event: canvas.configure(cursor="hand2"))
        canvas.tag_bind(f"strip-{tag}", "<Leave>", lambda _event: canvas.configure(cursor=""))
        return item

    def _strip_button_colour(self):
        """Color de reposo de los iconos: el del juego si lo tiene, si no el normal."""
        return self._icon_colour or ui_theme.TEXT

    def _press(self, command):
        if self._enabled:
            command()

    def strip_text(self, item):
        return self.strip_canvas.itemcget(item, "text")

    # ------------------------------------------------------------- carrusel ---
    def _apply_text(self, title, artist):
        """Texto a la izquierda; si pasa del ancho, el carrusel lo va enseñando."""
        self._set_line("title", title, self._title_font, self.strip_title,
                       self.strip_title_next, self._title_y, ui_theme.TEXT)
        self._set_line("artist", artist, self._artist_font, self.strip_artist,
                       self.strip_artist_next, self._artist_y, ui_theme.MUTED)

    def _set_line(self, key, text, font, main, second, y, colour):
        canvas = self.strip_canvas
        state = self._marquees[key]
        text = " ".join(str(text or "").split())
        # La segunda copia queda siempre vacía: el carrusel enseña un solo trozo
        # del texto, así que nunca puede haber dos textos superpuestos.
        canvas.itemconfigure(second, text="")
        changed = state.get("text") != text
        state.update({"text": text, "font": font, "colour": colour, "y": y})
        if changed:
            state["index"] = 0
            state["hold"] = 0
        canvas.itemconfigure(main, fill=colour)
        canvas.coords(main, self._text_x, y)
        if not text or font.measure(text) <= self._text_max:
            state["active"] = False
            canvas.itemconfigure(main, text=text)
            return
        state["active"] = True
        state["count"] = self._window_chars(text, font, self._text_max)
        self._draw_window(key, main)
        self._start_marquee()

    def _window_chars(self, text, font, width):
        """Cuántos caracteres caben en el ancho dejando sitio a los puntos."""
        limit = width * 0.94
        count = 0
        for position in range(1, len(text) + 1):
            if font.measure("…" + text[:position] + "…") > limit:
                break
            count = position
        return max(1, count)

    def _draw_window(self, key, item):
        """Pinta el trozo visible del texto, con puntos si corta por algún lado."""
        state = self._marquees[key]
        text, font = state.get("text", ""), state["font"]
        count = max(1, int(state.get("count", 1)))
        index = max(0, min(int(state.get("index", 0)), max(0, len(text) - 1)))
        piece = text[index:index + count]
        while piece and font.measure("…" + piece + "…") > self._text_max:
            piece = piece[:-1]
        if not piece:
            piece = text[index:index + 1]
        head = "…" if index > 0 else ""
        tail = "…" if index + len(piece) < len(text) else ""
        self.strip_canvas.itemconfigure(item, text=head + piece + tail)

    def _start_marquee(self):
        if self._marquee_job is None and any(s.get("active") for s in self._marquees.values()):
            self._marquee_job = self.strip.after(MARQUEE_MS, self._marquee_tick)

    def _stop_marquee(self):
        job, self._marquee_job = self._marquee_job, None
        if job is not None:
            try:
                self.strip.after_cancel(job)
            except tk.TclError:
                pass

    def _marquee_tick(self):
        # Cancela un turno pendiente (llamada manual o doble planificación).
        self._stop_marquee()
        canvas = self.strip_canvas
        moving = False
        for key, item in (("title", self.strip_title), ("artist", self.strip_artist)):
            state = self._marquees[key]
            if not state.get("active"):
                continue
            moving = True
            total = len(state.get("text", ""))
            last = max(0, total - int(state.get("count", 1)))
            index = int(state.get("index", 0))
            if index >= last:
                state["hold"] = int(state.get("hold", 0)) + 1
                if state["hold"] >= MARQUEE_HOLD:
                    state["hold"] = 0
                    index = 0
            else:
                index += 1
            state["index"] = index
            canvas.coords(item, self._text_x, state.get("y", 0))
            self._draw_window(key, item)
        if moving:
            self._marquee_job = self.strip.after(MARQUEE_MS, self._marquee_tick)

    def _set_icon_theme(self, theme):
        """Cambia el juego de símbolos sin reiniciar: textos, fuentes y huecos."""
        theme = theme if theme in ICON_THEMES else "fluent"
        self._apply_icon_theme(theme)
        g = self._glyphs
        canvas = self.strip_canvas
        font = self._icon_font()
        pairs = (("prev", self.strip_prev, g["prev"]), ("play", self.strip_play, g["play"]),
                 ("next", self.strip_next, g["next"]),
                 ("shuffle", self.strip_shuffle, g["shuffle"]),
                 ("like", self.strip_like, g["heart"]),
                 ("copy", self.strip_copy, g["copy"]),
                 ("open", self.strip_open, g["open"]),
                 ("volume", self.strip_volume, volume_glyph(self._volume, theme)))
        for key, item, text in pairs:
            try:
                canvas.itemconfigure(item, text=text, font=font)
            except tk.TclError:
                return
        pip_font = (self._icon_family, self.px(self._icon_size + 1)) + (
            ("bold",) if self._icon_bold else ())
        for widget, text in ((self.back, g["prev"]), (self.play, g["play"]),
                             (self.forward, g["next"]), (self.shuffle, g["shuffle"]),
                             (self.like, g["heart"]), (self.copy, g["copy"]),
                             (self.volume_button, volume_glyph(self._volume, theme)),
                             (self.pip_close, g["close"])):
            try:
                widget.configure(text=text, font=pip_font)
            except (tk.TclError, AttributeError):
                pass
        self._layout_strip()
        self._set_enabled(self._enabled)
        self._paint_volume()

    def _set_icon_theme_saved(self, theme):
        """Elegido desde el menú del botón derecho."""
        self._set_icon_theme(theme)
        try:
            app_settings.save_settings({"mini_player_icons": theme})
        except OSError:
            pass

    def _show_pattern_menu(self, event):
        menu = tk.Menu(self.strip, tearoff=False, bg=ui_theme.PANEL, fg=ui_theme.TEXT,
                       activebackground=ui_theme.ACCENT, activeforeground=ui_theme.BG)
        menu.add_command(label="Galería de efectos…", command=self._open_gallery)
        menu.add_separator()
        current = tk.StringVar(master=self.strip, value=self._pattern)
        for title, keys in _PATTERN_GROUPS:
            group = tk.Menu(menu, tearoff=False, bg=ui_theme.PANEL, fg=ui_theme.TEXT,
                            activebackground=ui_theme.ACCENT, activeforeground=ui_theme.BG)
            for key in keys:
                group.add_radiobutton(label=_PATTERN_LABELS[key], value=key, variable=current,
                                      command=lambda name=key: self._set_pattern(name))
            menu.add_cascade(label=title, menu=group)
        menu.add_separator()
        fps_menu = tk.Menu(menu, tearoff=False, bg=ui_theme.PANEL, fg=ui_theme.TEXT,
                           activebackground=ui_theme.ACCENT, activeforeground=ui_theme.BG)
        fps_value = tk.IntVar(master=self.strip, value=self._fps_setting)
        for value, label in ((0, "Los del monitor"), (60, "60 fps"), (30, "30 fps")):
            fps_menu.add_radiobutton(label=label, value=value, variable=fps_value,
                                     command=lambda chosen=value: self._set_fps(chosen))
        menu.add_cascade(label="Animación", menu=fps_menu)
        icons_menu = tk.Menu(menu, tearoff=False, bg=ui_theme.PANEL, fg=ui_theme.TEXT,
                             activebackground=ui_theme.ACCENT, activeforeground=ui_theme.BG)
        icons_value = tk.StringVar(master=self.strip, value=self._icon_theme)
        for key in ICON_THEME_KEYS:
            icons_menu.add_radiobutton(label=ICON_THEMES[key]["label"], value=key,
                                       variable=icons_value,
                                       command=lambda chosen=key: self._set_icon_theme_saved(chosen))
        menu.add_cascade(label="Símbolos", menu=icons_menu)
        menu.tk_popup(event.x_root, event.y_root)
        menu.grab_release()

    def _set_pattern(self, name):
        if name not in album_backdrop.PATTERNS or name == self._pattern:
            return
        self._pattern = name
        try:
            app_settings.save_settings({
                "mini_player_pattern": name,
                "mini_player_patterns": {str(self._monitor): name},
            })
        except OSError:
            pass
        self._rebuild_backdrop()

    def _open_gallery(self):
        """Galería de efectos con vista previa; al pulsar uno se aplica aquí mismo."""
        from core.pattern_gallery import PatternGallery

        gallery = getattr(self, "_gallery", None)
        if gallery is None or gallery.window is None or not gallery.window.winfo_exists():
            gallery = self._gallery = PatternGallery(
                self.strip, current=self._pattern, on_pick=self._set_pattern,
                colors=list(self._palette or []) or None,
            )
        gallery.current = self._pattern
        gallery.open()

    def _set_fps(self, value):
        if value not in (0, 60, 30) or value == self._fps_setting:
            return
        self._fps_setting = value
        self._fps = self._target_fps()
        try:
            app_settings.save_settings({"mini_player_fps": value})
        except OSError:
            pass
        self._rebuild_backdrop()

    # --------------------------------------------------------------- PiP ui ---
    def _build_pip(self):
        px = self.px
        shell = self.pip_shell = tk.Frame(
            self.pip, bg=ui_theme.PANEL, highlightbackground=ui_theme.BORDER, highlightthickness=1)
        shell.pack(fill="both", expand=True)
        # Capa de cristal: copia difuminada de lo que hay detrás del panel.
        self.glass = tk.Label(shell, bd=0, highlightthickness=0)
        self.glass.place(x=0, y=0, relwidth=1.0, relheight=1.0)
        self.glass.lower()

        self.cover = tk.Label(shell, bg=ui_theme.SURFACE, bd=0)
        self.cover.place(x=px(10), y=px(10), width=px(58), height=px(58))

        close = self.pip_close = tk.Label(shell, text=self._glyphs["close"], bg=ui_theme.PANEL,
                                          fg=ui_theme.MUTED,
                                          font=self._icon_font(10, scale=px), cursor="hand2")
        close.place(relx=1.0, x=-px(7), y=px(3), anchor="ne")
        close.bind("<Button-1>", lambda _event: self.hide_pip())

        self.title = tk.Label(shell, text="Sin reproducción", bg=ui_theme.PANEL, fg=ui_theme.TEXT,
                              font=("Segoe UI", px(10), "bold"), anchor="center")
        self.title.place(x=px(78), y=px(10), relwidth=1.0, width=-(px(78) + px(24)), height=px(18))
        self.artist = tk.Label(shell, text="Abre YouTube Music en el navegador de Zero",
                               bg=ui_theme.PANEL, fg=ui_theme.MUTED, font=("Segoe UI", px(9)),
                               anchor="center")
        self.artist.place(x=px(78), y=px(29), relwidth=1.0, width=-(px(78) + px(22)), height=px(16))

        self.elapsed = tk.Label(shell, text="0:00", bg=ui_theme.PANEL, fg=ui_theme.MUTED,
                                font=("Segoe UI", px(8)), anchor="w")
        self.elapsed.place(x=px(78), y=px(46), width=px(44), height=px(14))
        self.total = tk.Label(shell, text="0:00", bg=ui_theme.PANEL, fg=ui_theme.MUTED,
                              font=("Segoe UI", px(8)), anchor="e")
        self.total.place(relx=1.0, x=-px(12), y=px(46), width=px(44), height=px(14), anchor="ne")

        self.bar = tk.Canvas(shell, bg=ui_theme.PANEL, height=px(6), highlightthickness=0, bd=0)
        self.bar.place(x=px(78), y=px(62), relwidth=1.0, width=-(px(78) + px(12)), height=px(8))
        self.bar.bind("<ButtonPress-1>", self._bar_press)
        self.bar.bind("<B1-Motion>", self._bar_move)
        self.bar.bind("<ButtonRelease-1>", self._bar_release)

        row = self.pip_row = tk.Frame(shell, bg=ui_theme.PANEL)
        row.place(x=px(8), y=px(80), relwidth=1.0, width=-px(16), height=px(30))
        g = self._glyphs
        size = px(self._icon_size + 1)
        self.back = self._icon(row, g["prev"], lambda: self._send("previous"), size,
                               family=self._icon_family)
        self.play = self._icon(row, g["play"], self._toggle_play, size,
                               family=self._icon_family)
        self.forward = self._icon(row, g["next"], lambda: self._send("next"), size,
                                  family=self._icon_family)
        self.shuffle = self._icon(row, g["shuffle"], lambda: self._send("shuffle"), size,
                                  family=self._icon_family)
        self.like = self._icon(row, g["heart"], lambda: self._send("like"), size,
                               family=self._icon_family)
        self.copy = self._icon(row, g["copy"], self._copy_link, size,
                               family=self._icon_family)
        self.volume_button = self._icon(row, volume_glyph(self._volume, self._icon_theme),
                                        self.toggle_volume_panel, size,
                                        family=self._icon_family)
        for button in (self.back, self.play, self.forward, self.shuffle, self.like,
                       self.volume_button, self.copy):
            button.pack(side="left", padx=(0, px(7)))

        # Volumen vertical: aparece al pulsar «Vol».
        self.volume_panel = tk.Canvas(self.pip_shell, width=px(30), height=px(104),
                                      bg=ui_theme.PANEL, highlightthickness=px(1), bd=0,
                                      highlightbackground=ui_theme.BORDER)
        self.volume_panel.bind("<ButtonPress-1>", self._volume_press)
        self.volume_panel.bind("<B1-Motion>", self._volume_move)
        self.volume_panel.bind("<ButtonRelease-1>", self._volume_release)
        self.volume_panel.bind("<Leave>", lambda _event: self.hide_volume_panel())
        self._volume_open = False

        for widget in (self.cover, self.title, self.artist):
            widget.bind("<ButtonPress-1>", self._start_drag)
            widget.bind("<B1-Motion>", self._drag)

        self._paint_bar(0.0)
        self._set_enabled(False)

    # -------------------------------------------------------------- actions ---
    def _start_drag(self, event):
        self._drag_from = (event.x_root, event.y_root)
        self._drag_origin = (self.pip.winfo_x(), self.pip.winfo_y())

    def _drag(self, event):
        origin = getattr(self, "_drag_origin", None)
        start = getattr(self, "_drag_from", None)
        if origin is None or start is None:
            return
        x = origin[0] + event.x_root - start[0]
        y = origin[1] + event.y_root - start[1]
        self.pip.geometry(f"+{x}+{y}")

    def _toggle_play(self):
        self._send("pause" if self._state.get("playing") else "resume")

    def _copy_link(self):
        video_id = str(self._state.get("id") or "")
        if not video_id:
            self._status_message("No hay una canción para copiar.")
            return
        try:
            import win32clipboard

            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardText(f"https://music.youtube.com/watch?v={video_id}")
            finally:
                win32clipboard.CloseClipboard()
        except Exception:
            self._status_message("No pude copiar el enlace.")
            return
        self._status_message("Enlace copiado.", reset=False)

    def _send(self, action, value=None):
        def work():
            from core.zero_browser import zero_browser

            try:
                reply = zero_browser.request(action, value=value)
            except Exception:
                reply = ("No pude controlar YouTube Music.", "error")
            self._inbox.put(("action", reply))

        self._busy = True
        threading.Thread(target=work, daemon=True, name="zero-mini-action").start()

    # -------------------------------------------------------------- polling ---
    def _tick(self):
        if not self.alive:
            return
        self._update_visibility()
        self._drain()
        if not self._busy:
            self._busy = True
            threading.Thread(target=self._poll, daemon=True, name="zero-mini-poll").start()
        self._job = self.strip.after(POLL_MS, self._tick)

    def _drain(self):
        while True:
            try:
                kind, payload = self._inbox.get_nowait()
            except queue.Empty:
                return
            if kind == "state":
                self._busy = False
                self._apply(payload)
            elif kind == "action":
                self._after_action(payload)
            elif kind == "cover":
                self._set_cover(*payload)
            elif kind == "frames":
                self._set_frames(*payload)
            elif kind == "backdrop":
                self._rebuild_backdrop()
                self._paint_chrome()

    def _paint_chrome(self):
        """El borde de la tarjeta usa el color real de la barra: no se ve el corte."""
        colour = "#%02x%02x%02x" % self._edge
        try:
            self.strip.configure(bg=colour)
            self.strip_canvas.configure(bg=colour)
        except tk.TclError:
            pass

    def _poll(self):
        self._inbox.put(("state", _shared_state()))

    def _apply(self, reply):
        self._busy = False
        if not self.alive:
            return
        message, status = reply if isinstance(reply, tuple) else ("", "error")
        state = {}
        if status == "current" and message:
            try:
                state = json.loads(message)
            except ValueError:
                state = {}
        self._state = state if isinstance(state, dict) else {}
        self._render()

    def _after_action(self, reply):
        self._busy = False
        message, status = reply if isinstance(reply, tuple) else ("", "error")
        if status == "error" and message:
            self._status_message(message)

    # --------------------------------------------------------------- render ---
    def _render(self):
        state = self._state
        title = str(state.get("title") or "").strip()
        playing = bool(state.get("playing"))
        paused = bool(state.get("paused"))
        duration = float(state.get("duration") or 0.0)
        position = float(state.get("position") or 0.0)
        self.title.configure(text=title[:42] if title else "Sin reproducción")
        artist = self._status or str(state.get("artist") or "").strip() or "YouTube Music"
        self._apply_text(title or "Sin reproducción", artist)
        line = str(state.get("artist") or "").strip()
        self.artist.configure(text=self._status or line or "YouTube Music en el navegador de Zero")
        g = self._glyphs
        self.play.configure(text=g["pause"] if playing else g["play"])
        self.strip_canvas.itemconfigure(self.strip_play, text=g["pause"] if playing else g["play"])
        self.like.configure(text=g["heart_on"] if state.get("liked") else g["heart"])
        self.strip_canvas.itemconfigure(self.strip_like,
                                        text=g["heart_on"] if state.get("liked") else g["heart"])
        self.elapsed.configure(text=clock(position))
        self.total.configure(text=clock(duration))
        fraction = (position / duration) if duration > 0 else 0.0
        if self._seeking is not None:
            fraction = self._seeking
        fraction = max(0.0, min(1.0, fraction))
        self._paint_bar(fraction)
        self._paint_strip_bar(fraction)
        self._like = bool(state.get("liked"))
        self._shuffle = bool(state.get("shuffle"))
        volume = state.get("volume")
        if not self._volume_dragging and isinstance(volume, (int, float)):
            self._volume = max(0.0, min(1.0, float(volume) / 100))
            self._paint_volume()
        self._set_enabled(bool(title) and (playing or paused))
        self._load_cover(str(state.get("art") or ""))

    def _set_enabled(self, enabled):
        self._enabled = enabled
        state = "normal" if enabled else "disabled"
        text = ui_theme.TEXT if enabled else ui_theme.MUTED
        for button in (self.back, self.play, self.forward, self.copy):
            button.configure(state=state, fg=text, disabledforeground=ui_theme.MUTED)
        liked = ui_theme.SIGNAL if self._like else text
        self.like.configure(state=state, fg=liked, disabledforeground=ui_theme.MUTED)
        shuffled = ui_theme.ACCENT if self._shuffle else text
        self.shuffle.configure(state=state, fg=shuffled, disabledforeground=ui_theme.MUTED)
        canvas = self.strip_canvas
        for key, item in self._strip_buttons.items():
            colour = self._strip_button_colour() if enabled else ui_theme.MUTED
            if key == "like" and self._like:
                colour = ui_theme.SIGNAL
            elif key == "shuffle" and self._shuffle:
                colour = ui_theme.ACCENT
            canvas.itemconfigure(item, fill=colour)
        canvas.itemconfigure(self.strip_open, fill=text)
        # El volumen siempre se puede tocar: su icono no se apaga.
        canvas.itemconfigure(self.strip_volume, fill=self._strip_button_colour()
                             if enabled else ui_theme.MUTED)

    def _paint_bar(self, fraction):
        width = max(1, self.bar.winfo_width())
        height = max(1, self.bar.winfo_height())
        middle = height / 2
        radius = max(3, self.px(3))
        track, progress = self._bar_colours()
        self.bar.delete("all")
        self.bar.create_line(0, middle, width, middle, fill=track,
                             width=self.px(3), capstyle="round")
        # El tirador se dibuja siempre: antes desaparecía cuando la posición era 0.
        point = min(max(width * fraction, radius), max(radius, width - radius))
        if fraction > 0:
            self.bar.create_line(0, middle, point, middle, fill=progress,
                                 width=self.px(3), capstyle="round")
        self.bar.create_oval(
            point - radius, middle - radius, point + radius, middle + radius,
            fill=progress if fraction > 0 else ui_theme.MUTED, outline="",
        )

    def _bar_colours(self):
        """Carril y avance con los colores del álbum."""
        track, progress = album_backdrop.palette_colors(self._palette)
        return "#%02x%02x%02x" % track, "#%02x%02x%02x" % progress

    def _paint_strip_bar(self, fraction):
        s = self.s
        canvas = self.strip_canvas
        track, progress = self._bar_colours()
        canvas.coords(self.strip_bar_track, 0, s(46), self._strip_width, s(46))
        canvas.itemconfigure(self.strip_bar_track, fill=track, width=max(1, s(2)))
        width = max(1, self._strip_width * fraction)
        canvas.coords(self.strip_bar, 0, s(46), width, s(46))
        # Sin avance no se dibuja el punto de la esquina: el carril ya se ve.
        canvas.itemconfigure(self.strip_bar, state="normal" if fraction > 0 else "hidden",
                             fill=progress, width=max(1, s(2)))

    def _bar_fraction(self, event):
        width = max(1, self.bar.winfo_width())
        return max(0.0, min(1.0, event.x / width))

    def _bar_press(self, event):
        self._seeking = self._bar_fraction(event)
        self._paint_bar(self._seeking)

    def _bar_move(self, event):
        if self._seeking is None:
            return
        self._seeking = self._bar_fraction(event)
        self._paint_bar(self._seeking)
        self.elapsed.configure(text=clock(seek_seconds(self._seeking, self._state.get("duration"))))

    def _bar_release(self, event):
        if self._seeking is None:
            return
        fraction = self._bar_fraction(event)
        self._seeking = None
        self._send("seek", seek_seconds(fraction, self._state.get("duration") or 0))

    def _status_message(self, message, *, reset=True):
        self._status = message
        self.artist.configure(text=message)
        self._set_line("artist", message, self._artist_font, self.strip_artist,
                       self.strip_artist_next, self._artist_y, ui_theme.MUTED)
        if self._status_job is not None:
            try:
                self.strip.after_cancel(self._status_job)
            except tk.TclError:
                pass
        self._status_job = self.strip.after(2500, self._clear_status) if reset else None

    def _clear_status(self):
        self._status_job = None
        self._status = ""
        self._render()

    # ------------------------------------------------------------- backdrop ---
    def _paint_static_backdrop(self):
        colors = [(32, 62, 66), (17, 24, 24)]
        frame = album_backdrop.frame_image(
            colors, (self._strip_width, self._bar_height), 0.0, "fijo", self._edge)
        self._paint_backdrop(frame)
        self._edge_frames = [self._edge_image(frame)]
        self._index = 0
        self._paint_feathers(0)

    def _paint_backdrop(self, image):
        self._static_photo = ImageTk.PhotoImage(image, master=self.strip)
        self.strip_canvas.itemconfigure(self._bg_item, image=self._static_photo)
        self.strip_canvas.tag_lower(self._bg_item)

    def _set_cover(self, small, large, url, source=None):
        if url != self._cover_url or not self.alive:
            return
        self._cover_image = source
        try:
            self._photo = ImageTk.PhotoImage(small, master=self.strip)
            self._photo_pip = ImageTk.PhotoImage(large, master=self.pip)
            self.strip_canvas.itemconfigure(self.strip_cover, image=self._photo)
            self.cover.configure(image=self._photo_pip)
        except tk.TclError:
            self._photo = self._photo_pip = None
        self._rebuild_backdrop()

    def _frame_count(self):
        """Fotogramas del bucle: a poca velocidad hacen falta más para no dar tirones."""
        try:
            speed = max(0.2, float(self._speed))
        except (TypeError, ValueError):
            speed = 1.0
        return max(24, min(FRAME_CAP, round(max(24, self._fps) / speed)))

    def _advance_speed(self):
        """Vueltas por segundo que avanza el bucle, ya con la reacción al sonido."""
        speed = float(self._speed)
        if self._reactive:
            # En silencio nunca baja de 0,8×: si frenase más habría que estirar
            # tanto el turno que la animación se vería a tirones.
            speed *= 0.8 + 1.0 * min(1.0, self._level.value * 2.0 * self._gain)
        return max(0.02, speed)

    def _frame_interval(self, advance=None):
        """Milisegundos por turno: lo justo para avanzar un fotograma, no más.

        Si se avanza menos de un fotograma por turno, se repiten fotogramas y el
        movimiento se ve a tirones (justo lo que pasaba a velocidad baja).
        """
        count = max(1, len(self._frames) or self._frame_count())
        advance = self._advance_speed() if advance is None else advance
        ideal = 1000.0 / (count * max(0.02, advance))
        ceiling = 1000.0 / max(24, self._fps)
        return int(round(min(200.0, max(ceiling, ideal))))

    def _rebuild_backdrop(self):
        """Prepara el fondo animado sin reiniciar el bucle si nada cambió."""
        image = self._cover_image
        colors = (album_backdrop.dominant_colors(image) if image is not None
                  else [(32, 62, 66), (17, 24, 24)])
        count = 1 if self._pattern == "fijo" else self._frame_count()
        fingerprint = (tuple(colors), self._pattern, self._fps, self._strip_width,
                       self._edge, count)
        if fingerprint == self._fingerprint and self._frames:
            return
        self._fingerprint = fingerprint
        self._palette = list(colors)
        self._paint_pip_colours()
        self._paint_bar(self._seeking if self._seeking is not None else self._bar_value())
        self._paint_strip_bar(self._bar_value())
        stamp = self._fingerprint
        size = (self._strip_width, self._bar_height)
        pattern, edge = self._pattern, self._edge

        def work():
            try:
                frames = album_backdrop.frames(colors, size, pattern, count=count, edge=edge)
            except Exception:
                # Nunca dejar la tarjeta congelada: si un patrón falla, degradado fijo.
                frames = album_backdrop.frames(colors, size, "fijo", count=1, edge=edge)
            self._inbox.put(("frames", (stamp, frames)))

        threading.Thread(target=work, daemon=True, name="zero-mini-backdrop").start()

    def _set_frames(self, stamp, frames):
        if stamp != self._fingerprint or not self.alive:
            return
        try:
            self._frames = [ImageTk.PhotoImage(frame, master=self.strip) for frame in frames]
        except tk.TclError:
            self._frames = []
            return
        # De los fotogramas solo se guardan las dos columnas de los extremos: es
        # lo único que necesitan los fundidos, y así no se duplica la memoria.
        self._edge_frames = [self._edge_image(frame) for frame in frames]
        # Los fundidos siguen al fotograma que toca: si no, saltan al primero.
        self._index = (int(self._phase * len(self._edge_frames)) % len(self._edge_frames)
                       if self._edge_frames else 0)
        self._static_edges = self._edges_are_static(self._edge_frames)
        self._paint_feathers(self._index)
        if self._pattern == "fijo":
            # Sin movimiento no hace falta temporizador: cero CPU de animación.
            try:
                self.strip_canvas.itemconfigure(self._bg_item, image=self._frames[0])
            except tk.TclError:
                pass
            return
        # El bucle continúa donde iba: sin saltos al cambiar de canción o de ajustes.
        self._start_frames()

    def _start_frames(self):
        self._stop_frames()
        if not self._frames or self._pattern == "fijo" or not self._strip_shown:
            return
        interval, advance = self._next_step()
        self._frame_job = self.strip.after(interval, lambda: self._animate(interval, advance))

    def _idle(self):
        """Sin canción el fondo solo decora: se anima despacio y no gasta CPU."""
        return not str(self._state.get("title") or "").strip()

    def _next_step(self, advance=None):
        """Intervalo y avance del próximo turno: siempre un fotograma por turno.

        Sin canción el bucle va más despacio (menos CPU) repartiendo ese tiempo
        en el avance, así que sigue avanzando un fotograma por turno y no se ve
        a saltos.
        """
        advance = self._advance_speed() if advance is None else advance
        interval = self._frame_interval(advance)
        if not self._idle():
            return interval, advance
        factor = max(1.0, IDLE_MS / max(1.0, float(interval)))
        return int(round(interval * factor)), advance / factor

    def _stop_frames(self):
        job, self._frame_job = self._frame_job, None
        if job is not None:
            try:
                self.strip.after_cancel(job)
            except tk.TclError:
                pass

    def _animate(self, interval, advance=None):
        self._stop_frames()
        if not self.alive or not self._frames:
            return
        if advance is None:
            advance = self._advance_speed()
        if self._strip_shown:
            self._phase = (self._phase + advance * interval / 1000.0) % 1.0
            index = int(self._phase * len(self._frames)) % len(self._frames)
            self._index = index
            try:
                self.strip_canvas.itemconfigure(self._bg_item, image=self._frames[index])
            except tk.TclError:
                return
            self._pulse_alpha()
            # Con los bordes limpios los fundidos son idénticos en todo el bucle:
            # repintarlos en cada fotograma era la mitad del trabajo por nada.
            if not self._static_edges:
                self._paint_feathers(index)
        # El turno se recalcula con el sonido de ahora: siempre un fotograma por
        # turno, así el movimiento nunca se ve a tirones por repetir fotogramas.
        interval, advance = self._next_step(advance)
        self._frame_job = self.strip.after(interval, lambda: self._animate(interval, advance))

    # --------------------------------------------------------------- covers ---
    def _load_cover(self, url):
        if not url or url == self._cover_url:
            return
        self._cover_url = url
        self._photo = None
        self._photo_pip = None
        self._cover_image = None
        self.strip_canvas.itemconfigure(self.strip_cover, image="")
        self.cover.configure(image="")
        strip_side = self.s(36)
        pip_side = self.px(58)

        def work():
            try:
                response = httpx.get(url, timeout=6, follow_redirects=True,
                                     headers={"User-Agent": "Zero/1.0"})
                response.raise_for_status()
                with Image.open(BytesIO(response.content)) as image:
                    image = image.convert("RGB")
                    # Recorte cuadrado centrado: así la portada nunca sale cortada.
                    side = min(image.width, image.height)
                    left = (image.width - side) // 2
                    top = (image.height - side) // 2
                    square = image.crop((left, top, left + side, top + side))
                    small = square.resize((strip_side, strip_side), Image.Resampling.LANCZOS)
                    large = square.resize((pip_side, pip_side), Image.Resampling.LANCZOS)
                    source = square.copy()
            except Exception:
                return
            self._inbox.put(("cover", (small, large, url, source)))

        threading.Thread(target=work, daemon=True, name="zero-mini-cover").start()
