"""Visión en tiempo real para juegos (PvZ2), 100% local y adaptativa.

Todo se mide en fracciones del área del cliente de la ventana del juego, así que
funciona a cualquier resolución. Captura con PIL (mismo espacio que el ratón),
detecta soles por color, mide disponibilidad de semillas por saturación y actúa.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import ImageGrab

LOGS = Path("logs")
KNOWLEDGE_PATH = LOGS / "pvz_knowledge.json"
GAME_TITLE = "PvZ2 Gardendless"
# El titulo de la ventana cambia entre versiones ("com.pvzge.game-siw", "Cocos
# Creator | PvZ2_Gardendless"...), asi que no se puede depender de uno solo.
GAME_TITLE_HINTS = (
    "pvz2 gardendless",
    "pvz2_gardendless",
    "gardendless",
    "cocos creator",
    "com.pvzge.game",
    "pvzge",
)
GAME_PROCESS_HINTS = ("pvzge", "pvz2")

# Geometria relativa medida sobre una ventana de referencia 1920x1080.
LAWN_REL = (715 / 1920, 265 / 1080, 1700 / 1920, 960 / 1080)
COL_REL = [x / 1920 for x in (745, 855, 965, 1075, 1185, 1295, 1405, 1515, 1625)]
ROW_REL = [y / 1080 for y in (355, 480, 605, 730, 855)]
SEED_REL = {
    1: (0.371, 0.028, 0.437, 0.113),
    2: (0.4535, 0.028, 0.5195, 0.113),
    3: (0.5358, 0.028, 0.6018, 0.113),
    4: (0.6181, 0.028, 0.6841, 0.113),
    5: (0.371, 0.135, 0.437, 0.220),
    6: (0.4535, 0.135, 0.5195, 0.220),
    7: (0.5358, 0.135, 0.6018, 0.220),
    8: (0.6181, 0.135, 0.6841, 0.220),
}
LETS_ROCK_REL = (1655 / 1920, 975 / 1080)

# Mapa del mundo: hay que pulsar la ETIQUETA del numero, no el portal (el portal
# solo reacciona al hover). Medido sobre el mapa de Antiguo Egipto.
LEVEL_LABEL_REL = {
    1: (0.544, 0.483),
    2: (0.594, 0.501),
    3: (0.651, 0.520),
}
# Boton "A luchar" real dentro del area de cliente 1264x681.
FIGHT_REL = (0.874, 0.944)
# Zona libre a la derecha de la tarjeta de informacion de planta.
CARD_DISMISS_REL = (0.800, 0.620)
# Botones de la pantalla de resultado (fondo negro, medido 1264x681).
RESULT_RESTART_REL = (0.617, 0.891)
RESULT_EXIT_REL = (0.383, 0.891)
# Menu principal: cerrar aviso de actualizaciones y pulsar Play.
MENU_DIALOG_CLOSE_REL = (0.686, 0.179)
MENU_PLAY_REL = (0.499, 0.876)
# Panel de pausa: CONTINUAR esta centrado abajo.
PAUSE_CONTINUE_REL = (0.649, 0.665)
# Zona de cesped que usamos como huella de pantalla.
SCREEN_PRINT_REL = (0.37, 0.25, 0.89, 0.92)

# Separacion explicita de zonas: la barra de cartas se PULSA, el campo se PLANTA.
# Medido: las cartas acaban en y=0.220 y la primera fila de celdas empieza en y=0.257,
# asi que quedan separadas por una franja muerta que ningun clic debe usar.
CARDS_AREA_REL = (0.355, 0.010, 0.700, 0.235)
BOARD_AREA_REL = (0.360, 0.245, 0.895, 0.910)

ZONA_CARTAS = "cartas"
ZONA_CAMPO = "campo"
ZONA_FUERA = "fuera"


def region_of(x_rel: float, y_rel: float) -> str:
    """A que zona pertenece un punto relativo: cartas, campo o fuera."""
    if CARDS_AREA_REL[0] <= x_rel <= CARDS_AREA_REL[2] and CARDS_AREA_REL[1] <= y_rel <= CARDS_AREA_REL[3]:
        return ZONA_CARTAS
    if BOARD_AREA_REL[0] <= x_rel <= BOARD_AREA_REL[2] and BOARD_AREA_REL[1] <= y_rel <= BOARD_AREA_REL[3]:
        return ZONA_CAMPO
    return ZONA_FUERA


def region_of_box(box: Tuple[float, float, float, float]) -> str:
    """Zona de una caja entera; 'fuera' si no cabe completa en una sola zona."""
    zonas = {
        region_of(x, y)
        for x in (box[0], box[2])
        for y in (box[1], box[3])
    }
    if len(zonas) != 1:
        return ZONA_FUERA
    zona = zonas.pop()
    if zona == ZONA_CARTAS and box[3] > CARDS_AREA_REL[3]:
        return ZONA_FUERA
    if zona == ZONA_CAMPO and box[1] < BOARD_AREA_REL[1]:
        return ZONA_FUERA
    return zona


def layout_report() -> Dict[str, object]:
    """Comprueba que cartas y campo no se solapan y que cada cosa cae en su zona."""
    from tools.pvz_db import cell_rel_box

    solapadas = not (
        CARDS_AREA_REL[2] < BOARD_AREA_REL[0]
        or BOARD_AREA_REL[2] < CARDS_AREA_REL[0]
        or CARDS_AREA_REL[3] < BOARD_AREA_REL[1]
        or BOARD_AREA_REL[3] < CARDS_AREA_REL[1]
    )
    cartas_fuera = [
        slot for slot, box in SEED_REL.items() if region_of_box(box) != ZONA_CARTAS
    ]
    celdas_fuera = [
        (col, row)
        for col in range(9)
        for row in range(5)
        if region_of_box(cell_rel_box(col, row)) != ZONA_CAMPO
    ]
    return {
        "separadas": not solapadas,
        "franja_muerta": round(BOARD_AREA_REL[1] - CARDS_AREA_REL[3], 3),
        "cartas_mal_ubicadas": cartas_fuera,
        "celdas_mal_ubicadas": celdas_fuera,
        "cartas_area": CARDS_AREA_REL,
        "campo_area": BOARD_AREA_REL,
        "correcto": (not solapadas) and not cartas_fuera and not celdas_fuera,
    }

_user32 = ctypes.windll.user32


@dataclass
class WindowRect:
    left: int
    top: int
    width: int
    height: int

    def point(self, fx: float, fy: float) -> Tuple[int, int]:
        return int(self.left + fx * self.width), int(self.top + fy * self.height)


@dataclass
class GameState:
    suns: List[Tuple[int, int]] = field(default_factory=list)
    affordable: List[int] = field(default_factory=list)
    screen: str = "unknown"
    fps: float = 0.0


def _window_title(hwnd: int) -> str:
    length = _user32.GetWindowTextLengthW(hwnd)
    if not length:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    _user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def _process_name(hwnd: int) -> str:
    """Nombre del ejecutable dueno de la ventana, o '' si no se puede leer."""
    pid = wt.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED
    if not handle:
        return ""
    try:
        size = wt.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        if ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return buffer.value.rsplit("\\", 1)[-1].lower()
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)
    return ""


def find_game_window(title: str = "") -> Optional[int]:
    """Busca la ventana del juego por titulo; si cambio, por proceso.

    Depender del titulo exacto hacia que el bot se quedara ciego cuando el juego
    cambio el suyo, asi que ahora se comprueban varias pistas y el ejecutable.
    """
    if title:
        direct = _user32.FindWindowW(None, title) or None
        if direct:
            return direct
    for known in (GAME_TITLE, "Cocos Creator | PvZ2_Gardendless", "com.pvzge.game-siw"):
        direct = _user32.FindWindowW(None, known) or None
        if direct:
            return direct

    candidates: List[Tuple[int, int]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def _visit(hwnd, _lparam):
        if not _user32.IsWindowVisible(hwnd):
            return True
        blob = _window_title(hwnd).lower()
        process = _process_name(hwnd)
        matches = any(hint in blob for hint in GAME_TITLE_HINTS) or any(
            hint in process for hint in GAME_PROCESS_HINTS
        )
        if not matches:
            return True
        rect = wt.RECT()
        _user32.GetClientRect(hwnd, ctypes.byref(rect))
        area = max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
        if area > 200_000:
            candidates.append((area, hwnd))
        return True

    _user32.EnumWindows(_visit, 0)
    if not candidates:
        return None
    # La ventana del juego es la mas grande de las que coinciden.
    return max(candidates)[1]


def client_rect(hwnd: int) -> Optional[WindowRect]:
    rect = wt.RECT()
    if not _user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    origin = wt.POINT(0, 0)
    _user32.ClientToScreen(hwnd, ctypes.byref(origin))
    return WindowRect(origin.x, origin.y, rect.right - rect.left, rect.bottom - rect.top)


def focus_game(hwnd: int) -> bool:
    """Windows bloquea SetForegroundWindow; AttachThreadInput lo permite."""
    kernel32 = ctypes.windll.kernel32
    foreground = _user32.GetForegroundWindow()
    foreground_thread = _user32.GetWindowThreadProcessId(foreground, None)
    current_thread = kernel32.GetCurrentThreadId()
    _user32.AttachThreadInput(foreground_thread, current_thread, True)
    try:
        _user32.ShowWindow(hwnd, 9)
        _user32.SetForegroundWindow(hwnd)
        _user32.BringWindowToTop(hwnd)
    finally:
        _user32.AttachThreadInput(foreground_thread, current_thread, False)
    return _user32.GetForegroundWindow() == hwnd


class ScreenFeed:
    """Captura continua solo del rectángulo del juego."""

    def __init__(self, hwnd: int) -> None:
        self.hwnd = hwnd
        self._frame: Optional[np.ndarray] = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.fps = 0.0
        self._thread = threading.Thread(target=self._run, daemon=True, name="zero-screen")

    def start(self) -> "ScreenFeed":
        self._thread.start()
        return self

    def _run(self) -> None:
        frames = 0
        started = time.time()
        while not self._stop.is_set():
            rect = client_rect(self.hwnd)
            if not rect or rect.width < 200:
                time.sleep(0.2)
                continue
            bbox = (rect.left, rect.top, rect.left + rect.width, rect.top + rect.height)
            try:
                frame = np.array(ImageGrab.grab(bbox=bbox))[:, :, ::-1]
                with self._lock:
                    self._frame = frame
                frames += 1
            except Exception:
                time.sleep(0.05)
            elapsed = time.time() - started
            if elapsed >= 1.0:
                self.fps = frames / elapsed
                frames, started = 0, time.time()

    def grab(self) -> Optional[np.ndarray]:
        with self._lock:
            return None if self._frame is None else self._frame.copy()

    def stop(self) -> None:
        self._stop.set()


def detect_suns(frame: np.ndarray) -> List[Tuple[int, int]]:
    h, w = frame.shape[:2]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (18, 130, 180), (38, 255, 255))
    x1, y1, x2, y2 = LAWN_REL
    mask[: int(y1 * h) - 30, :] = 0
    mask[int(y2 * h):, :] = 0
    mask[:, : int(x1 * w) - 40] = 0
    mask[:, int(x2 * w) + 40:] = 0
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    found: List[Tuple[int, int]] = []
    for contour in contours:
        area = cv2.contourArea(contour)
        if 150 < area < 12000:
            (cx, cy), radius = cv2.minEnclosingCircle(contour)
            if radius > 8:
                found.append((int(cx), int(cy)))
    return found


def seed_saturation(frame: np.ndarray, slot: int) -> float:
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = SEED_REL[slot]
    region = frame[int(y1 * h):int(y2 * h), int(x1 * w):int(x2 * w)]
    if region.size == 0:
        return 0.0
    return float(cv2.cvtColor(region, cv2.COLOR_BGR2HSV)[:, :, 1].mean())


def screen_print(frame: np.ndarray) -> Tuple[float, float, float]:
    """Huella (brillo, saturacion, desviacion) del cesped: separa las pantallas."""
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = SCREEN_PRINT_REL
    lawn = frame[int(y1 * h):int(y2 * h), int(x1 * w):int(x2 * w)]
    if lawn.size == 0:
        return 0.0, 0.0, 0.0
    hsv = cv2.cvtColor(lawn, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(lawn, cv2.COLOR_BGR2GRAY)
    return float(gray.mean()), float(hsv[:, :, 1].mean()), float(gray.std())


def result_banner(frame: np.ndarray) -> str:
    """Devuelve 'victory'/'defeat' si es la pantalla de resultado, '' si no.

    Ambas ocupan casi toda la pantalla en negro con un rotulo grande y saturado.
    El verde del rotulo es derrota; cualquier otro tono, victoria.
    """
    h, w = frame.shape[:2]
    if frame.size == 0 or float(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).mean()) >= 60:
        return ""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    top = hsv[int(0.03 * h):int(0.50 * h), :]
    mask = cv2.inRange(top, (0, 140, 150), (179, 255, 255))
    if int(mask.sum() // 255) < 20000:
        return ""
    hues = top[:, :, 0][mask > 0]
    hue = float(hues.mean()) if hues.size else 0.0
    return "defeat" if 35 <= hue <= 95 else "victory"


def sun_counter_density(frame: np.ndarray) -> float:
    """Cuanto amarillo de sol hay en la esquina del contador.

    En partida siempre esta el icono con la cifra (medido: 0.04); en el menu principal
    no hay contador (0.00), y eso evita confundir el menu con una partida.
    """
    h, w = frame.shape[:2]
    zone = frame[int(0.00 * h):int(0.13 * h), int(0.02 * w):int(0.22 * w)]
    if zone.size == 0:
        return 0.0
    hsv = cv2.cvtColor(zone, cv2.COLOR_BGR2HSV)
    return float(cv2.inRange(hsv, (16, 160, 190), (38, 255, 255)).mean() / 255.0)


def pause_overlay(frame: np.ndarray) -> bool:
    """True si esta el panel de "Juego en pausa".

    Medido: el panel central es marron uniforme (densidad 0.70) mientras que en
    partida esa misma zona da 0.30. El juego se pausa solo al perder el foco, asi
    que confundirlo con la seleccion de semillas dejaba al bot sin jugar.
    """
    if frame is None or frame.size == 0:
        return False
    h, w = frame.shape[:2]
    zone = frame[int(0.30 * h):int(0.62 * h), int(0.24 * w):int(0.76 * w)]
    if zone.size == 0:
        return False
    hsv = cv2.cvtColor(zone, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (5, 90, 150), (25, 190, 235))
    return float(mask.mean() / 255) > 0.5


def classify_screen(frame: np.ndarray) -> str:
    """Umbrales medidos sobre capturas reales de cada pantalla.

    partida: brillo 166-175, sat 91-99 | seleccion de semillas: 148-153 / 122-128
    mapa de niveles: 95-97 / 191        | negro o carga: brillo < 60
    menu principal: sin contador de soles (densidad de sol 0.00 frente a 0.04)
    """
    if frame is None or getattr(frame, "size", 0) == 0:
        return "sin_ventana"
    banner = result_banner(frame)
    if banner:
        return banner
    brightness, saturation, _ = screen_print(frame)
    if brightness < 35:
        return "cutscene"
    if brightness < 60:
        return "dark"
    if saturation > 160:
        return "map"
    if pause_overlay(frame):
        return "pausa"
    if saturation > 110:
        return "seed_select"
    if sun_counter_density(frame) < 0.005:
        return "menu"
    return "playing"


def capture(hwnd: int) -> Optional[np.ndarray]:
    """Captura un fotograma BGR del area de cliente (mismo espacio que el raton)."""
    rect = client_rect(hwnd)
    if not rect:
        return None
    bbox = (rect.left, rect.top, rect.left + rect.width, rect.top + rect.height)
    try:
        return np.array(ImageGrab.grab(bbox=bbox))[:, :, ::-1]
    except OSError:
        return None


def find_portals(frame: np.ndarray) -> List[Tuple[float, float]]:
    """Centros relativos de los portales de nivel del mapa.

    Se detectan por color y tamano en vez de por coordenadas fijas: el mapa hace
    scroll y zoom, y las posiciones fijas dejaron de acertar tras reiniciar el juego.
    """
    h, w = frame.shape[:2]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (85, 120, 120), (115, 255, 255))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    portals: List[Tuple[float, float]] = []
    for contour in contours:
        area = cv2.contourArea(contour)
        if not (400 <= area <= 1500):
            continue
        center, radius = cv2.minEnclosingCircle(contour)
        if 14 <= radius <= 26:
            portals.append((center[0] / w, center[1] / h))
    return sorted(portals, key=lambda point: point[0])


def enter_level(hwnd: int = 0, level: int = 2, tries: int = 14, verbose: bool = True) -> str:
    """Lleva el juego hasta la partida desde el mapa, la tarjeta o la carga.

    Devuelve la pantalla final detectada; 'playing' significa exito.
    """
    import pyautogui

    hwnd = hwnd or find_game_window()
    if not hwnd:
        raise RuntimeError("No encuentro la ventana de PvZ2.")
    focus_game(hwnd)
    rect = client_rect(hwnd)
    if not rect:
        raise RuntimeError("No pude leer el area del juego.")

    screen = "unknown"
    result_hits = 0
    for _ in range(tries):
        frame = capture(hwnd)
        if frame is None:
            time.sleep(0.4)
            continue
        screen = classify_screen(frame)
        if verbose:
            print(f"[enter_level] pantalla={screen}")
        if screen == "playing":
            return screen
        if screen in ("victory", "defeat"):
            # REINICIAR vuelve a la seleccion de semillas; si falla, salimos al mapa.
            result_hits += 1
            target = RESULT_RESTART_REL if result_hits <= 2 else RESULT_EXIT_REL
            pyautogui.click(*rect.point(*target))
            time.sleep(3.0)
            continue
        if screen in ("dark", "cutscene"):
            time.sleep(1.0)
            continue
        if screen == "pausa":
            pyautogui.click(*rect.point(*PAUSE_CONTINUE_REL))
            time.sleep(1.2)
            continue
        if screen == "menu":
            # Puede haber un aviso de actualizaciones encima; se cierra y se pulsa Play.
            pyautogui.click(*rect.point(*MENU_DIALOG_CLOSE_REL))
            time.sleep(0.6)
            pyautogui.click(*rect.point(*MENU_PLAY_REL))
            time.sleep(2.5)
            continue
        if screen == "map":
            portals = find_portals(frame)
            if portals:
                target = portals[min(level, len(portals)) - 1]
                if verbose:
                    print(f"[enter_level] portal {level} en {target}")
            else:
                target = LEVEL_LABEL_REL.get(level, LEVEL_LABEL_REL[2])
            pyautogui.click(*rect.point(*target))
            time.sleep(1.8)
            continue
        if screen == "seed_select":
            # La tarjeta de informacion de una planta tapa parte del panel.
            pyautogui.click(*rect.point(*CARD_DISMISS_REL))
            time.sleep(0.3)
            pyautogui.click(*rect.point(*FIGHT_REL))
            time.sleep(2.4)
            continue
        time.sleep(0.5)
    return screen


def observe(frame: np.ndarray, fps: float = 0.0) -> GameState:
    return GameState(
        suns=detect_suns(frame),
        affordable=[slot for slot in SEED_REL if seed_saturation(frame, slot) > 62],
        screen=classify_screen(frame),
        fps=fps,
    )


def annotate(frame: np.ndarray, state: GameState) -> np.ndarray:
    canvas = frame.copy()
    h, w = canvas.shape[:2]
    x1, y1, x2, y2 = int(LAWN_REL[0] * w), int(LAWN_REL[1] * h), int(LAWN_REL[2] * w), int(LAWN_REL[3] * h)
    cv2.rectangle(canvas, (x1, y1), (x2, y2), (255, 255, 0), 2)
    for cx, cy in state.suns:
        cv2.circle(canvas, (cx, cy), 22, (0, 255, 255), 3)
    for slot, rel in SEED_REL.items():
        bx1, by1 = int(rel[0] * w), int(rel[1] * h)
        bx2, by2 = int(rel[2] * w), int(rel[3] * h)
        color = (0, 220, 0) if slot in state.affordable else (0, 0, 255)
        cv2.rectangle(canvas, (bx1, by1), (bx2, by2), color, 1)
    cv2.putText(
        canvas,
        f"{state.screen} suns={len(state.suns)} fps={state.fps:.0f}",
        (12, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2,
    )
    return canvas


def load_knowledge() -> Dict:
    if KNOWLEDGE_PATH.exists():
        try:
            return json.loads(KNOWLEDGE_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_knowledge(data: Dict) -> None:
    LOGS.mkdir(exist_ok=True)
    KNOWLEDGE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def snapshot(tag: str = "debug") -> Tuple[GameState, str]:
    hwnd = find_game_window()
    if not hwnd:
        raise RuntimeError("No encuentro la ventana del juego.")
    focus_game(hwnd)
    feed = ScreenFeed(hwnd).start()
    time.sleep(1.0)
    frame = feed.grab()
    fps = feed.fps
    feed.stop()
    if frame is None:
        raise RuntimeError("Sin captura.")
    state = observe(frame, fps)
    LOGS.mkdir(exist_ok=True)
    path = str(LOGS / f"vision-{tag}.png")
    cv2.imwrite(path, annotate(frame, state))
    return state, path


if __name__ == "__main__":
    state, path = snapshot()
    rect = client_rect(find_game_window() or 0)
    print(f"ventana={rect}")
    print(f"pantalla={state.screen} soles={len(state.suns)} fps={state.fps:.1f} disponibles={state.affordable}")
    print(f"captura={path}")
