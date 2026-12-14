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
import re
import threading
import time
import tkinter as tk
from ctypes import wintypes
from io import BytesIO
from tkinter import font as tkfont

import httpx
from PIL import Image, ImageDraw, ImageEnhance, ImageTk

from core import album_backdrop, app_settings, layered_window, ui_layout, ui_theme
from core.window_state import remember

STRIP_HEIGHT = 48
STRIP_WIDTH = 620
PIP_WIDTH, PIP_HEIGHT = 360, 170
POLL_MS = 700
# Volumen: se manda el último nivel sin esperar al navegador, con un mínimo
# entre envíos para no inundar el canal y una tregua para que la lectura del
# estado (que llega con retraso) no devuelva el deslizador atrás.
VOLUME_MIN_INTERVAL = 0.03
VOLUME_GRACE = 0.9
GUARD_MS = 50
ALPHA_MS = 140
IDLE_SPEED_FACTOR = 0.5
AUDIO_SPEED_FLOOR = 0.02
# La tarjeta PiP dibuja su fondo al vuelo, a los fps del monitor: solo guarda
# una copia. El color clave marca las esquinas redondeadas como transparentes.
PIP_KEY = "#030508"
PIP_KEY_RGB = (3, 5, 8)
# Clave para las esquinas redondeadas de la barra de tareas (ajuste opcional).
STRIP_KEY = "#020304"
STRIP_KEY_RGB = (2, 3, 4)
MARQUEE_MS = 90
MARQUEE_TICK_MS = 16
MARQUEE_HOLD = 6
# La tarjeta se redimensiona arrastrando su filo: mismos límites que el ajuste.
PIP_SCALE_MIN, PIP_SCALE_MAX = 0.6, 1.6
RESIZE_CURSORS = ("size_nwse", "size_nesw", "size_we", "size_ns")
# Tamaños de texto en unidades del diseño: se escalan con el DPI y el ajuste de
# tamaño. El título manda y el autor queda como segunda línea.
STRIP_TITLE_SIZE = 11
STRIP_ARTIST_SIZE = 8
PIP_TITLE_SIZE = 12
PIP_ARTIST_SIZE = 9
PIP_TIME_SIZE = 8
# Cambio de canción: el fondo, la portada y los degradados se funden para que
# no haya un salto seco de color. Se repinta cada FADE_MS mientras dura.
TRANSITION_S = 0.5
FADE_MS = 30
# Tras cambiar de canción el navegador puede repetir la posición anterior
# durante uno o dos sondeos: la barra se queda en cero hasta que la lectura
# baja de verdad o pasa esta tregua.
NEW_SONG_GRACE = 1.5
TRACK_END_GRACE = 0.75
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
# Cyberpunk: geometría limpia en cian de neón. Los triángulos dobles, los
# rombos y los bloques macizos se veían como cajas sueltas, así que ahora usa
# los glifos de transporte de Windows y un altavoz de verdad.
_CYBER_GLYPHS = {
    "prev": "\u23ee", "play": "\u25b6", "pause": "\u23f8", "next": "\u23ed",
    "shuffle": "\u21c4", "heart": "\u2661", "heart_on": "\u2665", "copy": "\u29c9",
    "open": "\u2922", "close": "\u2715", "gallery": "\u25a6",
    "volume": GLYPH_VOLUME,
}
_VOLUME_SPEAKERS = ("\U0001F508", "\U0001F509", "\U0001F50A")
_GLYPH_SPEAKER_OFF = "\U0001F507"
ICON_THEMES = {
    "fluent": {"label": "Fluent (Windows)", "size": 12, "step": 27, "colour": None,
               "glyphs": _FLUENT_GLYPHS, "volume": "steps", "bold": False},
    "cyber": {"label": "Cyberpunk", "size": 11, "step": 29, "colour": "#6ff3ff",
              "glyphs": _CYBER_GLYPHS, "volume": "speakers", "bold": False},
    "clasico": {"label": "Clásico", "size": 11, "step": 27, "colour": None,
                "glyphs": _SYMBOL_GLYPHS, "volume": "steps", "bold": False},
}
ICON_THEME_KEYS = tuple(ICON_THEMES)
# El altavoz sale de la fuente de iconos de Windows: en los temas de símbolos
# Windows lo sustituye por otro y el dibujo queda unos píxeles alto respecto a
# la fila, así que se baja esta fracción del tamaño de la letra para nivelarlo.
VOLUME_LIFT = 0.22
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
    """Icono de volumen según el nivel (altavoz propio en el juego cyberpunk)."""
    theme = theme if theme in ICON_THEMES else "fluent"
    if ICON_THEMES[theme]["volume"] == "speakers":
        if level is None:
            return _VOLUME_SPEAKERS[1]
        if level <= 0.001:
            return _GLYPH_SPEAKER_OFF
        if level < 0.34:
            return _VOLUME_SPEAKERS[0]
        if level < 0.67:
            return _VOLUME_SPEAKERS[1]
        return _VOLUME_SPEAKERS[2]
    if level is None:
        return GLYPH_VOLUME
    if level <= 0.001:
        return GLYPH_MUTE
    for limit, glyph in GLYPH_VOLUME_STEPS:
        if level < limit:
            return glyph
    return GLYPH_VOLUME


def mix_colour(first, second, amount):
    """Mezcla dos colores RGB: 0 devuelve el primero y 1 el segundo."""
    amount = max(0.0, min(1.0, float(amount)))
    return tuple(round(a + (b - a) * amount) for a, b in zip(first, second))


def accent_from_palette(colors):
    """Color de acento sacado de la portada: con cuerpo y legible sobre el fondo."""
    best = None
    best_score = -1.0
    for colour in colors or ():
        spread = (max(colour) - min(colour)) / 255.0
        light = (0.299 * colour[0] + 0.587 * colour[1] + 0.114 * colour[2]) / 255.0
        score = spread * 0.65 + light * 0.35
        if score > best_score:
            best, best_score = tuple(colour), score
    if best is None:
        return None
    accent = mix_colour(best, (255, 255, 255), 0.42)
    # Que nunca quede apagado sobre el fondo oscuro del reproductor.
    while sum(accent) < 420:
        accent = mix_colour(accent, (255, 255, 255), 0.2)
    return "#%02x%02x%02x" % accent


def animation_speed(base, *, playing=True, reactive=False, level=0.0, gain=1.0):
    """Velocidad de la fase: base + reacción al sonido, sin superar 1×.

    El refuerzo del audio escala con la base para que 0,01× siga siendo más
    lento que 0,2×; el pequeño suelo mantiene la reacción visible a baja
    velocidad sin que el sonido invierta el orden.
    """
    base = min(1.0, max(0.01, float(base)))
    if not playing:
        return base * IDLE_SPEED_FACTOR
    speed = base
    if reactive:
        level = min(1.0, max(0.0, float(level)) * 2.0 * max(0.0, float(gain)))
        speed += (base + AUDIO_SPEED_FLOOR) * 1.2 * level
    return min(1.0, speed)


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


def _timer_resolution(high):
    """Pide a Windows temporizadores de 1 ms (o los devuelve a como estaban).

    Sin esto, `after(10)` no despierta antes de ~15,6 ms y la animación se queda
    en la mitad de los fps del monitor.
    """
    if os.name != "nt":
        return
    try:
        winmm = ctypes.windll.winmm
        if high:
            winmm.timeBeginPeriod(1)
        else:
            winmm.timeEndPeriod(1)
    except (AttributeError, OSError):
        pass


def mix_image(first, second, amount):
    """Funde dos imágenes del mismo tamaño (0 = la primera, 1 = la segunda)."""
    amount = max(0.0, min(1.0, float(amount)))
    if amount >= 1.0 or first.size != second.size:
        return second
    if amount <= 0.0:
        return first
    if first.mode == second.mode:
        # Mismo modo: se funde tal cual, con el alfa si lo llevan (portadas).
        return Image.blend(first, second, amount)
    return Image.blend(first.convert("RGB"), second.convert("RGB"), amount)


