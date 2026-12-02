"""Senales binarias baratas para decidir sin reconocer plantas.

El reconocimiento de especies no es fiable (60% con linea base 50%) y no hace falta:
para jugar basta con saber si la carta esta lista, por donde vienen los zombies y
cuanto queda de nivel. Todo se mide con estadisticos simples de la imagen, en
milisegundos, sin modelos ni APIs.

El umbral de "carta lista" no se escribe a mano: se aprende de los propios intentos
del bot, comparando la saturacion de la carta con el resultado verificado (crecio o
no crecio). Es verdad limpia porque sale de la textura antes/despues.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from tools.registry import tools_registry
from tools.vision_play import SEED_REL, ZONA_CARTAS, region_of, seed_saturation

LOGS = Path("logs")
PLAY_LOG = LOGS / "vision-play.log"
MODEL = LOGS / "pvz_signals.json"

LAWN_REL = (0.365, 0.245, 0.890, 0.920)
# Barra de progreso del nivel, abajo a la derecha.
PROGRESS_REL = (0.700, 0.930, 0.905, 0.960)


def seed_ready(frame: np.ndarray, slot: int) -> bool:
    """False solo si hay umbral aprendido y la carta esta claramente oscurecida."""
    learned = model()
    if not learned or frame is None:
        return True
    region = SEED_REL.get(slot)
    if region is None or region_of((region[0] + region[2]) / 2, (region[1] + region[3]) / 2) != ZONA_CARTAS:
        # Si la geometria no apunta a la barra de cartas, no se bloquea el clic.
        return True
    cut = learned.get("umbral_saturacion", {}).get(str(slot))
    if cut is None:
        return True
    return seed_saturation(frame, slot) >= float(cut)


def danger_rows(frame: np.ndarray) -> List[Tuple[int, float]]:
    """Amenaza por fila: cuanto se aparta cada fila del fondo tipico del cesped.

    Los zombies y las plantas resaltan sobre el cesped; el fondo de una fila se
    estima con la mediana de sus propias celdas, asi que funciona en cualquier nivel.
    """
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = LAWN_REL
    rows: List[Tuple[int, float]] = []
    height = int((y2 - y1) * h) / 5.0
    for row in range(5):
        top = int(y1 * h + row * height)
        bottom = int(top + height)
        strip = frame[top:bottom, int(x1 * w):int(x2 * w)]
        if strip.size == 0:
            continue
        grey = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY).astype(np.float32)
        background = np.median(grey)
        rows.append((row, round(float(np.abs(grey - background).mean()), 2)))
    return rows


def wave_progress(frame: np.ndarray) -> Optional[float]:
    """Fraccion de la barra de progreso del nivel (0..1), o None si no se ve."""
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = PROGRESS_REL
    bar = frame[int(y1 * h):int(y2 * h), int(x1 * w):int(x2 * w)]
    if bar.size == 0:
        return None
    hsv = cv2.cvtColor(bar, cv2.COLOR_BGR2HSV)
    filled = cv2.inRange(hsv, (35, 90, 80), (95, 255, 255))
    column = (filled.mean(axis=0) > 60).astype(np.int8)
    if column.sum() == 0:
        return 0.0
    return round(float(column.cumsum()[-1] / column.size), 3)


def parse_attempts(path: Path = PLAY_LOG) -> List[Tuple[int, float, bool]]:
    """(slot, saturacion, planto) emparejando "intento" con su resultado."""
    if not path.exists():
        return []
    out: List[Tuple[int, float, bool]] = []
    pending: Optional[Tuple[int, float]] = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        start = re.search(r"intento slot=(\d+) saturacion=([\d.]+)", line)
        if start:
            pending = (int(start.group(1)), float(start.group(2)))
            continue
        if pending and ("OK col=" in line or "sin plantar" in line):
            out.append((pending[0], pending[1], "OK col=" in line))
            pending = None
    return out


def learn() -> Dict[str, Any]:
    """Aprende el umbral de carta lista por slot a partir de intentos reales."""
    samples = parse_attempts()
    per_slot: Dict[int, Dict[str, List[float]]] = {}
    for slot, saturation, planted in samples:
        bucket = per_slot.setdefault(slot, {"listo": [], "no_listo": []})
        bucket["listo" if planted else "no_listo"].append(saturation)

    thresholds: Dict[str, float] = {}
    detail: Dict[str, Dict[str, float]] = {}
    for slot, bucket in per_slot.items():
        ready = bucket["listo"]
        if not ready:
            continue
        # Punto medio entre lo que funciono y lo que no, sin pasarse del minimo util.
        cut = min(ready)
        if bucket["no_listo"]:
            cut = (min(ready) + max(bucket["no_listo"])) / 2
        thresholds[str(slot)] = round(float(cut), 2)
        detail[str(slot)] = {
            "listo_min": round(min(ready), 2),
            "fallos_max": round(max(bucket["no_listo"]), 2) if bucket["no_listo"] else -1,
            "muestras_listo": len(ready),
            "muestras_fallo": len(bucket["no_listo"]),
            "umbral": thresholds[str(slot)],
        }

    result = {"intentos_leidos": len(samples), "umbral_saturacion": thresholds, "detalle": detail}
    if thresholds:
        MODEL.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


def model() -> Optional[Dict[str, Any]]:
    if not MODEL.exists():
        return None
    try:
        return json.loads(MODEL.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


@tools_registry.register(
    name="pvz_zonas",
    description=(
        "Separa el area de cartas (donde se pulsa para elegir semilla) del campo "
        "(donde se planta) y valida que no se solapen ni tengan celdas mal ubicadas."
    ),
    parameters={"type": "object", "properties": {}, "required": []},
)
def pvz_zonas() -> Dict[str, Any]:
    from tools.vision_play import layout_report

    report = layout_report()
    report["uso"] = {
        "cartas": "solo se pulsa para seleccionar la semilla",
        "campo": "solo se planta y se mide la textura de la celda",
        "franja_muerta": "zona sin clics entre ambas",
    }
    return report


@tools_registry.register(
    name="pvz_signals",
    description=(
        "Mide senales baratas de PvZ2 sin reconocer plantas: cartas listas, amenaza por "
        "fila y progreso de oleada. Con aprender=true ajusta el umbral de carta lista."
    ),
    parameters={
        "type": "object",
        "properties": {"aprender": {"type": "boolean", "description": "Reajustar umbrales"}},
        "required": [],
    },
)
def pvz_signals(aprender: bool = False) -> Dict[str, Any]:
    from tools.vision_play import capture, find_game_window

    hwnd = find_game_window()
    if not hwnd:
        return {"error": "no encuentro la ventana de PvZ2"}
    frame = capture(hwnd)
    if frame is None:
        return {"error": "sin captura"}
    return {
        "cartas_listas": {slot: seed_ready(frame, slot) for slot in range(1, 9)},
        "saturacion_cartas": {
            slot: round(seed_saturation(frame, slot), 1) for slot in range(1, 9)
        },
        "amenaza_por_fila": danger_rows(frame),
        "progreso_nivel": wave_progress(frame),
        "modelo": learn() if aprender else (model() or {}),
    }
