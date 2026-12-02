"""Base de datos visual de PvZ2 (plantas, celdas y soles).

Guarda firmas de color (histogramas HSV) para reconocer qué hay en cada celda sin
adivinar, y distingue celdas vacías de plantas. Persistente en logs/pvz_db.json.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

LOGS = Path("logs")
DB_PATH = LOGS / "pvz_db.json"

COL_REL = [0.394, 0.452, 0.510, 0.567, 0.625, 0.683, 0.741, 0.799, 0.857]
ROW_REL = [0.312, 0.446, 0.580, 0.714, 0.848]
CELL_DX, CELL_DY = 0.026, 0.055

SEED_CENTER = {
    1: (0.397, 0.072),
    2: (0.487, 0.072),
    3: (0.567, 0.072),
    4: (0.647, 0.072),
    5: (0.397, 0.182),
    6: (0.487, 0.182),
    7: (0.567, 0.182),
    8: (0.647, 0.182),
}
SEED_COST = {1: 25, 2: 25, 3: 150, 4: 200, 5: 75, 6: 450, 7: 175, 8: 175}
SEED_NAME = {
    1: "Sun-shroom (sunshroom)",
    2: "Imitater (imitater)",
    3: "Cherry Bomb (cherry_bomb)",
    4: "Ice Bloom (icebloom)",
    5: "Ghost Pepper (ghostpepper)",
    6: "Mega Gatling (megagatling)",
    7: "Cactus (cactus)",
    8: "Power Lily (powerlily)",
}

BINS = (18, 12)


def cell_rel_box(col: int, row: int) -> Tuple[float, float, float, float]:
    cx, cy = COL_REL[col], ROW_REL[row]
    return (cx - CELL_DX, cy - CELL_DY, cx + CELL_DX, cy + CELL_DY)


def _patch(frame: np.ndarray, rel_box) -> np.ndarray:
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = rel_box
    return frame[int(y1 * h):int(y2 * h), int(x1 * w):int(x2 * w)]


def _hist(patch: np.ndarray) -> List[float]:
    if patch.size == 0:
        return [0.0] * (BINS[0] * BINS[1])
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, list(BINS), [0, 180, 0, 256])
    hist = cv2.normalize(hist, hist).flatten()
    return [round(float(v), 5) for v in hist]


def _distance(a: List[float], b: List[float]) -> float:
    va = np.array(a, dtype=np.float32)
    vb = np.array(b, dtype=np.float32)
    return float(cv2.compareHist(va, vb, cv2.HISTCMP_BHATTACHARYYA))


PLANT_TO_SLOT = {
    "sunshroom": 1, "imitater": 2, "cherry_bomb": 3, "icebloom": 4,
    "ghostpepper": 5, "megagatling": 6, "cactus": 7, "powerlily": 8,
}


def _identify_by_embedding(patch: np.ndarray) -> Optional[Tuple[str, float]]:
    """Solo refina la especie cuando el histograma ya dijo que hay planta.

    Medido en local: los centroides de clase se parecen 0.97-0.99 entre si, asi que
    el embedding no separa plantas de forma fiable. Con umbrales bajos marcaba como
    ocupadas el 56% de las celdas vacias, asi que aqui hace falta ser estricto.
    """
    try:
        from tools.pvz_embed import classify
    except Exception:
        return None
    label, score, margin = classify(patch, min_score=0.80, min_margin=0.10)
    if label in PLANT_TO_SLOT:
        return (f"slot:{PLANT_TO_SLOT[label]}", score)
    return None


def _texture(patch: np.ndarray) -> float:
    if patch.size == 0:
        return 0.0
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_32F).var())


@dataclass
class CellSample:
    hist: List[float]
    texture: float


@dataclass
class PlantProfile:
    slot: int
    name: str
    cost: int
    icon_hist: Optional[List[float]] = None
    samples: List[CellSample] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {
            "slot": self.slot,
            "name": self.name,
            "cost": self.cost,
            "icon_hist": self.icon_hist,
            "samples": [{"hist": s.hist, "texture": s.texture} for s in self.samples],
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "PlantProfile":
        return cls(
            slot=data["slot"],
            name=data.get("name", f"slot {data['slot']}"),
            cost=data.get("cost", 0),
            icon_hist=data.get("icon_hist"),
            samples=[CellSample(s["hist"], s.get("texture", 0.0)) for s in data.get("samples", [])],
        )


class PvzDB:
    def __init__(self) -> None:
        self.plants: Dict[int, PlantProfile] = {
            slot: PlantProfile(slot, SEED_NAME[slot], SEED_COST[slot]) for slot in SEED_CENTER
        }
        self.empty: List[CellSample] = []
        self.sun_hist: Optional[List[float]] = None
        self.metadata: Dict = {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "games": 0}
        self.load()

    # ------------------------------------------------------------- almacen ---
    def load(self) -> None:
        if not DB_PATH.exists():
            return
        try:
            data = json.loads(DB_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        for item in data.get("plants", []):
            profile = PlantProfile.from_dict(item)
            # Los nombres y costes se toman del catalogo del juego.
            if profile.slot in SEED_NAME:
                profile.name = SEED_NAME[profile.slot]
                profile.cost = SEED_COST[profile.slot]
            self.plants[profile.slot] = profile
        self.empty = [CellSample(s["hist"], s.get("texture", 0.0)) for s in data.get("empty", [])]
        self.sun_hist = data.get("sun_hist")
        self.metadata.update(data.get("metadata", {}))

    def save(self) -> None:
        LOGS.mkdir(exist_ok=True)
        payload = {
            "metadata": self.metadata,
            "plants": [p.to_dict() for p in self.plants.values()],
            "empty": [{"hist": s.hist, "texture": s.texture} for s in self.empty],
            "sun_hist": self.sun_hist,
        }
        DB_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")

    # ------------------------------------------------------------ aprendizaje ---
    def learn_icons(self, frame: np.ndarray) -> None:
        """Firma del icono de cada paquete de semilla."""
        h, w = frame.shape[:2]
        for slot, (fx, fy) in SEED_CENTER.items():
            half_x, half_y = 0.032, 0.038
            box = (fx - half_x, fy - half_y, fx + half_x, fy + half_y)
            self.plants[slot].icon_hist = _hist(_patch(frame, box))
        self.save()

    def learn_empty(self, frame: np.ndarray, max_cells: int = 45) -> int:
        """Firma de celdas vacias (hay dos tonos de baldosa, se guardan ambos)."""
        learned = 0
        for row in range(5):
            for col in range(9):
                if learned >= max_cells:
                    break
                patch = _patch(frame, cell_rel_box(col, row))
                if patch.size == 0 or _texture(patch) > 3000:
                    continue
                self.empty.append(CellSample(_hist(patch), _texture(patch)))
                learned += 1
        self.save()
        return learned

    def learn_plant(self, frame: np.ndarray, col: int, row: int, slot: int) -> None:
        patch = _patch(frame, cell_rel_box(col, row))
        profile = self.plants[slot]
        profile.samples.append(CellSample(_hist(patch), _texture(patch)))
        if len(profile.samples) > 12:
            profile.samples.pop(0)
        self.save()

    def learn_sun(self, frame: np.ndarray, x: int, y: int) -> None:
        radius = 26
        h, w = frame.shape[:2]
        patch = frame[max(0, y - radius):min(h, y + radius), max(0, x - radius):min(w, x + radius)]
        if patch.size:
            self.sun_hist = _hist(patch)
            self.save()

    # ------------------------------------------------------------ reconocer ---
    def identify(self, frame: np.ndarray, col: int, row: int) -> Tuple[str, float]:
        """Devuelve ('empty' | 'slot:N' | 'unknown', confianza 0..1).

        El histograma del cesped decide si la celda esta ocupada (es lo que gano
        partidas reales); el embedding solo intenta poner nombre a la planta.
        """
        patch = _patch(frame, cell_rel_box(col, row))
        if patch.size == 0:
            return "unknown", 0.0

        # El detector entrenado con pares antes/despues manda cuando existe: es el
        # unico criterio con verdad fiable (el log no registra muertes ni zombies).
        learned_occupied: Optional[bool] = None
        try:
            from tools.pvz_cells import is_occupied

            learned_occupied = is_occupied(patch)
        except Exception:  # noqa: BLE001 - el detector entrenado es opcional
            learned_occupied = None
        if learned_occupied is False:
            return "empty", 1.0

        hist = _hist(patch)
        texture = _texture(patch)

        best_label, best_dist = "unknown", 1.0
        for sample in self.empty:
            dist = _distance(hist, sample.hist)
            if dist < best_dist:
                best_label, best_dist = "empty", dist

        for slot, profile in self.plants.items():
            for sample in profile.samples:
                dist = _distance(hist, sample.hist)
                if dist < best_dist:
                    best_label, best_dist = f"slot:{slot}", dist

        if best_label == "empty":
            if learned_occupied is True:
                return "unknown", round(1.0 - best_dist, 3)
            if texture > 4000:
                return "unknown", round(1.0 - best_dist, 3)
            return "empty", round(1.0 - best_dist, 3)

        refined = _identify_by_embedding(patch)
        if refined:
            return refined
        return best_label, round(1.0 - best_dist, 3)

    def describe(self) -> Dict:
        return {
            "plantas_aprendidas": {
                slot: {
                    "nombre": p.name,
                    "coste": p.cost,
                    "muestras_en_cesped": len(p.samples),
                    "icono": p.icon_hist is not None,
                }
                for slot, p in self.plants.items()
            },
            "celdas_vacias_muestreadas": len(self.empty),
            "sol_aprendido": self.sun_hist is not None,
            "meta": self.metadata,
        }