def rounded_mask(size, radius, *, smooth=False):
    """Máscara de esquinas redondeadas con el arco afinado al píxel.

    El arco se calcula a 4× y se reduce, así el borde sigue la circunferencia y
    no la escalera de píxeles que dibuja `rounded_rectangle` a tamaño real. Con
    `smooth` se queda el degradado del borde (para imágenes con alfa); si no, se
    deja en 0/255, que es lo que necesita el color clave de las ventanas.
    """
    width, height = size
    scale = 4
    radius = max(1, min(int(radius), min(width, height) // 2))
    mask = Image.new("L", (width * scale, height * scale), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, width * scale - 1, height * scale - 1), radius=radius * scale, fill=255)
    mask = mask.resize((width, height), Image.Resampling.LANCZOS)
    if smooth:
        return mask
    return mask.point(lambda value: 255 if value >= 120 else 0)


# Varias barras (una por monitor) comparten la misma consulta al navegador.
_STATE_LOCK = threading.Lock()
_STATE_CACHE = {"at": 0.0, "reply": None}


def _forget_state():
    """Tira la copia compartida: hace falta el estado de ahora mismo."""
    _STATE_CACHE["at"] = 0.0
    _STATE_CACHE["reply"] = None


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
_WS_EX_NOACTIVATE = 0x08000000
_WS_EX_TRANSPARENT = 0x00000020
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
    "orbita": "Órbita", "triangulos": "Triángulos", "rombos": "Rombos",
    "hexagonos_huecos": "Hexágonos huecos", "estrellas_forma": "Estrellas de formas",
    "cruces": "Cruces", "engranajes": "Engranajes", "arcos": "Arcos",
    "espirales": "Espirales", "cuadrados_huecos": "Cuadrados huecos",
    "pentagonos": "Pentágonos", "octogonos": "Octógonos", "flechas": "Flechas",
    "zigzag": "Zigzag", "corazones": "Corazones", "hojas": "Hojas",
    "ondas_cuadradas": "Ondas cuadradas", "ladrillos": "Ladrillos",
    "mosaico": "Mosaico", "piramides": "Pirámides", "orbes": "Orbes",
    "fijo": "Fijo",
}
_PATTERN_GROUPS = (
    ("Partículas", ("particulas", "burbujas", "estrellas", "bokeh", "lluvia", "meteoros",
                    "petalos", "torbellino", "constelacion")),
    ("Formas", ("orbitas", "confeti", "cuadros", "malla", "tunel_luz", "anillos", "olas_2d",
                "hexagonos", "cubos", "tunel_cuadros", "triangulos", "rombos",
                "hexagonos_huecos", "pentagonos", "octogonos", "cuadrados_huecos",
                "ladrillos", "mosaico")),
    ("Ondas", ("plasma", "cintas", "nodos", "ondas_sonoras", "rejilla", "espectro",
               "zigzag", "ondas_cuadradas", "espirales")),
    ("Brillos", ("chispas_viajeras", "destellos", "rayos", "barrido", "cometa", "destello",
                 "chispas", "eco", "orbita", "serpiente", "estrellas_forma", "arcos", "orbes")),
    ("Suaves", ("aurora", "onda", "marea", "olas", "vapor", "velo", "hojas")),
    ("Pulsos", ("pulso", "latido", "neon", "parpadeo", "giro", "corazones", "flechas")),
    ("Formas clásicas", ("diagonal", "cortina", "tunel", "rebote", "espiral", "pendulo",
                         "cascada", "engranajes", "cruces", "piramides")),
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
    """Estado de la sesión que informa Windows (3 = juego D3D en exclusiva)."""
    if os.name != "nt":
        return 0
    try:
        import ctypes

        state = ctypes.c_int()
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
            return 0
        return int(state.value)
    except (AttributeError, OSError, ValueError):
        return 0


def foreground_is_fullscreen(own=()):
    """True si la app en primer plano ocupa todo su monitor (juego, vídeo…)."""
    if os.name != "nt":
        return False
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
    # Un juego D3D en pantalla completa exclusiva no expone una ventana con la
    # geometría del monitor (D3DProxyWindow se queda con un rectángulo interno),
    # así que la comprobación por tamaño nunca lo detectaba y la barra dejaba de
    # ponerse pequeña. Windows sí lo informa, y solo mientras ese juego está
    # delante: al cambiar de ventana el estado vuelve a 0.
    if _shell_fullscreen() == 3:
        return True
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
    # Algunos juegos sin bordes dejan un par de píxeles de margen o usan una
    # resolución ligeramente distinta: un 1 % de tolerancia evita que dejen de
    # contar como pantalla completa (y que la barra les robe el foco).
    margin_x = max(4, (view.right - view.left) // 100)
    margin_y = max(4, (view.bottom - view.top) // 100)
    return (rect.left <= view.left + margin_x and rect.top <= view.top + margin_y
            and rect.right >= view.right - margin_x
            and rect.bottom >= view.bottom - margin_y)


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
        self._bg_photo = None
        # Fondos dibujados al vuelo: escena del patrón + el fondo anterior para
        # fundirlo cuando cambia la canción.
        self._strip_scene = None
        self._strip_colors = []
        self._strip_pattern = "fijo"
        self._strip_dims = None
        self._strip_old = None
        self._strip_old_frame = None
        self._last_frame = None
        self._edge_key = None
        self._fade_at = 0.0
        self._pip_old = None
        self._pip_old_frame = None
        self._pip_fade_at = 0.0
        self._cover_old = None
        self._cover_small = None
        self._cover_large = None
        self._cover_at = 0.0
        self._fade_job = None
        self._drain_job = None
        self._song_key = None
        self._seen_song = False
        self._fresh_until = 0.0
        self._awaiting_next = False
        self._last_position = 0.0
        self._seek_grace_until = 0.0
        self._rounded = app_settings.mini_player_rounded()
        self._rounded_ready = False
        self._x_setting = app_settings.mini_player_x()
        self._strip_mask = None
        self._strip_card = None
        self._strip_radius_used = 0
        self._wings = None
        self._wings_shown = False
        self._wings_failed = False
        self._phase = 0.0
        self._last_anim_at = 0.0
        self._fingerprint = None
        self._frame_job = None
        self._tick_deadline = None
        self._high_timer = False
        self._job = None
        self._topmost_job = None
        self._foreground_hook = None
        self._over_fullscreen_active = False
        self._hook_callback = None
        self._hook_failed = False
        self._guard_handles = []
        self._alpha_stamp = 0.0
        self._marquees = {"title": {}, "artist": {}}
        self._marquee_job = None
        self._marquee_last = 0.0
        self._title_y, self._artist_y = 14, 32
        self._palette = [(32, 62, 66), (17, 24, 24)]
        self._volume = None
        self._volume_dragging = False
        # El nivel se manda al navegador mientras se arrastra, no al soltar.
        self._volume_target = None
        self._volume_sending = False
        self._volume_grace = 0.0
        self._volume_error = ""
        self._volume_lock = threading.Lock()
        self._seeking_bar = False
        self._menu_open = False
        self._pip_scene = None
        self._pip_colors = [(32, 62, 66), (17, 24, 24)]
        self._pip_pattern = "fijo"
        self._pip_dims = None
        self._pip_mask = None
        self._pip_card = None
        self._pip_photo = None
        self._pip_handle = 0
        self._pip_scale = app_settings.mini_player_pip_scale() / 100.0
        self._resize_edges = None
        self._resize_start = None
        self._pip_scale_start = None
        self._inbox = queue.Queue()
        self._icon_theme = app_settings.mini_player_icons()
        self._apply_icon_theme(self._icon_theme)
        self._strip_shown = False
        self._alpha = 1.0
        self._opacity_percent = app_settings.mini_player_opacity()
        self._pattern = app_settings.mini_player_pattern(self._monitor)
        self._fps_setting = app_settings.mini_player_fps()
        self._speed = app_settings.mini_player_speed()
        self._text_speed = app_settings.mini_player_text_speed()
        self._text_scale = app_settings.mini_player_text_scale()
        self._marquee_ms = self._marquee_interval()
        self._width_setting = app_settings.mini_player_width(self._monitor)
        self._full_strip_width = 0
        self._compact_fullscreen = False
        self._reactive = app_settings.mini_player_reactive()
        self._gain = app_settings.mini_player_audio_gain()
        self._level = _AudioLevel()
        self._edge = (32, 32, 32)
        self._fps = self._target_fps()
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
        # Las esquinas redondeadas de la tarjeta se recortan con este color.
        try:
            self.pip.attributes("-transparentcolor", PIP_KEY)
        except tk.TclError:
            pass
        self._build_strip()
        self._build_pip()
        self._build_strip_volume()
        self._apply_rounded(self._rounded)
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
        self._set_high_timer(True)
        self._set_feathers_visible(True)
        threading.Thread(target=self._sample_taskbar, daemon=True, name="zero-mini-bar").start()
        self._tick()
        self._start_topmost()
        self._apply_mouse_passthrough(self._over_fullscreen_active)

    # ------------------------------------------------------------ geometry ---
    def px(self, value):
        return max(1, round(value * self._factor))

    def s(self, value):
        return max(1, round(value * self._bar_height / 48))

    def _pip_px(self, value):
        """Medida de la tarjeta PiP: escala del monitor y tamaño elegido."""
        return max(1, round(value * self._factor * self._pip_scale))

    def _text_px(self, value):
        """Tamaño del texto de la barra, escalado por el ajuste de tamaño."""
        return max(5, round(self.s(value) * self._text_scale / 100.0))

    def _marquee_interval(self):
        """Milisegundos por paso del carrusel según la velocidad elegida."""
        return max(20, round(MARQUEE_MS * 100 / max(10, self._text_speed)))

    def _apply_text_scale(self):
        """Aplica el tamaño de texto nuevo y vuelve a medir el carrusel."""
        try:
            self._title_font.configure(size=-self._text_px(STRIP_TITLE_SIZE))
            self._artist_font.configure(size=-self._text_px(STRIP_ARTIST_SIZE))
            self._pip_title_font.configure(size=self._text_pt(PIP_TITLE_SIZE))
            self._pip_artist_font.configure(size=self._text_pt(PIP_ARTIST_SIZE))
            self._pip_time_font.configure(size=self._text_pt(PIP_TIME_SIZE))
        except tk.TclError:
            return
        self._render()

    def _scale_pip_layout(self, ratio):
        """Reescala lo que ya está dibujado en la tarjeta.

        Arrastrar el filo mueve y estira todos los elementos de golpe (el lienzo
        de Tk sabe escalar sus elementos), así que no hay que rehacer el lienzo
        a cada paso: solo las fuentes, las imágenes y el panel de volumen, que
        no se escalan solos.
        """
        canvas = self.pip_canvas
        px = self._pip_px
        try:
            canvas.scale(0, 0, ratio, ratio)
            self._pip_cover_x, self._pip_cover_y = px(12), px(32)
            self._pip_cover_side = px(106)
            self._pip_text_x = px(130)
            self._pip_text_width = px(PIP_WIDTH) - self._pip_text_x - px(12)
            self._pip_title_width = self._pip_text_width - px(26)
            self._pip_bar_rect = (self._pip_text_x, px(84),
                                  px(PIP_WIDTH) - px(12), px(100))
            self._pip_title_font.configure(size=self._text_pt(PIP_TITLE_SIZE))
            self._pip_artist_font.configure(size=self._text_pt(PIP_ARTIST_SIZE))
            self._pip_time_font.configure(size=self._text_pt(PIP_TIME_SIZE))
            canvas.itemconfigure(self._pip_cover_note, font=("Segoe UI Symbol", px(34)))
            canvas.itemconfigure(self.pip_close, font=self._icon_font(10, scale=px))
            for item in self._pip_buttons.values():
                canvas.itemconfigure(item, font=self._pip_icon_font())
            canvas.configure(width=px(PIP_WIDTH), height=px(PIP_HEIGHT))
            self.volume_panel.configure(width=px(30), height=px(104))
        except tk.TclError:
            return
        if self._volume_open:
            self.hide_volume_panel()

    def _apply_pip_scale(self, percent, position=None, *, settle=True):
        """Cambia el tamaño de la tarjeta sin reiniciar: se rehace su lienzo."""
        anchor = position if position is not None else (
            self._pip_position() if self.pip_visible else None)
        ratio = (percent / 100.0) / self._pip_scale
        self._pip_scale = max(0.5, min(2.0, percent / 100.0))
        self._pip_photo = None
        self._pip_mask = None
        self._pip_card = None
        if not settle:
            # Arrastrando el filo: se reescala lo que ya hay en el lienzo.
            self._scale_pip_layout(ratio)
        else:
            try:
                for child in self.pip.winfo_children():
                    child.destroy()
            except tk.TclError:
                return
            self._build_pip()
        self._place_pip(anchor)
        self._build_pip_scene(self._palette, self._pattern)
        self._retile_cover()
        self._paint_pip_colours()
        self._render()
        if not settle:
            # Sin forzar el repintado: el bucle de eventos lo hace y se ahorran
            # varios milisegundos por paso.
            return
        # Al cambiar el tamaño, Tk reaplica la geometría anterior: se coloca otra
        # vez con el tamaño ya aplicado para que no salte ni se meta bajo la barra.
        self.pip.update_idletasks()
        self._place_pip(anchor)

    def _retile_cover(self):
        """Vuelve a escalar la portada al tamaño actual de la tarjeta."""
        # Con otro tamaño la portada anterior ya no encaja: no se funde.
        self._cover_old = None
        if self._cover_image is None:
            return
        try:
            large = self._rounded_cover(self._cover_image, self._pip_cover_side)
            self._cover_large = large
            self._photo_pip = ImageTk.PhotoImage(large, master=self.pip)
            self.pip_canvas.itemconfigure(self.pip_cover, image=self._photo_pip)
            self.pip_canvas.itemconfigure(self._pip_cover_card, state="hidden")
            self.pip_canvas.itemconfigure(self._pip_cover_note, state="hidden")
        except tk.TclError:
            pass

    def _text_pt(self, value):
        """Tamaño en puntos para las etiquetas del PiP."""
        return max(6, round(self._pip_px(value) * self._text_scale / 100.0))

    def _pip_size(self):
        """Tamaño de la tarjeta según la escala elegida."""
        return (self._pip_px(PIP_WIDTH), self._pip_px(PIP_HEIGHT))

    def _measure(self):
        rects = ui_layout.monitor_rects()
        index = self._monitor if 0 <= self._monitor < len(rects) else 0
        area = rects[index]["work"]
        full = rects[index]["rect"]
        screen_width = full[2]
        screen_bottom = full[3]
        taskbar = max(0, screen_bottom - area[3])
        # Cada monitor tiene su escala: en uno al 125 % la barra ocuparía los
        # mismos píxeles lógicos que en el principal solo si se aplica su DPI.
        self._factor = (ui_layout.monitor_dpi(index) / 96.0) * app_settings.ui_scale() / 100.0
        self._bar_height = taskbar or round(STRIP_HEIGHT * self._factor)
        self._strip_width = max(320, self.px(self._width_setting))
        self._full_strip_width = self._strip_width
        self._feather_px = max(28, self.px(FEATHER_WIDTH))
        self._area = area
        self._screen_width = screen_width
        self._screen_bottom = screen_bottom

    def _place_strip(self):
        # El fundido necesita sitio; con las esquinas redondeadas no hay fundido,
        # así que la barra se queda a 12 px del borde como siempre.
        if self._x_setting >= 0:
            inset = self._x_setting
        elif self._rounded:
            inset = self.px(12)
        else:
            inset = max(self.px(12), self._feather_px)
        limit = max(self._area[0], self._area[2] - self._strip_width)
        self._strip_x = min(self._area[0] + max(0, inset), limit)
        y = self._screen_bottom - self._bar_height
        self.strip.geometry(f"{self._strip_width}x{self._bar_height}+{self._strip_x}+{y}")
        # La barra puede caer en un monitor con otra frecuencia: hasta ahora
        # _fps se había medido antes de crear la ventana (monitor principal).
        self._fps = self._target_fps()
        self._place_wings()

    def _place_pip(self, position=None):
        """Coloca la tarjeta en la posición guardada o en la que se le pase."""
        width, height = self._pip_size()
        if position is None:
            saved = app_settings.window_geometry("mini_pip")
            position = (saved[2], saved[3]) if saved else None
        if position is not None:
            _, _, x, y = ui_layout.clamp_rect(width, height, position[0], position[1],
                                              self._area, 0)
        else:
            x = self._area[0] + self.px(12)
            y = self._screen_bottom - self._bar_height - height - self.px(8)
        self.pip.geometry(f"{width}x{height}+{x}+{y}")

    # ------------------------------------------------------------- fundido ---
    def _wing_extent(self):
        """Franjas del fundido recortadas al monitor: nunca invaden el vecino."""
        if self._rounded:
            # La barra ya acaba en curva: un degradado pegado a la curva se vería
            # como un escalón, así que no se pinta.
            return 0, 0
        left = max(0, min(self._feather_px, self._strip_x - self._area[0]))
        right = max(0, min(self._feather_px,
                           self._area[2] - self._strip_x - self._strip_width))
        return left, right

    def _wing_origin(self):
        """Esquina de la franja única que pinta los dos degradados y el hueco."""
        left, _right = self._wing_extent()
        return (self._strip_x - left, self._screen_bottom - self._bar_height)

    def _wing_width(self):
        left, right = self._wing_extent()
        return left + self._strip_width + right

    def _ensure_wings(self):
        """Una sola ventana con alfa por píxel: los dos fundidos a la vez.

        Con una sola ventana no puede pasar que se vea una franja sin la otra.
        """
        if self._wings_failed or not self.alive:
            return
        width = self._wing_width()
        if self._wings is not None:
            if self._wings.width == width:
                return
            # El ancho de la tarjeta cambió: la franja se rehace a la medida.
            self._wings.close()
            self._wings = None
            self._wings_shown = False
        x, y = self._wing_origin()
        try:
            wings = layered_window.LayeredImage(self.root, x, y, width, self._bar_height)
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
        if getattr(self, "_strip_x", None) is None:
            # Todavía no hay barra colocada: no hay dónde pintar el fundido.
            return
        self._ensure_wings()
        self._paint_feathers()

    def _set_high_timer(self, enabled):
        """Temporizadores finos solo mientras la barra se está animando."""
        enabled = bool(enabled)
        if enabled == self._high_timer:
            return
        self._high_timer = enabled
        _timer_resolution(enabled)

    def _paint_feathers(self):
        """Continúa el fondo de la franja fuera de ella, con alfa decreciente."""
        self._ensure_wings()
        if self._wings is None or not self._wings_shown:
            return
        frame = self._last_frame
        if frame is None:
            frame = self._strip_frame(self._phase)
        if frame is None:
            return
        self._edge_key = None
        self._paint_strip_edge(frame)

    def _paint_frame(self, frame):
        """Pinta el fundido de un fotograma en la franja ya colocada."""
        if self._wings is None or not self._wings_shown:
            return
        left, right = self._wing_extent()
        raw = album_backdrop.wings_bytes(frame, left, self._alpha, self._strip_width,
                                         feather_right=right)
        x, y = self._wing_origin()
        self._wings.update_raw(raw, x, y)
        if self._wings.failed:
            self._drop_wings()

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
        """Frecuencia pedida: la del monitor o un tope; menos en batería.

        Tk en Windows no sostiene 100/144 Hz estables con `after()`: a poca
        velocidad el fondo se ve más fluido a 60 fps constantes que a 100 con
        tirones. El monitor sigue siendo el techo.
        """
        strip = getattr(self, "strip", None)
        screen = album_backdrop.refresh_rate(window_handle(strip) if strip else 0)
        limit = self._fps_setting
        if not limit and ui_layout.on_battery():
            return 30
        fps = screen if not limit else min(screen, limit)
        if float(self._speed) <= 0.2:
            fps = min(fps, 60)
        return fps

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
        self._set_high_timer(True)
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
        fullscreen = foreground_is_fullscreen(own)
        over_fullscreen = app_settings.mini_player_over_fullscreen()
        # Con el ajuste activo la ventana del juego también puede ser topmost:
        # el guardián de arriba vuelve a subir la barra periódicamente.
        active = fullscreen and over_fullscreen
        if active != self._over_fullscreen_active:
            self._over_fullscreen_active = active
            # En el juego el ratón debe atravesar la barra; si no, el cursor
            # al pasar por encima puede hacer que el juego pierda el foco.
            self._apply_mouse_passthrough(active)
            self._set_compact_fullscreen(active)
        hidden = fullscreen and not over_fullscreen
        if hidden and self._strip_shown:
            self.hide_strip_volume()
            self.strip.withdraw()
            self._strip_shown = False
            self._set_high_timer(False)
            self._set_feathers_visible(False)
            # Oculto no hay nada que animar salvo la tarjeta, que sigue a la vista.
            if not self.pip_visible:
                self._stop_frames()
        elif not hidden and not self._strip_shown:
            self.strip.deiconify()
            self.strip.attributes("-topmost", True)
            self._strip_shown = True
            self._set_high_timer(True)
            self._set_feathers_visible(True)
            self._start_frames()
            self._apply_mouse_passthrough(self._over_fullscreen_active)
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
            self._fps = self._target_fps()
            # A otra velocidad cambian los fotogramas del bucle y el ritmo.
            self._rebuild_backdrop()
            self._start_frames()
        text_speed = app_settings.mini_player_text_speed()
        if text_speed != self._text_speed:
            self._text_speed = text_speed
            self._marquee_ms = self._marquee_interval()
        text_scale = app_settings.mini_player_text_scale()
        if text_scale != self._text_scale:
            self._text_scale = text_scale
            self._apply_text_scale()
        pip_scale = app_settings.mini_player_pip_scale()
        if self._resize_edges is None and pip_scale != round(self._pip_scale * 100):
            # Mientras se arrastra el filo manda el ratón, no el ajuste guardado.
            self._apply_pip_scale(pip_scale)
        rounded = app_settings.mini_player_rounded()
        if rounded != self._rounded:
            self._apply_rounded(rounded)
        x_setting = app_settings.mini_player_x()
        if x_setting != self._x_setting:
            self._x_setting = x_setting
            self._place_strip()
        width = app_settings.mini_player_width(self._monitor)
        if width != self._width_setting:
            self._width_setting = width
            self._full_strip_width = max(320, self.px(width))
            self._strip_width = self._full_strip_width
            if self._compact_fullscreen:
                self._strip_width = min(self._strip_width, max(320, self.px(360)))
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
        if self._over_fullscreen_active and self._strip_shown:
            # Un juego a pantalla completa también puede ser topmost; se sube
            # sin repintar los degradados en cada vuelta. Se reafirma también
            # el estilo transparente por si Tk lo reescribe al mapear.
            self._apply_mouse_passthrough(True)
            self._raise_window(self.strip)
            if self._wings is not None:
                self._wings.raise_above()
            if self.pip_visible:
                self._raise_window(self.pip)
        elif self._strip_shown and self._covered():
            self._raise_all()
        elif self.pip_visible and self._pip_covered():
            self._raise_window(self.pip)
        self._topmost_job = self.strip.after(GUARD_MS, self._topmost_tick)

    def _covered(self):
        """¿La tapa la barra de tareas (o algo nuestro)? Eso sí se corrige."""
        # Con el menú contextual abierto no se sube nada: el menú es una
        # ventana de este mismo proceso y quedaría debajo de la barra.
        if self._menu_open:
            return False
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

    def _set_compact_fullscreen(self, enabled):
        """En pantalla completa no se pueden pulsar los controles: se ocultan.

        La barra se estrecha para quedarse en carátula, texto y progreso, que es
        lo único útil cuando el ratón la atraviesa.
        """
        enabled = bool(enabled)
        if enabled == self._compact_fullscreen:
            return
        self._compact_fullscreen = enabled
        if enabled:
            self._full_strip_width = self._strip_width
            self._strip_width = min(self._strip_width, max(320, self.px(360)))
        else:
            self._strip_width = max(320, self._full_strip_width or self._strip_width)
        try:
            self.strip_canvas.configure(width=self._strip_width)
        except tk.TclError:
            pass
        self._layout_strip()
        self._place_strip()
        self._rebuild_backdrop()
        title = str((self._state or {}).get("title") or "").strip()
        artist = (self._status or str((self._state or {}).get("artist") or "").strip()
                  or "YouTube Music")
        self._apply_text(title or "Sin reproducción", artist)

    def _apply_mouse_passthrough(self, enabled):
        """Con el juego a pantalla completa el ratón atraviesa la barra.

        Así el cursor no entra en una ventana de Zero y el juego no pierde el
        foco ni la captura del ratón. Fuera de ese modo la barra sigue siendo
        interactiva, pero no se activa al pulsarla.
        """
        flags = _WS_EX_NOACTIVATE | (_WS_EX_TRANSPARENT if enabled else 0)
        for window in (self.strip, self.pip, getattr(self, "strip_volume_window", None)):
            if window is None:
                continue
            try:
                import win32con
                import win32gui

                handle = window_handle(window)
                if not handle:
                    continue
                style = win32gui.GetWindowLong(handle, win32con.GWL_EXSTYLE)
                target = style | _WS_EX_NOACTIVATE
                if enabled:
                    target |= _WS_EX_TRANSPARENT
                else:
                    target &= ~_WS_EX_TRANSPARENT
                if target != style:
                    win32gui.SetWindowLong(handle, win32con.GWL_EXSTYLE, target)
                    win32gui.SetWindowPos(
                        handle, win32con.HWND_TOPMOST, 0, 0, 0, 0,
                        win32con.SWP_NOMOVE | win32con.SWP_NOSIZE
                        | win32con.SWP_NOACTIVATE | win32con.SWP_FRAMECHANGED,
                    )
            except Exception:
                pass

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
        # Si se quedó guardada debajo de la barra de tareas, se sube al área útil.
        self._keep_pip_off_the_taskbar()
        self.pip.deiconify()
        self.pip.lift()
        self.pip.attributes("-topmost", True)
        self.pip.update_idletasks()
        self._pip_handle = window_handle(self.pip)
        self._paint_pip_colours()
        # Con la franja oculta la tarjeta tiene que animarse por su cuenta.
        self._start_frames()

    def _keep_pip_off_the_taskbar(self):
        """La tarjeta no debe quedar por debajo de la barra de tareas."""
        width, height = self._pip_size()
        x, y = self._pip_position()
        _width, _height, left, top = ui_layout.clamp_rect(
            width, height, x, y, self._area, 0)
        if (left, top) != (x, y):
            self.pip.geometry(f"{width}x{height}+{left}+{top}")

    def _pip_position(self):
        """Posición de la tarjeta según su geometría (winfo_x/y va con retraso)."""
        try:
            spec = self.pip.geometry()
        except tk.TclError:
            return self.pip.winfo_x(), self.pip.winfo_y()
        match = re.search(r"([+-]\d+)([+-]\d+)$", spec)
        if not match:
            return self.pip.winfo_x(), self.pip.winfo_y()
        return int(match.group(1)), int(match.group(2))

    def _pip_covered(self):
        """¿La tapa la barra de tareas? Entonces se vuelve a subir."""
        if not self._pip_handle or self._menu_open:
            return False
        width, height = self._pip_size()
        x, y = self._pip_position()
        x += max(1, width // 2)
        y += max(1, height // 2)
        try:
            import win32gui

            above = win32gui.WindowFromPoint((x, y))
            root_handle = win32gui.GetAncestor(above, 2)
            return bool(root_handle) and win32gui.GetClassName(root_handle) in _SHELL_CLASSES
        except Exception:
            return False

    # --------------------------------------------------------------- fondo ---
    def _bar_value(self):
        if self._seeking is not None:
            return max(0.0, min(1.0, self._seeking))
        state = self._state or {}
        return self._display_fraction(
            float(state.get("position") or 0.0),
            float(state.get("duration") or 0.0),
            bool(state.get("playing")),
        )

    def _display_fraction(self, position, duration, playing=False):
        if self._awaiting_next and self._seeking is None:
            return 0.0
        return self._progress_fraction(position, duration, playing)

    @staticmethod
    def _progress_fraction(position, duration, playing=False):
        # Al llegar al final el navegador puede tardar en anunciar la pista
        # siguiente. La barra se reinicia ya, en vez de quedarse llena hasta
        # que cambie el identificador.
        if playing and duration > 0 and position >= duration - TRACK_END_GRACE:
            return 0.0
        return max(0.0, min(1.0, position / duration)) if duration > 0 else 0.0

    def _pip_tint(self):
        """Color base de la tarjeta: el del álbum, oscurecido."""
        first = self._palette[0] if self._palette else (32, 62, 66)
        return tuple(max(0, min(255, round(channel * 0.45 + 10))) for channel in first)

    def _paint_pip_colours(self):
        """Colores del álbum en el fondo, la barra y el panel de volumen."""
        try:
            self.volume_panel.configure(bg=ui_theme.PANEL,
                                        highlightbackground=self._bar_colours()[1])
            self.pip_canvas.itemconfigure(
                self._pip_cover_card,
                fill="#%02x%02x%02x" % mix_colour(self._pip_tint(), (0, 0, 0), 0.35))
        except tk.TclError:
            pass
        self._paint_volume()
        self._paint_bar(self._seeking if self._seeking is not None else self._bar_value())
        self._paint_pip_frame()

    def _pip_frame_image(self, phase):
        """Imagen del fondo del PiP en esa fase, dibujada al momento."""
        if self._pip_dims is None:
            return None
        image = self._render_pip_background(self._pip_scene, self._pip_colors,
                                            self._pip_pattern, phase)
        if image is None or self._pip_old is None:
            return image
        progress = self._progress(self._pip_fade_at)
        if progress >= 1.0:
            self._pip_old = None
            self._pip_old_frame = None
            return image
        # Fundido con el fondo de la canción anterior: el cambio no da un salto.
        # El fondo viejo se dibuja una sola vez y se reutiliza: total, el fundido
        # cuesta casi lo mismo que un fotograma normal.
        scene, colors, pattern = self._pip_old
        if self._pip_old_frame is None:
            self._pip_old_frame = self._render_pip_background(scene, colors, pattern, phase)
        old = self._pip_old_frame
        return image if old is None else mix_image(old, image, progress)

    def _render_pip_background(self, scene, colors, pattern, phase):
        try:
            if scene is not None:
                return scene.frame(phase)
            return album_backdrop.frame_image(colors, self._pip_dims, phase, pattern,
                                              self._edge, 0.0)
        except Exception:
            return None

    def _paint_pip_frame(self, phase=None):
        """Pinta el fondo de la tarjeta en la fase actual, a los fps del monitor.

        Antes se repartía el bucle en 32 fotogramas y la tarjeta acababa viéndose
        a ~10 fps aunque la barra fuera fluida. Ahora se dibuja el fondo del
        tamaño de la tarjeta en cada turno (cuesta menos de 1 ms).
        """
        if self._pip_dims is None:
            return
        frame = self._pip_frame_image(self._phase if phase is None else phase)
        if frame is None:
            return
        card = self._round_pip_frame(self._glow(frame))
        try:
            if self._pip_photo is None:
                self._pip_photo = ImageTk.PhotoImage(card, master=self.pip)
                self.pip_canvas.itemconfigure(self._pip_bg, image=self._pip_photo)
            else:
                self._pip_photo.paste(card)
        except tk.TclError:
            self._pip_photo = None

    def _round_pip_frame(self, frame):
        """Esquinas redondeadas y canto de 1 px: la tarjeta no acaba en corte."""
        width, height = frame.size
        if (self._pip_mask is None or self._pip_mask.size != (width, height)
                or self._pip_card is None or self._pip_card.size != (width, height)):
            self._pip_mask = rounded_mask((width, height), self._pip_radius())
            self._pip_card = Image.new("RGB", (width, height), PIP_KEY_RGB)
        card = self._pip_card
        card.paste(frame.convert("RGB"), (0, 0), self._pip_mask)
        ImageDraw.Draw(card).rounded_rectangle(
            (0, 0, width - 1, height - 1), radius=self._pip_radius(), width=1,
            outline=mix_colour(self._pip_tint(), (255, 255, 255), 0.30))
        return card

    def _pip_radius(self):
        return max(4, self._pip_px(26))

    # --------------------------------------------------------------- volumen ---
    def toggle_volume_panel(self):
        if self._volume_open:
            self.hide_volume_panel()
            return
        px = self.px
        box = self.pip_canvas.bbox(self.volume_button) or (0, 0, 0, 0)
        x = (box[0] + box[2]) / 2 - px(15)
        y = box[1] - px(72)
        self.volume_panel.place(x=max(px(4), x), y=max(px(4), y),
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
        self._apply_mouse_passthrough(self._over_fullscreen_active)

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

    def _hide_volume_when_idle(self):
        """Igual en el deslizador de la tarjeta: no se cierra a media subida."""
        if not self._volume_dragging:
            self.hide_volume_panel()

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
        self._queue_volume(round(100 * self._volume))

    def _volume_move(self, event):
        if not self._volume_dragging:
            return
        self._volume = self._volume_fraction(event)
        self._paint_volume()
        self._queue_volume(round(100 * self._volume))

    def _volume_release(self, event):
        if not self._volume_dragging:
            return
        self._volume_dragging = False
        level = round(100 * self._volume_fraction(event))
        self._volume = level / 100
        self._paint_volume()
        self._queue_volume(level)
        self._status_message(f"Volumen al {level}%.")

    def _queue_volume(self, level):
        """Manda el nivel al navegador al momento: el último valor manda.

        Antes solo se enviaba al soltar el deslizador, así que el sonido no
        seguía al dedo y parecía que fallaba. Si el arrastre va más rápido que
        el navegador no interesan los pasos intermedios: solo el último.
        """
        self._volume_grace = time.monotonic() + VOLUME_GRACE
        with self._volume_lock:
            self._volume_target = max(0, min(100, int(level)))
            if self._volume_sending:
                return
            self._volume_sending = True
        threading.Thread(target=self._volume_worker, daemon=True,
                         name="zero-mini-volume").start()

    def _volume_worker(self):
        """Un solo hilo por tanda de envíos: nunca se pisan dos peticiones."""
        from core.zero_browser import zero_browser

        try:
            while True:
                with self._volume_lock:
                    level, self._volume_target = self._volume_target, None
                    if level is None:
                        # Se suelta el candado aquí dentro: si se hiciera fuera,
                        # un nivel nuevo podría quedarse sin enviar.
                        self._volume_sending = False
                        return
                started = time.monotonic()
                try:
                    reply = zero_browser.request("volume", value=level)
                except Exception:
                    reply = ("No pude cambiar el volumen de YouTube Music.", "error")
                self._inbox.put(("volume", reply))
                rest = VOLUME_MIN_INTERVAL - (time.monotonic() - started)
                if rest > 0:
                    time.sleep(rest)
        except BaseException:
            # El candado nunca se queda echado: si no, el volumen dejaría de
            # obedecer al sondeo para siempre.
            with self._volume_lock:
                self._volume_sending = False
                self._volume_target = None
            raise

    def _after_volume(self, reply):
        message, status = reply if isinstance(reply, tuple) else ("", "error")
        if status == "error":
            # Un aviso por tanda: un solo arrastre puede mandar veinte pasos.
            if message and message != self._volume_error:
                self._volume_error = message
                self._status_message(message)
            return
        self._volume_error = ""
        self._volume_grace = time.monotonic() + VOLUME_GRACE

    def _accept_polled_volume(self):
        """Con el deslizador en marcha manda el valor local, no el sondeado."""
        if self._volume_dragging or self._volume_sending:
            return False
        if self._volume_target is not None:
            return False
        return time.monotonic() >= self._volume_grace

    def _paint_volume(self):
        button = getattr(self, "strip_volume", None)
        if button is not None:
            self.strip_canvas.itemconfigure(
                button, text=volume_glyph(self._volume, self._icon_theme))
        pip_button = getattr(self, "volume_button", None)
        if pip_button is not None:
            try:
                self.pip_canvas.itemconfigure(
                    pip_button, text=volume_glyph(self._volume, self._icon_theme))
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
        canvas.create_text(width / 2, s(13) + self._volume_lift(s(14)),
                           text=volume_glyph(level, self._icon_theme), fill=ui_theme.ACCENT,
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
        self._set_high_timer(False)
        for job in (self._job, self._topmost_job, self._fade_job, self._drain_job):
            if job is None:
                continue
            try:
                self.strip.after_cancel(job)
            except tk.TclError:
                pass
        self._job = self._topmost_job = self._fade_job = self._drain_job = None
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
        self._icon_accent = info["colour"]

    def _icon_font(self, size=None, *, scale=None):
        size = self._icon_size if size is None else size
        scale = scale or self.s
        font = (self._icon_family, scale(size))
        return font + ("bold",) if self._icon_bold else font

    def _volume_lift(self, points):
        """Píxeles que hay que bajar el altavoz para dejarlo a nivel de la fila.

        Solo hace falta cuando el tema usa una fuente de símbolos con el glifo
        privado de la fuente de iconos: Windows lo dibuja con otra fuente y sale
        unos píxeles alto. El emoji de Cyberpunk ya viene centrado.
        """
        style = ICON_THEMES.get(self._icon_theme, ICON_THEMES["fluent"])["volume"]
        if style != "steps" or self._icon_family in ICON_FAMILIES:
            return 0
        try:
            scaling = float(self._root.tk.call("tk", "scaling"))
        except (tk.TclError, ValueError):
            scaling = 4 / 3
        return max(1, round(points * scaling * VOLUME_LIFT))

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
                                       size=-self._text_px(STRIP_TITLE_SIZE), weight="bold")
        self._artist_font = tkfont.Font(root=self.strip, family="Segoe UI",
                                        size=-self._text_px(STRIP_ARTIST_SIZE))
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
            "volume", always=True, lift=self._volume_lift(self.s(self._icon_size)))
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
        self._last_signature = None
        self._pip_bar_items = None
        self._layout_strip()

    def _layout_strip(self):
        """Coloca carátula, texto a la izquierda y botones a la derecha."""
        s = self.s
        canvas = self.strip_canvas
        width = self._strip_width
        # Con el extremo semicircular la carátula se separa para que el arco no
        # le coma la esquina.
        canvas.coords(self.strip_cover, s(9) if self._rounded else s(6), s(6))
        step = s(self._icon_step)
        order = ("open", "copy", "volume", "like", "shuffle", "next", "play", "prev")
        controls = (s(12) if self._compact_fullscreen
                    else len(order) * step + s(24))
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
        for item in items.values():
            canvas.itemconfigure(item,
                                 state="hidden" if self._compact_fullscreen else "normal")
        if not self._compact_fullscreen:
            volume_lift = self._volume_lift(s(self._icon_size))
            for index, key in enumerate(order):
                canvas.coords(items[key], right_edge - index * step,
                              s(24) + (volume_lift if key == "volume" else 0))
        left_span, right_span = self._strip_bar_span()
        canvas.coords(self.strip_bar_track, left_span, s(46), right_span, s(46))
        canvas.coords(self.strip_bar, left_span, s(46), left_span, s(46))

    def _strip_button(self, text, command, tag, *, size=None, always=False, family=None,
                      lift=0):
        canvas = self.strip_canvas
        s = self.s
        if family:
            font = (family, s(size or self._icon_size))
            if self._icon_bold:
                font = font + ("bold",)
        else:
            font = self._icon_font(size)
        item = canvas.create_text(0, s(24) + lift, text=text, fill=self._strip_button_colour(),
                                  font=font, anchor="center", tags=(f"strip-{tag}",),
                                  activefill=ui_theme.ACCENT)
        handler = (lambda _event, call=command: call()) if always else (
            lambda _event, call=command: self._press(call))
        canvas.tag_bind(f"strip-{tag}", "<Button-1>", handler)
        canvas.tag_bind(f"strip-{tag}", "<Enter>", lambda _event: canvas.configure(cursor="hand2"))
        canvas.tag_bind(f"strip-{tag}", "<Leave>", lambda _event: canvas.configure(cursor=""))
        return item

    def _strip_button_colour(self):
        """Color de reposo de los iconos: el de la portada y, si no hay, el del juego."""
        return self._icon_accent or ui_theme.TEXT

    def _press(self, command):
        if self._enabled:
            command()

    def strip_text(self, item):
        return self.strip_canvas.itemcget(item, "text")

    def pip_text(self, item):
        return self.pip_canvas.itemcget(item, "text")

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
        changed = state.get("text") != text or state.get("font") != font
        state.update({"text": text, "font": font, "colour": colour, "y": y})
        if changed:
            state["index"] = 0
            state["offset"] = 0.0
            state["hold"] = 0.0
            state["main_text"] = None
            state["next_text"] = None
        canvas.itemconfigure(main, fill=colour)
        canvas.itemconfigure(second, fill=colour)
        canvas.coords(main, self._text_x, y)
        if not text or font.measure(text) <= self._text_max:
            state["active"] = False
            canvas.itemconfigure(main, text=text)
            state["main_text"] = text
            state["next_text"] = ""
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
        """Pinta el trozo visible del texto y el carácter que entra por la derecha."""
        state = self._marquees[key]
        canvas = self.strip_canvas
        text, font = state.get("text", ""), state["font"]
        count = max(1, int(state.get("count", 1)))
        index = max(0, min(int(state.get("index", 0)), max(0, len(text) - 1)))
        offset = float(state.get("offset", 0.0))
        piece = text[index:index + count]
        while piece and font.measure("…" + piece + "…") > self._text_max:
            piece = piece[:-1]
        if not piece:
            piece = text[index:index + 1]
        head = "…" if index > 0 else ""
        main_text = head + piece
        x = self._text_x - offset
        if state.get("main_text") != main_text:
            canvas.itemconfigure(item, text=main_text)
            state["main_text"] = main_text
        canvas.coords(item, x, state.get("y", 0))
        second = self.strip_title_next if key == "title" else self.strip_artist_next
        following = text[index + len(piece)] if index + len(piece) < len(text) else ""
        if state.get("next_text") != following:
            canvas.itemconfigure(second, text=following,
                                 fill=state.get("colour", ui_theme.TEXT))
            state["next_text"] = following
        if following:
            canvas.coords(second, x + font.measure(main_text), state.get("y", 0))

    def _start_marquee(self):
        if self._marquee_job is None and any(s.get("active") for s in self._marquees.values()):
            self._marquee_last = time.monotonic()
            self._marquee_job = self.strip.after(MARQUEE_TICK_MS, self._marquee_tick)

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
        now = time.monotonic()
        dt = min(0.1, max(0.0, now - (self._marquee_last or now)))
        self._marquee_last = now
        moving = False
        for key, item in (("title", self.strip_title), ("artist", self.strip_artist)):
            state = self._marquees[key]
            if not state.get("active"):
                continue
            moving = True
            text = state.get("text", "")
            count = max(1, int(state.get("count", 1)))
            last = max(0, len(text) - count)
            index = max(0, min(int(state.get("index", 0)), last))
            offset = float(state.get("offset", 0.0))
            if index >= last:
                state["hold"] = float(state.get("hold", 0.0)) + dt
                if state["hold"] >= MARQUEE_HOLD * self._marquee_ms / 1000.0:
                    state["hold"] = 0.0
                    index = offset = 0
                else:
                    index, offset = last, 0.0
            else:
                first = text[index:index + 1] or "M"
                char_width = max(1.0, state["font"].measure(first))
                offset += char_width * dt / max(0.02, self._marquee_ms / 1000.0)
                while offset >= char_width and index < last:
                    offset -= char_width
                    index += 1
                    first = text[index:index + 1] or "M"
                    char_width = max(1.0, state["font"].measure(first))
                if index >= last:
                    offset = 0.0
                state["hold"] = 0.0
            state["index"] = index
            state["offset"] = offset
            self._draw_window(key, item)
        if moving:
            self._marquee_job = self.strip.after(MARQUEE_TICK_MS, self._marquee_tick)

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
        pip_font = self._pip_icon_font()
        pip = self.pip_canvas
        for key, item, text in (("back", self.back, g["prev"]), ("play", self.play, g["play"]),
                                ("forward", self.forward, g["next"]),
                                ("shuffle", self.shuffle, g["shuffle"]),
                                ("like", self.like, g["heart"]), ("copy", self.copy, g["copy"]),
                                ("volume", self.volume_button,
                                 volume_glyph(self._volume, theme)),
                                ("close", self.pip_close, g["close"])):
            try:
                pip.itemconfigure(item, text=text, font=pip_font)
            except tk.TclError:
                pass
        self._layout_strip()
        self._place_pip_controls()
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
        # Los menús de Windows son ventanas normales: la barra, que siempre va
        # encima, tapaba la lista, y el vigilante de 16 ms volvía a subir la
        # barra en cuanto el menú la cubría. Mientras el menú está abierto, la
        # barra pierde «siempre encima» y el vigilante se aparta.
        self._menu_open = True
        self._set_topmost_windows(False)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._menu_open = False
            try:
                menu.grab_release()
                menu.destroy()
            except tk.TclError:
                pass
            self._set_topmost_windows(True)
            self._raise_all()

    def _set_topmost_windows(self, topmost):
        """Pone o quita «siempre encima» a la barra, la PiP y sus degradados."""
        for window in (self.strip, self.pip):
            try:
                window.attributes("-topmost", bool(topmost))
            except tk.TclError:
                pass
        if self._wings is None:
            return
        try:
            import win32con
            import win32gui

            order = win32con.HWND_TOPMOST if topmost else win32con.HWND_NOTOPMOST
            win32gui.SetWindowPos(self._wings.hwnd, order, 0, 0, 0, 0,
                                  win32con.SWP_NOMOVE | win32con.SWP_NOSIZE
                                  | win32con.SWP_NOACTIVATE)
        except Exception:
            pass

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
        px = self._pip_px
        # Todo va en un solo lienzo: el fondo es la misma imagen del álbum que
        # la barra y los textos se pintan encima, así no hay parches opacos ni
        # huecos de un color distinto al del fondo.
        canvas = self.pip_canvas = tk.Canvas(
            self.pip, width=px(PIP_WIDTH), height=px(PIP_HEIGHT),
            bg=ui_theme.PANEL, highlightthickness=0, bd=0,
        )
        canvas.pack(fill="both", expand=True)
        self._pip_bg = canvas.create_image(0, 0, anchor="nw")

        self._pip_cover_x = px(12)
        self._pip_cover_y = px(32)
        self._pip_cover_side = px(106)
        self._pip_cover_card = self._rounded_rect(
            canvas, self._pip_cover_x, self._pip_cover_y,
            self._pip_cover_x + self._pip_cover_side,
            self._pip_cover_y + self._pip_cover_side, px(10),
            fill=ui_theme.SURFACE, outline="")
        self.pip_cover = canvas.create_image(self._pip_cover_x, self._pip_cover_y,
                                            anchor="nw")
        self._pip_cover_note = canvas.create_text(
            self._pip_cover_x + self._pip_cover_side / 2,
            self._pip_cover_y + self._pip_cover_side / 2,
            text="\u266b", fill=ui_theme.MUTED, font=("Segoe UI Symbol", px(34)))

        self._pip_title_font = tkfont.Font(root=self.pip, family="Segoe UI",
                                           size=self._text_pt(PIP_TITLE_SIZE), weight="bold")
        self._pip_artist_font = tkfont.Font(root=self.pip, family="Segoe UI",
                                            size=self._text_pt(PIP_ARTIST_SIZE))
        self._pip_time_font = tkfont.Font(root=self.pip, family="Segoe UI",
                                          size=self._text_pt(PIP_TIME_SIZE))
        # Imagen a la izquierda y, a su derecha, texto y controles en columna.
        self._pip_text_x = px(130)
        self._pip_text_width = px(PIP_WIDTH) - self._pip_text_x - px(12)
        # La ✕ ocupa la esquina: el título no puede meterse debajo.
        self._pip_title_width = self._pip_text_width - px(26)
        self.title = canvas.create_text(self._pip_text_x, px(22), anchor="nw",
                                        text="Sin reproducción", fill=ui_theme.TEXT,
                                        font=self._pip_title_font)
        self.artist = canvas.create_text(self._pip_text_x, px(44), anchor="nw",
                                         text="Abre YouTube Music en el navegador de Zero",
                                         fill=ui_theme.MUTED, font=self._pip_artist_font)

        self.elapsed = canvas.create_text(self._pip_text_x, px(64), anchor="nw",
                                          text="0:00", fill=ui_theme.MUTED,
                                          font=self._pip_time_font)
        self.total = canvas.create_text(px(PIP_WIDTH) - px(12), px(64), anchor="ne",
                                        text="0:00", fill=ui_theme.MUTED,
                                        font=self._pip_time_font)

        self._pip_bar_rect = (self._pip_text_x, px(84),
                              px(PIP_WIDTH) - px(12), px(100))
        self.pip_close = canvas.create_text(px(PIP_WIDTH) - px(8), px(5), anchor="ne",
                                            text=self._glyphs["close"], fill=ui_theme.MUTED,
                                            font=self._icon_font(10, scale=px),
                                            tags=("pip-close",))
        canvas.tag_bind("pip-close", "<Button-1>", lambda _event: self.hide_pip())
        self._hover_tag(canvas, "pip-close")

        g = self._glyphs
        self._pip_buttons = {}
        controls = (("back", g["prev"], lambda: self._send("previous")),
                    ("play", g["play"], self._toggle_play),
                    ("forward", g["next"], lambda: self._send("next")),
                    ("shuffle", g["shuffle"], lambda: self._send("shuffle")),
                    ("like", g["heart"], lambda: self._send("like")),
                    ("copy", g["copy"], self._copy_link),
                    ("volume", volume_glyph(self._volume, self._icon_theme),
                     self.toggle_volume_panel))
        for key, text, command in controls:
            item = canvas.create_text(
                0, 0, text=text, anchor="center",
                fill=self._pip_icon_colour(), font=self._pip_icon_font(),
                tags=(f"pip-{key}",))
            canvas.tag_bind(f"pip-{key}", "<Button-1>",
                            lambda _event, call=command: self._press(call))
            self._hover_tag(canvas, f"pip-{key}")
            self._pip_buttons[key] = item
        self.back = self._pip_buttons["back"]
        self.play = self._pip_buttons["play"]
        self.forward = self._pip_buttons["forward"]
        self.shuffle = self._pip_buttons["shuffle"]
        self.like = self._pip_buttons["like"]
        self.copy = self._pip_buttons["copy"]
        self.volume_button = self._pip_buttons["volume"]
        self._place_pip_controls()

        # Volumen vertical: aparece al pulsar el altavoz.
        self.volume_panel = tk.Canvas(canvas, width=px(30), height=px(104),
                                      bg=ui_theme.PANEL, highlightthickness=px(1), bd=0,
                                      highlightbackground=ui_theme.BORDER)
        self.volume_panel.bind("<ButtonPress-1>", self._volume_press)
        self.volume_panel.bind("<B1-Motion>", self._volume_move)
        self.volume_panel.bind("<ButtonRelease-1>", self._volume_release)
        self.volume_panel.bind("<Leave>", lambda _event: self._hide_volume_when_idle())
        self._volume_open = False

        # Arrastrar: la barra de progreso busca; todo lo demás mueve la ventana.
        canvas.bind("<ButtonPress-1>", self._pip_press)
        canvas.bind("<B1-Motion>", self._pip_motion)
        canvas.bind("<ButtonRelease-1>", self._pip_release)
        # El filo de la tarjeta redimensiona, como el borde de una ventana.
        canvas.bind("<Motion>", self._pip_hover)
        canvas.bind("<Leave>", lambda _event: self._pip_cursor(""))

        self._paint_bar(0.0)
        self._set_enabled(False)

    def _hover_tag(self, canvas, tag):
        canvas.tag_bind(tag, "<Enter>", lambda _event: canvas.configure(cursor="hand2"))
        canvas.tag_bind(tag, "<Leave>", lambda _event: canvas.configure(cursor=""))

    def _pip_icon_font(self):
        return (self._icon_family, self._pip_px(self._icon_size + 1)) + (
            ("bold",) if self._icon_bold else ())

    def _pip_icon_colour(self):
        return self._icon_accent or ui_theme.TEXT

    def _place_pip_controls(self):
        """Coloca la fila de botones de la tarjeta con el altavoz ya nivelado."""
        px = self._pip_px
        lift = self._volume_lift(px(self._icon_size + 1))
        for index, key in enumerate(("back", "play", "forward", "shuffle", "like", "copy",
                                     "volume")):
            item = self._pip_buttons.get(key)
            if item is None:
                continue
            y = px(134) + (lift if key == "volume" else 0)
            self.pip_canvas.coords(item, px(144) + index * px(28), y)

    def _pip_in_bar(self, y):
        return self._pip_bar_rect[1] <= y <= self._pip_bar_rect[3]

    def _pip_press(self, event):
        edges = self._pip_edge_at(event)
        if edges:
            self._start_resize(event, edges)
            return
        if self._pip_in_bar(event.y):
            self._seeking_bar = True
            self._bar_press(event)
            return
        self._seeking_bar = False
        self._start_drag(event)

    def _pip_motion(self, event):
        if self._resize_edges is not None:
            self._resize_pip(event)
            return
        if self._seeking_bar:
            self._bar_move(event)
        else:
            self._drag(event)

    def _pip_release(self, event):
        if self._resize_edges is not None:
            self._finish_resize()
            return
        if self._seeking_bar:
            self._seeking_bar = False
            self._bar_release(event)
        else:
            self._end_drag(event)

    # ---------------------------------------------------------- redimension ---
    def _pip_grip(self):
        """Ancho del filo donde se agarra la tarjeta para cambiar el tamaño."""
        return max(6, self._pip_px(9))

    def _pip_edge_at(self, event):
        """Qué bordes está tocando el puntero, si está en el filo de la tarjeta."""
        width, height = self._pip_size()
        grip = self._pip_grip()
        x, y = float(event.x), float(event.y)
        edges = (x <= grip, x >= width - grip, y <= grip, y >= height - grip)
        if not any(edges):
            return None
        # En la ✕ manda el botón de cerrar, no el redimensionado.
        current = self.pip_canvas.find_withtag("current")
        if current and "pip-close" in self.pip_canvas.gettags(current[0]):
            return None
        return edges

    @staticmethod
    def _resize_cursor(edges):
        left, right, top, bottom = edges
        if (left or right) and (top or bottom):
            return "size_nwse" if (left and top) or (right and bottom) else "size_nesw"
        return "size_we" if (left or right) else "size_ns"

    def _pip_cursor(self, cursor):
        try:
            if str(self.pip_canvas.cget("cursor")) != cursor:
                self.pip_canvas.configure(cursor=cursor)
        except tk.TclError:
            pass

    def _pip_hover(self, event):
        """Cambia el puntero cuando se pasa por el filo, como en una ventana."""
        edges = self._pip_edge_at(event)
        if edges:
            self._pip_cursor(self._resize_cursor(edges))
        elif str(self.pip_canvas.cget("cursor")) in RESIZE_CURSORS:
            self._pip_cursor("")

    def _start_resize(self, event, edges):
        self._resize_edges = edges
        self._pip_scale_start = self._pip_scale
        width, height = self._pip_size()
        x, y = self._pip_position()
        self._resize_start = (event.x_root, event.y_root, x, y, width, height)
        self._seeking_bar = False

    def _resize_pip(self, event):
        """Cambia el tamaño como una ventana: el borde opuesto se queda quieto."""
        if self._resize_edges is None or self._resize_start is None:
            return
        left, right, top, bottom = self._resize_edges
        start_x, start_y, x0, y0, width0, height0 = self._resize_start
        ratios = []
        if left or right:
            delta = (event.x_root - start_x) * (1 if right else -1)
            ratios.append((width0 + delta) / max(1.0, float(width0)))
        if top or bottom:
            delta = (event.y_root - start_y) * (1 if bottom else -1)
            ratios.append((height0 + delta) / max(1.0, float(height0)))
        if not ratios:
            return
        # La tarjeta es proporcional: se escala igual en los dos ejes.
        scale = max(PIP_SCALE_MIN, min(PIP_SCALE_MAX, self._pip_scale_start * max(ratios)))
        percent = int(round(scale * 100))
        if percent == round(self._pip_scale * 100):
            return
        width = round(PIP_WIDTH * self._factor * scale)
        height = round(PIP_HEIGHT * self._factor * scale)
        x = x0 + width0 - width if left else x0
        y = y0 + height0 - height if top else y0
        self._apply_pip_scale(percent, position=(x, y), settle=False)

    def _finish_resize(self):
        self._resize_edges = None
        self._resize_start = None
        self._pip_scale_start = None
        # Se rehace el lienzo una vez para dejar las posiciones exactas (los
        # pasos del arrastre acumulan medio píxel de redondeo).
        self._apply_pip_scale(int(round(self._pip_scale * 100)),
                              position=self._pip_position())
        # El tamaño elegido con el ratón es el nuevo tamaño de la tarjeta.
        app_settings.save_settings(
            {"mini_player_pip_scale": int(round(self._pip_scale * 100))})

    def _fit_text(self, text, font, width):
        """Recorta con puntos suspensivos lo que no cabe en su hueco."""
        text = " ".join(str(text or "").split())
        if font.measure(text) <= width:
            return text
        piece = text
        while piece and font.measure(piece + "…") > width:
            piece = piece[:-1]
        return (piece + "…") if piece else ""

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

    def _end_drag(self, _event=None):
        self._drag_from = None
        self._drag_origin = None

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
        # Mientras se arrastra el volumen no se sondea: el canal es uno y así el
        # sonido va detrás del dedo sin esperar a la lectura de estado.
        if not self._busy and not self._volume_dragging:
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
            elif kind == "volume":
                self._after_volume(payload)
            elif kind == "cover":
                self._set_cover(*payload)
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
        artist = self._status or str(state.get("artist") or "").strip() or "YouTube Music"
        previous_position = self._last_position
        self._last_position = position
        # Al terminar, el navegador puede mantener la barra llena mientras
        # carga la siguiente pista. Se recuerda ese estado hasta que llegue
        # una posición del principio.
        if duration > 0 and position >= duration - TRACK_END_GRACE and not playing and not paused:
            self._awaiting_next = True
        elif self._awaiting_next and (paused or position <= 2.0
                                      or position < duration - TRACK_END_GRACE):
            self._awaiting_next = False
        # Si la posición vuelve al principio, hay canción nueva aunque el id
        # tarde en cambiar (o se repita la misma pista).
        rewound = (previous_position >= max(1.0, duration - 5.0) and position <= 2.0
                   and time.monotonic() >= self._seek_grace_until)
        new_song = self._is_new_song(state, title)
        if rewound and not new_song:
            new_song = True
            self._song_key = str(state.get("id") or "").strip() or title
        if new_song:
            # El navegador tarda un instante en reiniciar el vídeo: durante uno
            # o dos sondeos siguen llegando la posición y la duración de la
            # canción anterior. Se fija la posición en cero también en el
            # estado: al recargar la portada, _rebuild_backdrop vuelve a pintar
            # la barra con _bar_value() y, si no, usaría la posición vieja.
            self._awaiting_next = False
            position = 0.0
            state = {**state, "position": 0.0}
            self._state = state
            self._seeking = None
            self._seeking_bar = False
            if self._seen_song:
                # Cambio real de canción: mantener la barra a cero hasta que el
                # navegador informe de una posición del principio.
                self._fresh_until = time.monotonic() + NEW_SONG_GRACE
            self._seen_song = True
            _forget_state()
            self._refresh_state()
        elif self._fresh_until:
            if position <= 2.0:
                self._fresh_until = 0.0
            elif time.monotonic() < self._fresh_until:
                position = 0.0
                state = {**state, "position": 0.0}
                self._state = state
            else:
                self._fresh_until = 0.0
        signature = (title, artist, playing, paused, duration,
                     bool(state.get("liked")), bool(state.get("shuffle")),
                     state.get("volume"), str(state.get("art") or ""), self._status)
        if not new_song and signature == self._last_signature:
            # Solo cambió la posición: se actualiza el reloj y la barra sin
            # volver a medir textos, portada ni botones (eso causaba tirones
            # cada 0,7 s en el fondo).
            fraction = self._display_fraction(position, duration, playing)
            if self._seeking is not None:
                fraction = self._seeking
            fraction = max(0.0, min(1.0, fraction))
            self.pip_canvas.itemconfigure(self.elapsed, text=clock(position))
            self._paint_bar(fraction)
            self._paint_strip_bar(fraction)
            return
        self._last_signature = signature
        self._apply_text(title or "Sin reproducción", artist)
        g = self._glyphs
        pip = self.pip_canvas
        pip.itemconfigure(self.title, text=self._fit_text(
            title or "Sin reproducción", self._pip_title_font, self._pip_title_width))
        pip.itemconfigure(self.artist, text=self._fit_text(
            self._status or str(state.get("artist") or "").strip()
            or "YouTube Music en el navegador de Zero",
            self._pip_artist_font, self._pip_text_width))
        pip.itemconfigure(self.play, text=g["pause"] if playing else g["play"])
        self.strip_canvas.itemconfigure(self.strip_play, text=g["pause"] if playing else g["play"])
        pip.itemconfigure(self.like, text=g["heart_on"] if state.get("liked") else g["heart"])
        self.strip_canvas.itemconfigure(self.strip_like,
                                        text=g["heart_on"] if state.get("liked") else g["heart"])
        pip.itemconfigure(self.elapsed, text=clock(position))
        pip.itemconfigure(self.total, text=clock(duration))
        fraction = self._display_fraction(position, duration, playing)
        if self._seeking is not None:
            fraction = self._seeking
        fraction = max(0.0, min(1.0, fraction))
        self._paint_bar(fraction)
        self._paint_strip_bar(fraction)
        self._like = bool(state.get("liked"))
        self._shuffle = bool(state.get("shuffle"))
        volume = state.get("volume")
        if isinstance(volume, (int, float)) and self._accept_polled_volume():
            self._volume = max(0.0, min(1.0, float(volume) / 100))
            self._paint_volume()
        self._set_enabled(bool(title) and (playing or paused))
        art = str(state.get("art") or "").strip()
        if art:
            self._load_cover(art)
        elif not title:
            self._clear_cover()

    def _is_new_song(self, state, title):
        """¿Cambió la canción? Entonces el reloj y el fondo empiezan de cero."""
        video = str(state.get("id") or "").strip()
        # El identificador del vídeo manda: el título cambia con adornos («• 2026»)
        # y un cambio de texto no puede reiniciar el reloj una y otra vez.
        key = video or title
        if not key:
            self._song_key = None
            return False
        if key == self._song_key:
            return False
        self._song_key = key
        return True

    def _drain_soon(self):
        """Recoge la respuesta pedida por adelantado, si la ventana sigue viva."""
        self._drain_job = None
        if self.alive:
            self._drain()

    def _refresh_state(self):
        """Pide el estado ya: en un cambio de canción no vale esperar 0,7 s."""
        if self._busy or not self._needs_frames():
            return
        self._busy = True
        threading.Thread(target=self._poll, daemon=True, name="zero-mini-poll").start()
        # El sondeo normal solo recoge la respuesta cada 0,7 s: se hace antes.
        self._drain_job = self.strip.after(200, self._drain_soon)

    def _set_enabled(self, enabled):
        self._enabled = enabled
        # Con un juego de símbolos con color propio (cyberpunk) los iconos de la
        # PiP llevan el mismo tono que los de la barra.
        idle = self._pip_icon_colour() if enabled else ui_theme.MUTED
        text = ui_theme.TEXT if enabled else ui_theme.MUTED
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
        pip = self.pip_canvas
        for key, item in self._pip_buttons.items():
            colour = idle if enabled else ui_theme.MUTED
            if key == "like" and self._like:
                colour = ui_theme.SIGNAL
            elif key == "shuffle" and self._shuffle:
                colour = ui_theme.ACCENT
            elif key == "volume":
                # El volumen siempre se puede tocar: su icono no se apaga.
                colour = self._pip_icon_colour()
            pip.itemconfigure(item, fill=colour)

    def _paint_bar(self, fraction):
        canvas = self.pip_canvas
        left, top, right, bottom = self._pip_bar_rect
        middle = (top + bottom) / 2
        radius = max(3, self.px(3))
        width = self.px(3)
        track, progress = self._bar_colours()
        # El tirador se dibuja siempre: antes desaparecía cuando la posición era 0.
        point = min(max(left + (right - left) * fraction, left + radius), right - radius)
        items = self._pip_bar_items
        try:
            if items is None or not all(canvas.type(item) for item in items):
                items = (
                    canvas.create_line(left, middle, right, middle, fill=track,
                                       width=width, capstyle="round", tags=("pip-track",)),
                    canvas.create_line(left, middle, left, middle, fill=progress,
                                       width=width, capstyle="round", tags=("pip-progress",)),
                    canvas.create_oval(point - radius, middle - radius,
                                       point + radius, middle + radius,
                                       fill=progress, outline="", tags=("pip-thumb",)),
                )
                self._pip_bar_items = items
            track_item, progress_item, thumb_item = items
            canvas.coords(track_item, left, middle, right, middle)
            canvas.itemconfigure(track_item, fill=track, width=width)
            canvas.coords(progress_item, left, middle, point, middle)
            canvas.itemconfigure(progress_item, fill=progress, width=width,
                                 state="normal" if fraction > 0 else "hidden")
            canvas.coords(thumb_item, point - radius, middle - radius,
                          point + radius, middle + radius)
            canvas.itemconfigure(thumb_item,
                                 fill=progress if fraction > 0 else ui_theme.MUTED)
        except tk.TclError:
            self._pip_bar_items = None

    def _bar_colours(self):
        """Carril y avance con los colores del álbum."""
        track, progress = album_backdrop.palette_colors(self._palette)
        # El acento de la portada está garantizado con cuerpo: con carátulas
        # casi negras el avance se perdía sobre el fondo y la barra parecía
        # vacía. El carril sigue siendo discreto.
        accent = accent_from_palette(self._palette)
        return ("#%02x%02x%02x" % track,
                accent or "#%02x%02x%02x" % progress)

    def _strip_bar_span(self):
        """Tramo de la línea de progreso, dentro de la curva si hay esquinas."""
        inset = self._strip_radius() if self._rounded else 0
        return inset, max(inset + 1, self._strip_width - inset)

    def _paint_strip_bar(self, fraction):
        s = self.s
        canvas = self.strip_canvas
        track, progress = self._bar_colours()
        left, right = self._strip_bar_span()
        y = s(46)
        canvas.coords(self.strip_bar_track, left, y, right, y)
        canvas.itemconfigure(self.strip_bar_track, fill=track, width=max(1, s(2)))
        end = left + (right - left) * max(0.0, min(1.0, fraction))
        canvas.coords(self.strip_bar, left, y, end, y)
        # Sin avance no se dibuja el punto de la esquina: el carril ya se ve.
        canvas.itemconfigure(self.strip_bar, state="normal" if fraction > 0 else "hidden",
                             fill=progress, width=max(1, s(2)))

    def _bar_fraction(self, event):
        left, _top, right, _bottom = self._pip_bar_rect
        return max(0.0, min(1.0, (event.x - left) / max(1, right - left)))

    def _bar_press(self, event):
        self._seeking = self._bar_fraction(event)
        self._paint_bar(self._seeking)

    def _bar_move(self, event):
        if self._seeking is None:
            return
        self._seeking = self._bar_fraction(event)
        self._paint_bar(self._seeking)
        self.pip_canvas.itemconfigure(
            self.elapsed, text=clock(seek_seconds(self._seeking, self._state.get("duration"))))

    def _bar_release(self, event):
        if self._seeking is None:
            return
        fraction = self._bar_fraction(event)
        self._seeking = None
        self._seek_grace_until = time.monotonic() + 3.0
        self._send("seek", seek_seconds(fraction, self._state.get("duration") or 0))

    def _status_message(self, message, *, reset=True):
        self._status = message
        try:
            self.pip_canvas.itemconfigure(
                self.artist, text=self._fit_text(message, self._pip_artist_font,
                                                self._pip_text_width))
        except tk.TclError:
            pass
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
            colors, (self._strip_width, self._bar_height), 0.0, "fijo", self._edge, 0.0)
        self._paint_strip_background(frame)
        self._build_strip_scene(colors, "fijo")
        self._paint_feathers()
        self._build_pip_scene(colors, "fijo")
        self._paint_pip_frame(0.0)

    def _build_pip_scene(self, colors, pattern):
        """Prepara el fondo de la tarjeta para dibujarlo al vuelo."""
        previous = (self._pip_scene, list(self._pip_colors), self._pip_pattern,
                    self._pip_dims)
        self._pip_colors = list(colors)
        self._pip_pattern = pattern
        self._pip_dims = self._pip_size()
        self._pip_mask = None
        self._pip_card = None
        self._pip_photo = None
        try:
            self._pip_scene = album_backdrop.scene(colors, self._pip_dims, pattern,
                                                   0.0, not self._rounded)
        except Exception:
            self._pip_scene = None
        scene, old_colors, old_pattern, old_dims = previous
        # Primera vez o cambio de tamaño: los fondos no se pueden fundir.
        if old_dims is None or old_dims != self._pip_dims:
            self._pip_old = None
            self._pip_old_frame = None
            return
        if (old_colors, old_pattern) == (self._pip_colors, pattern):
            return
        # El fondo de la canción anterior se funde con el nuevo.
        self._pip_old = (scene, old_colors, old_pattern)
        self._pip_old_frame = None
        self._pip_fade_at = time.monotonic()
        self._start_fade()

    def _apply_rounded(self, rounded):
        """Esquinas redondeadas de la barra: se recortan con el color clave."""
        rounded = bool(rounded)
        if rounded == self._rounded and self._rounded_ready:
            return
        self._rounded = rounded
        self._rounded_ready = True
        self._strip_mask = None
        self._strip_card = None
        try:
            # Con el ajuste apagado no se toca la clave: ningún color del álbum
            # puede volverse transparente por accidente.
            self.strip.attributes("-transparentcolor", STRIP_KEY if rounded else "")
        except tk.TclError:
            pass
        self._layout_strip()
        self._paint_strip_bar(self._bar_value())
        self._place_wings()
        self._repaint_strip()

    def _strip_radius(self):
        """Radio de las esquinas: media altura, para un extremo semicircular."""
        return max(2, self._bar_height // 2)

    def _round_strip_frame(self, frame):
        """Recorta las esquinas con el color clave: la barra acaba en curva."""
        width, height = frame.size
        radius = self._strip_radius()
        if (self._strip_mask is None or self._strip_card is None
                or self._strip_card.size != (width, height)
                or self._strip_radius_used != radius):
            self._strip_mask = rounded_mask((width, height), radius)
            self._strip_radius_used = radius
            self._strip_card = Image.new("RGB", (width, height), STRIP_KEY_RGB)
        card = self._strip_card
        # Sin canto: la curva es la propia forma de la barra, no un marco.
        card.paste(frame.convert("RGB"), (0, 0), self._strip_mask)
        return card

    def _paint_strip_background(self, image):
        """Pinta el fondo de la franja sobre una sola imagen que se reescribe.

        Una sola PhotoImage (en vez de una por fotograma) permite fundir dos
        fotogramas con `mix_image` y ahorra memoria con los bucles largos.
        """
        if image is None:
            return
        if self._rounded:
            image = self._round_strip_frame(image)
        try:
            if (self._bg_photo is None
                    or (self._bg_photo.width(), self._bg_photo.height()) != image.size):
                self._bg_photo = ImageTk.PhotoImage(image, master=self.strip)
                self.strip_canvas.itemconfigure(self._bg_item, image=self._bg_photo)
                self.strip_canvas.tag_lower(self._bg_item)
            else:
                self._bg_photo.paste(image)
        except tk.TclError:
            self._bg_photo = None

    def _repaint_strip(self):
        """Vuelve a pintar el fondo y los degradados en la fase actual."""
        if not self._strip_shown:
            return
        frame = self._strip_frame(self._phase)
        if frame is None:
            return
        self._paint_strip_background(frame)
        self._edge_key = None
        self._paint_strip_edge(frame)

    def _set_cover(self, small, large, url, source=None):
        if url != self._cover_url or not self.alive:
            return
        previous = (self._cover_small, self._cover_large)
        self._cover_image = source
        self._cover_small, self._cover_large = small, large
        try:
            self._photo = ImageTk.PhotoImage(small, master=self.strip)
            self._photo_pip = ImageTk.PhotoImage(large, master=self.pip)
            self.strip_canvas.itemconfigure(self.strip_cover, image=self._photo)
            self.pip_canvas.itemconfigure(self.pip_cover, image=self._photo_pip)
            self.pip_canvas.itemconfigure(self._pip_cover_card, state="hidden")
            self.pip_canvas.itemconfigure(self._pip_cover_note, state="hidden")
        except tk.TclError:
            self._photo = self._photo_pip = None
        if None not in previous and self._photo is not None:
            # La portada nueva entra fundida desde la de la canción anterior.
            self._cover_old = previous
            self._cover_at = time.monotonic()
            self._start_fade()
        self._rebuild_backdrop()

    def _paint_cover_fade(self):
        if self._cover_old is None:
            return
        progress = self._progress(self._cover_at)
        if progress >= 1.0 or self._photo is None or self._photo_pip is None:
            self._cover_old = None
            return
        small, large = self._cover_old
        try:
            self._photo.paste(mix_image(small, self._cover_small, progress))
            self._photo_pip.paste(mix_image(large, self._cover_large, progress))
        except tk.TclError:
            self._cover_old = None

    def _advance_speed(self):
        """Vueltas por segundo, con la reacción al sonido acotada a la base."""
        return animation_speed(
            self._speed,
            playing=not self._idle(),
            reactive=self._reactive,
            level=self._level.value,
            gain=self._gain,
        )

    def _frame_interval(self, advance=None):
        """Milisegundos entre turnos: uno por refresco del monitor."""
        return max(1, int(round(1000.0 / max(24, self._fps))))

    def _rebuild_backdrop(self):
        """Prepara el fondo animado sin reiniciar el bucle si nada cambió."""
        image = self._cover_image
        colors = (album_backdrop.dominant_colors(image) if image is not None
                  else [(32, 62, 66), (17, 24, 24)])
        fingerprint = (tuple(colors), self._pattern, self._fps, self._strip_width,
                       self._bar_height, self._rounded, self._edge)
        if fingerprint == self._fingerprint:
            return
        self._fingerprint = fingerprint
        self._palette = list(colors)
        # Los iconos toman el acento de la portada; sin carátula, el del juego.
        accent = accent_from_palette(colors) if image is not None else self._icon_colour
        if accent and accent != self._icon_accent:
            self._icon_accent = accent
            self._set_enabled(self._enabled)
        self._paint_pip_colours()
        self._paint_bar(self._seeking if self._seeking is not None else self._bar_value())
        self._paint_strip_bar(self._bar_value())
        # Los dos fondos se dibujan al vuelo: solo hace falta la escena del patrón.
        self._build_strip_scene(colors, self._pattern)
        self._build_pip_scene(colors, self._pattern)
        self._paint_strip_background(self._strip_frame(self._phase))
        self._paint_pip_frame(self._phase)
        self._start_frames()
        self._start_fade()

    def _build_strip_scene(self, colors, pattern):
        """Escena del fondo de la franja (o None si el patrón es un degradado)."""
        previous = (self._strip_scene, list(self._strip_colors), self._strip_pattern,
                    self._strip_dims)
        self._strip_colors = list(colors)
        self._strip_pattern = pattern
        self._strip_dims = (self._strip_width, self._bar_height)
        try:
            self._strip_scene = album_backdrop.scene(colors, self._strip_dims, pattern,
                                                     0.0, not self._rounded)
        except Exception:
            self._strip_scene = None
        scene, old_colors, old_pattern, old_dims = previous
        if old_dims is None or old_dims != self._strip_dims:
            self._strip_old = None
            return
        if (old_colors, old_pattern) == (self._strip_colors, pattern):
            return
        # El fondo de la canción anterior se funde con el nuevo.
        self._strip_old = (scene, old_colors, old_pattern)
        self._strip_old_frame = None
        self._fade_at = time.monotonic()

    def _render_strip_background(self, scene, colors, pattern, phase):
        try:
            if scene is not None:
                return scene.frame(phase)
            return album_backdrop.frame_image(
                colors, self._strip_dims, phase, pattern, self._edge, 0.0)
        except Exception:
            return None

    def _glow(self, image):
        """Brillo del fondo según el volumen: la barra se ve latir con la música."""
        if not self._reactive or image is None:
            return image
        level = min(1.0, self._level.value * 2.0 * self._gain)
        if level < 0.04:
            return image
        try:
            return ImageEnhance.Brightness(image).enhance(1.0 + 0.30 * level)
        except Exception:
            return image

    def _strip_frame(self, phase):
        """Fotograma del fondo de la franja en esa fase, fundido si toca."""
        if self._strip_dims is None:
            return None
        image = self._render_strip_background(self._strip_scene, self._strip_colors,
                                              self._strip_pattern, phase)
        if image is None:
            return None
        previous = self._strip_old
        if previous is not None:
            progress = self._progress(self._fade_at)
            if progress >= 1.0:
                self._strip_old = None
                self._strip_old_frame = None
            else:
                scene, colors, pattern = previous
                if self._strip_old_frame is None:
                    self._strip_old_frame = self._render_strip_background(
                        scene, colors, pattern, phase)
                old = self._strip_old_frame
                if old is not None:
                    image = mix_image(old, image, progress)
        # Se guarda el último: reafirmar la ventana no obliga a dibujarlo otra vez.
        self._last_frame = image
        return image

    def _paint_strip_edge(self, frame):
        """Degradados laterales: solo se repintan cuando cambia el borde."""
        if self._rounded or frame is None or not self._edge_frames_ready():
            return
        edge = self._edge_image(frame)
        key = edge.tobytes()
        if key == self._edge_key:
            return
        self._edge_key = key
        self._paint_frame(edge)

    def _edge_frames_ready(self):
        """Hay franja de degradados que pintar."""
        return self._wings is not None and self._wings_shown

    def _progress(self, started):
        """Cuánto lleva el fundido que arrancó en ese instante, de 0 a 1."""
        return max(0.0, min(1.0, (time.monotonic() - started) / TRANSITION_S))

    def _fading(self):
        return (self._strip_old is not None or self._pip_old is not None
                or self._cover_old is not None)

    def _start_fade(self):
        """Un solo temporizador para todos los fundidos del cambio de canción."""
        if self._fade_job is None and self.alive:
            self._fade_job = self.strip.after(FADE_MS, self._fade_step)

    def _fade_step(self):
        """Repinta los fundidos que no van con el bucle (parado, fijo o portada)."""
        self._fade_job = None
        if not self.alive:
            return
        self._paint_cover_fade()
        self._repaint_strip()
        if self.pip_visible:
            self._paint_pip_frame()
        if self._strip_old is not None and self._progress(self._fade_at) >= 1.0:
            self._strip_old = None
            self._strip_old_frame = None
        if self._pip_old is not None and self._progress(self._pip_fade_at) >= 1.0:
            self._pip_old = None
            self._pip_old_frame = None
        if self._fading():
            self._start_fade()

    def _needs_frames(self):
        """La franja o la tarjeta: mientras alguna se vea, el bucle debe correr."""
        return bool(self._strip_shown) or self.pip_visible

    def _start_frames(self):
        self._stop_frames()
        if self._pattern == "fijo" or not self._needs_frames():
            return
        self._last_anim_at = time.perf_counter()
        interval, advance = self._next_step()
        self._frame_job = self.strip.after(
            interval, lambda: self._animate(interval, advance, scheduled=True))

    def _idle(self):
        """Sin reproducción el fondo solo decora: va despacio y no gasta CPU."""
        return not bool((self._state or {}).get("playing"))

    def _next_step(self, advance=None):
        """Intervalo y avance del próximo turno."""
        advance = self._advance_speed() if advance is None else advance
        return self._frame_interval(advance), advance

    def _stop_frames(self):
        job, self._frame_job = self._frame_job, None
        if job is not None:
            try:
                self.strip.after_cancel(job)
            except tk.TclError:
                pass

    def _animate(self, interval, advance=None, *, scheduled=False):
        self._stop_frames()
        if not self.alive or not self._needs_frames():
            return
        if advance is None:
            advance = self._advance_speed()
        # La fase avanza con el tiempo real entre turnos, no con el intervalo
        # nominal: si Tk llega tarde, el fondo mantiene su velocidad en vez de
        # frenarse y dar un tirón. Las llamadas manuales siguen usando el
        # intervalo para que las pruebas sean deterministas.
        now = time.perf_counter()
        measured = now - self._last_anim_at if self._last_anim_at else 0.0
        self._last_anim_at = now
        step = max(interval / 1000.0, min(0.1, measured)) if scheduled else interval / 1000.0
        self._phase = (self._phase + advance * step) % 1.0
        self._pulse_alpha()
        if self._strip_shown and self._pattern != "fijo":
            frame = self._strip_frame(self._phase)
            if frame is not None:
                frame = self._glow(frame)
                self._last_frame = frame
                self._paint_strip_background(frame)
                self._paint_strip_edge(frame)
        # La tarjeta dibuja su propio fondo al vuelo: a los fps del monitor.
        if self.pip_visible and self._pattern != "fijo":
            self._paint_pip_frame()
        # El siguiente turno va a una hora fija (no «intervalo después de
        # terminar»), así el trabajo de cada turno no se suma al periodo.
        interval, advance = self._next_step(advance)
        now = time.perf_counter()
        deadline = self._tick_deadline
        if deadline is None or deadline < now:
            deadline = now + interval / 1000.0
        delay = max(1, int(round((deadline - now) * 1000)))
        self._tick_deadline = deadline + interval / 1000.0
        self._frame_job = self.strip.after(
            delay, lambda: self._animate(interval, advance, scheduled=True))

    # --------------------------------------------------------------- covers ---
    def _clear_cover(self):
        """Sin canción no se queda la carátula anterior pegada."""
        if not self._cover_url and self._cover_image is None:
            return
        self._cover_url = ""
        self._cover_image = None
        self._cover_small = self._cover_large = None
        self._cover_old = None
        self._photo = self._photo_pip = None
        self.strip_canvas.itemconfigure(self.strip_cover, image="")
        self.pip_canvas.itemconfigure(self.pip_cover, image="")
        self.pip_canvas.itemconfigure(self._pip_cover_card, state="normal")
        self.pip_canvas.itemconfigure(self._pip_cover_note, state="normal")
        self._rebuild_backdrop()

    @staticmethod
    def _rounded_cover(image, side):
        """Portada cuadrada con las esquinas redondeadas (alfa, no color clave)."""
        picture = image.resize((side, side), Image.Resampling.LANCZOS).convert("RGBA")
        radius = max(2, round(side * 0.16))
        picture.putalpha(rounded_mask((side, side), radius, smooth=True))
        return picture

    def _load_cover(self, url):
        if not url or url == self._cover_url:
            return
        self._cover_url = url
        # No se borra la portada anterior: si la nueva tarda en bajar, la tarjeta
        # se quedaría con el «sin carátula» y luego daría un salto. Se queda la
        # vieja hasta que llegue la nueva, y entonces se funde.
        strip_side = self.s(36)
        pip_side = self._pip_cover_side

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
                    small = self._rounded_cover(square, strip_side)
                    large = self._rounded_cover(square, pip_side)
                    source = square.copy()
            except Exception:
                return
            self._inbox.put(("cover", (small, large, url, source)))

        threading.Thread(target=work, daemon=True, name="zero-mini-cover").start()


