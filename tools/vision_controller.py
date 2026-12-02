"""Controlador de PvZ2 con visión puntual + mapa de creencias (local).

Diferencias clave con un macro ciego:
- Mantiene un mapa de creencias del tablero y solo mide la celda que va a tocar.
- El sol y los nutrientes se recogen PASANDO EL CURSOR, sin clic.
- Verifica en pantalla que la planta apareció y, si no, no la da por puesta.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import cv2
import numpy as np
import pyautogui

from tools.pvz_belief import BeliefMap
from tools.pvz_db import COL_REL, ROW_REL, SEED_CENTER, PvzDB, cell_rel_box
from tools.pvz_cells import is_occupied
from tools.pvz_signals import danger_rows, seed_ready
from tools.vision_play import (
    LOGS,
    PAUSE_CONTINUE_REL,
    ZONA_CAMPO,
    ZONA_CARTAS,
    ScreenFeed,
    classify_screen,
    client_rect,
    find_game_window,
    focus_game,
    layout_report,
    region_of,
    region_of_box,
    seed_saturation,
)

LAWN_REL = (0.365, 0.245, 0.890, 0.920)
FAST_FORWARD = (0.845, 0.075)
DAMAGE_SLOT = 7  # Cactus: dispara a todo el carril


def detect_suns(frame: np.ndarray) -> List[Tuple[int, int]]:
    h, w = frame.shape[:2]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (16, 165, 200), (38, 255, 255))
    x1, y1, x2, y2 = LAWN_REL
    mask[: int(y1 * h)] = 0
    mask[int(y2 * h):] = 0
    mask[:, : int(x1 * w)] = 0
    mask[:, int(x2 * w):] = 0
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    found: List[Tuple[int, int]] = []
    for contour in contours:
        area = cv2.contourArea(contour)
        if 250 < area < 9000:
            (cx, cy), radius = cv2.minEnclosingCircle(contour)
            if radius > 10:
                found.append((int(cx), int(cy)))
    return found


def detect_nutrients(frame: np.ndarray) -> List[Tuple[int, int]]:
    """Nutrientes/plant food: verde intenso brillante sobre el cesped."""
    h, w = frame.shape[:2]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (35, 140, 140), (85, 255, 255))
    x1, y1, x2, y2 = LAWN_REL
    mask[: int(y1 * h)] = 0
    mask[int(y2 * h):] = 0
    mask[:, : int(x1 * w)] = 0
    mask[:, int(x2 * w):] = 0
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    found = []
    for contour in contours:
        area = cv2.contourArea(contour)
        if 400 < area < 9000:
            (cx, cy), radius = cv2.minEnclosingCircle(contour)
            if radius > 12:
                found.append((int(cx), int(cy)))
    return found


def lawn_texture(frame: np.ndarray, row: int) -> float:
    h, w = frame.shape[:2]
    box = cell_rel_box(6, row)
    patch = frame[int(box[1] * h):int(box[3] * h), int(box[0] * w):int(box[2] * w)]
    if patch.size == 0:
        return 0.0
    return float(cv2.Laplacian(cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY), cv2.CV_32F).var())


class VisionPlayer:
    def __init__(
        self,
        lanes_to_fill: int = 4,
        seed_slot: int = 7,
        verbose: bool = True,
        tag: str = "",
        front_slot: Optional[int] = None,
        front_lanes: int = 1,
    ) -> None:
        self.hwnd = find_game_window()
        if not self.hwnd:
            raise RuntimeError("No encuentro la ventana de PvZ2.")
        self.lanes_to_fill = lanes_to_fill
        self.seed_slot = seed_slot
        # Estrategia de dos plantas: una delantera que aguante y otra detras que haga dano.
        self.front_slot = front_slot
        self.front_lanes = max(0, front_lanes)
        self.verbose = verbose
        self.tag = tag or time.strftime("%m%d-%H%M%S")
        self.db = PvzDB()
        self.belief = BeliefMap()
        self.log_path = LOGS / "vision-play.log"
        self.planted: Set[Tuple[int, int]] = set()
        self.suns = 0
        self.nutrients = 0
        self.attempts = 0
        self.failures = 0
        self._feed: Optional[ScreenFeed] = None
        # Orden de filas segun amenaza; se recalcula durante la partida.
        self._row_order: List[int] = list(range(5))
        self._last_threat = 0.0
        self.aborted = False
        self.pauses = 0
        self.real_sun: Optional[int] = None
        self._last_truth = 0.0
        # Cooldown de recarga aprendido de los intervalos reales entre plantaciones.
        self.gaps: Dict[int, List[float]] = {}
        self._last_plant: Dict[int, float] = {}

    def _input(self, action: str, *args) -> bool:
        """Accion de raton. False si el usuario activo el fail-safe (esquina)."""
        try:
            if action == "move":
                pyautogui.moveTo(*args)
            else:
                pyautogui.click(*args)
            return True
        except pyautogui.FailSafeException:
            self.aborted = True
            self.log("fail-safe: raton en la esquina, cerrando la sesion")
            return False

    def cooldown(self, slot: int) -> float:
        gaps = self.gaps.get(slot)
        if not gaps:
            return 0.0
        ordered = sorted(gaps)
        return ordered[len(ordered) // 2]

    def ready(self, slot: int) -> bool:
        last = self._last_plant.get(slot)
        if last is None:
            return True
        return time.time() - last >= self.cooldown(slot) * 0.92

    # Medido con pares reales antes/despues: cesped vacio 600-1100, planta 3700-4800.
    TEXTURE_EMPTY_MAX = 1400.0

    def _probe_cell(self, frame: np.ndarray, col: int, row: int) -> Optional[bool]:
        """True si la celda parece ocupada. Usa el detector entrenado si existe."""
        box = cell_rel_box(col, row)
        if region_of_box(box) != ZONA_CAMPO:
            # Nunca se mide fuera del campo: ahi estan las cartas y la interfaz.
            self.log(f"celda {col},{row} fuera del campo: no se mide")
            return None
        h, w = frame.shape[:2]
        patch = frame[int(box[1] * h):int(box[3] * h), int(box[0] * w):int(box[2] * w)]
        if patch.size == 0:
            return None
        learned = is_occupied(patch)
        if learned is not None:
            return learned
        grey = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
        return float(cv2.Laplacian(grey, cv2.CV_32F).var()) > self.TEXTURE_EMPTY_MAX

    def _safe_point(self, x_rel: float, y_rel: float, zona: str) -> bool:
        """True si el punto cae en la zona esperada (cartas o campo)."""
        real = region_of(x_rel, y_rel)
        if real == zona:
            return True
        self.log(f"clic bloqueado en ({x_rel:.3f},{y_rel:.3f}): zona {real}, se esperaba {zona}")
        return False

    def _save_cooldowns(self, cooldowns: Dict[int, float]) -> None:
        """Guarda los tiempos de recarga medidos para que el asistente los recuerde."""
        if not cooldowns:
            return
        try:
            from tools import pvz_lore

            for slot, seconds in cooldowns.items():
                pvz_lore.record("timing", f"slot {slot}", f"recarga_slot_{slot}", seconds, "medido")
        except Exception:  # noqa: BLE001 - la DB de lore es opcional
            pass

    def log(self, message: str) -> None:
        try:
            LOGS.mkdir(exist_ok=True)
            with open(self.log_path, "a", encoding="utf-8") as handle:
                handle.write(f"{time.strftime('%H:%M:%S')} {message}\n")
        except OSError:
            pass
        if self.verbose:
            print(message)

    def _plan(self) -> List[Tuple[int, int, int]]:
        plan: List[Tuple[int, int, int]] = []
        for col in range(self.lanes_to_fill):
            slot = self.seed_slot
            if self.front_slot is not None and col < self.front_lanes:
                slot = self.front_slot
            for row in self._row_order:
                plan.append((col, row, slot))
        return plan

    def _sync_truth(self) -> Optional[int]:
        """Sincroniza las creencias con el estado real del juego, si esta accesible.

        Con DevTools no hace falta adivinar: el juego dice que planta hay en cada
        celda y cuantos soles hay. Devuelve los soles, o None si no hay acceso.
        """
        try:
            from tools.pvz_devtools import game_state

            state = game_state()
        except Exception:  # noqa: BLE001 - DevTools es opcional
            return None
        if not state.get("devtools") or "plantas" not in state:
            return None
        if not state.get("tablero"):
            # Sin tablero (menu, carga o pestana equivocada) no se sincroniza nada:
            # un tablero vacio marcaria las 45 celdas como libres y el bot plantaria encima.
            return None
        planted = state.get("plantas") or {}
        for col in range(9):
            for row in range(5):
                name = planted.get((col, row))
                if name:
                    self.belief.observe_plant(col, row, slot=-1, reason=f"juego:{name}")
                    self.planted.add((col, row))
                elif self.belief.belief(col, row) is None and (col, row) not in self.planted:
                    # Solo se marca vacia si el juego no la menciona y no la plantamos.
                    self.belief.observe_empty(col, row, reason="juego")
        sun = state.get("soles")
        return sun if isinstance(sun, int) else None

    def run(self, seconds: float = 60.0, shot_every: float = 8.0) -> Dict:
        focus_game(self.hwnd)
        rect = client_rect(self.hwnd)
        if not rect:
            raise RuntimeError("No pude leer la ventana.")

        # El etiquetado local corta la herencia de plantas entre partidas con este marcador.
        self.log(f"INICIO tag={self.tag}")
        layout = layout_report()
        self.log(f"zonas: {json.dumps(layout, ensure_ascii=False)}")
        if not layout.get("correcto"):
            raise RuntimeError(f"geometria de cartas/campo invalida: {layout}")

        real_sun = self._sync_truth()
        if real_sun is not None:
            self.real_sun = real_sun
        self.log(f"verdad del juego: {'accesible' if real_sun is not None else 'no disponible'}")
        self._last_truth = time.time()

        self._feed = ScreenFeed(self.hwnd).start()
        time.sleep(0.9)

        frame = self._feed.grab()
        if frame is None:
            raise RuntimeError("Sin captura inicial.")

        self.db.learn_icons(frame)
        if len(self.db.empty) < 10:
            learned = self.db.learn_empty(frame)
            self.log(f"aprendidas {learned} celdas vacias")
        self.log(f"DB: {json.dumps(self.db.describe(), ensure_ascii=False)[:220]}")

        started = time.time()
        last_shot = 0.0
        reason = "tiempo"
        off_screen = 0

        while time.time() - started < seconds:
            frame = self._feed.grab()
            if frame is None:
                time.sleep(0.1)
                continue

            current = classify_screen(frame)
            if current == "pausa":
                # El juego se pausa solo al perder el foco: se reanuda y se sigue.
                self._input("click", *rect.point(*PAUSE_CONTINUE_REL))
                self.pauses += 1
                self.log("pausa detectada: continuando")
                time.sleep(0.8)
                off_screen = 0
                continue
            if current != "playing":
                # Exige varios frames seguidos: un fundido dura uno o dos.
                off_screen += 1
                if off_screen >= 3:
                    reason = f"pantalla={current} (fin de nivel o carga)"
                    break
                time.sleep(0.5)
                continue
            off_screen = 0

            # Sol y nutrientes: solo pasar el cursor por encima.
            for sx, sy in detect_suns(frame):
                if not self._input("move", rect.left + sx, rect.top + sy):
                    break
                self.suns += 1
                if self.db.sun_hist is None:
                    self.db.learn_sun(frame, sx, sy)
            for nx, ny in detect_nutrients(frame):
                if not self._input("move", rect.left + nx, rect.top + ny):
                    break
                self.nutrients += 1
            if self.aborted:
                reason = "fail-safe"
                break

            # Reordenar filas por amenaza cada 8 s: primero donde ya hay zombies.
            if time.time() - self._last_threat >= 8.0:
                self._last_threat = time.time()
                threats = danger_rows(frame)
                if threats:
                    self._row_order = [row for row, _ in sorted(threats, key=lambda x: -x[1])]

            # Resincronizar con el estado real cada 5 s (si DevTools esta abierto).
            if time.time() - self._last_truth >= 5.0:
                self._last_truth = time.time()
                fresh_sun = self._sync_truth()
                if fresh_sun is not None:
                    self.real_sun = fresh_sun

            # Elegir la primera celda del plan que el mapa de creencias vea libre.
            # Solo se mide con vision la celda de la que no se sabe nada.
            target = self.belief.choose_target(
                ((c, r, s) for c, r, s in self._plan() if (c, r) not in self.planted),
                probe=lambda c, r: self._probe_cell(frame, c, r),
            )
            if target is None:
                time.sleep(0.2)
                continue

            col, row, slot = target
            if not self.ready(slot):
                # La carta sigue recargando: esperar aqui evita clics inutiles.
                time.sleep(0.15)
                continue
            if not seed_ready(frame, slot):
                # Segunda senal, independiente del cooldown: la carta se ve oscura.
                time.sleep(0.15)
                continue
            if self.real_sun is not None:
                profile = self.db.plants.get(slot)
                cost = getattr(profile, "cost", 0) or 0
                if cost and self.real_sun < cost:
                    # El juego dice que no hay soles: no tiene sentido clicar.
                    time.sleep(0.25)
                    continue
            saturation = seed_saturation(frame, slot)
            self.log(f"intento slot={slot} saturacion={saturation:.1f}")
            self.attempts += 1
            before_box = cell_rel_box(col, row)
            before_patch = frame[
                int(before_box[1] * frame.shape[0]):int(before_box[3] * frame.shape[0]),
                int(before_box[0] * frame.shape[1]):int(before_box[2] * frame.shape[1]),
            ]
            before_texture = float(
                cv2.Laplacian(cv2.cvtColor(before_patch, cv2.COLOR_BGR2GRAY), cv2.CV_32F).var()
            ) if before_patch.size else 0.0

            if self._safe_point(*SEED_CENTER[slot], ZONA_CARTAS):
                if not self._input("click", *rect.point(*SEED_CENTER[slot])):
                    reason = "fail-safe"
                    break
            else:
                time.sleep(0.2)
                continue
            time.sleep(0.12)
            if not self._safe_point(COL_REL[col], ROW_REL[row], ZONA_CAMPO):
                time.sleep(0.2)
                continue
            if not self._input("click", *rect.point(COL_REL[col], ROW_REL[row])):
                reason = "fail-safe"
                break
            time.sleep(0.35)

            after = self._feed.grab()
            if after is None:
                continue
            label, confidence = self.db.identify(after, col, row)
            after_patch = after[
                int(before_box[1] * after.shape[0]):int(before_box[3] * after.shape[0]),
                int(before_box[0] * after.shape[1]):int(before_box[2] * after.shape[1]),
            ]
            after_texture = float(
                cv2.Laplacian(cv2.cvtColor(after_patch, cv2.COLOR_BGR2GRAY), cv2.CV_32F).var()
            ) if after_patch.size else 0.0

            grew = after_texture > before_texture * 1.35 + 10
            # Dataset etiquetado de verdad: el mismo recorte antes y despues del clic.
            # El log no registra muertes ni zombies, asi que esta pareja es la unica
            # fuente fiable para ensenar "celda vacia" vs "celda con planta".
            pair = LOGS / f"cell-{self.tag}-{self.attempts:03d}-s{slot}"
            if before_patch.size:
                cv2.imwrite(str(pair) + "-before.png", before_patch)
            if label == f"slot:{slot}" or grew:
                if after_patch.size:
                    cv2.imwrite(str(pair) + "-after.png", after_patch)
                self.planted.add((col, row))
                self.belief.observe_plant(col, row, slot, "confirmado")
                self.db.learn_plant(after, col, row, slot)
                now = time.time()
                previous = self._last_plant.get(slot)
                if previous is not None:
                    self.gaps.setdefault(slot, []).append(now - previous)
                self._last_plant[slot] = now
                self.log(
                    f"OK col={col + 1} fila={row + 1} -> {label} ({confidence:.2f}) "
                    f"textura {before_texture:.0f}->{after_texture:.0f}"
                )
            else:
                if after_patch.size:
                    cv2.imwrite(str(pair) + "-fail.png", after_patch)
                # La celda seguia vacia: se recuerda para no volver a medirla.
                self.belief.observe_empty(col, row, "sin plantar")
                self.failures += 1
                self.log(
                    f"sin plantar col={col + 1} fila={row + 1} "
                    f"(textura {before_texture:.0f}->{after_texture:.0f})"
                )

            now = time.time() - started
            if now - last_shot >= shot_every:
                last_shot = now
                cv2.imwrite(str(LOGS / f"live-{self.tag}-{int(now):03d}.png"), frame)
                self.log(
                    f"t={now:.0f}s soles={self.suns} nutrientes={self.nutrients} "
                    f"plantas={len(self.planted)} fallos={self.failures} fps={self._feed.fps:.0f}"
                )

            time.sleep(0.15)

        self._feed.stop()
        last = self._feed.grab()
        if last is not None:
            cv2.imwrite(str(LOGS / f"live-{self.tag}-end.png"), last)
        cooldowns = {slot: round(self.cooldown(slot), 2) for slot in self.gaps}
        self._save_cooldowns(cooldowns)
        belief_path = self.belief.save(self.tag)
        # Aprender sin APIs: reentrena el detector local con los pares de esta partida.
        model_cells: Dict[str, object] = {}
        try:
            from tools import pvz_cells

            if len(pvz_cells.pairs()) >= 6:
                learned_cells = pvz_cells.train()
                model_cells = {
                    "pares": learned_cells.get("pares"),
                    "validacion": learned_cells.get("validacion_leave_one_pair_out"),
                }
                self.log(
                    f"modelo celdas: {learned_cells.get('validacion_leave_one_pair_out')} "
                    f"con {learned_cells.get('pares')} pares"
                )
        except Exception as error:  # noqa: BLE001 - entrenar no debe romper la sesion
            self.log(f"no se pudo reentrenar: {error}")
        summary = {
            "segundos": round(time.time() - started, 1),
            "plantas": len(self.planted),
            "soles": self.suns,
            "soles_reales": self.real_sun,
            "nutrientes": self.nutrients,
            "intentos": self.attempts,
            "fallos": self.failures,
            "pausas": self.pauses,
            "fps": round(self._feed.fps, 1),
            "creencias": self.belief.summary(),
            "creencias_archivo": belief_path.name,
            "modelo_celdas": model_cells,
            "recargas": cooldowns,
            "motivo": reason,
            "tag": self.tag,
            "estrategia": {
                "delantera": self.front_slot,
                "columnas_delantera": self.front_lanes,
                "detras": self.seed_slot,
            },
        }
        try:
            from tools import pvz_episodes

            pvz_episodes.record(summary)
        except Exception as error:  # noqa: BLE001 - el historico es opcional
            self.log(f"no se pudo registrar el episodio: {error}")
        self.log(f"fin: {json.dumps(summary, ensure_ascii=False)}")
        self.db.save()
        return summary
