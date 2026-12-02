"""Entrenamiento local de Zero para PvZ2, sin ninguna API.

Fuente de verdad: los registros de `logs/vision-play.log`, donde cada linea
"OK col=N fila=M -> slot:K" dice exactamente que semilla se planto en que celda
y cuando. Cruzando esos eventos con la fecha de cada captura se generan etiquetas
locales. Luego se limpian outliers por centroide y se valida dejando una captura
fuera (leave-one-image-out).
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from tools import pvz_embed
from tools.registry import tools_registry
from tools.pvz_db import COL_REL, ROW_REL, cell_rel_box

LOGS = Path("logs")
PLAY_LOG = LOGS / "vision-play.log"
REPORT = LOGS / "pvz_autotrain.json"

SLOT_TO_PLANT = {
    1: "sunshroom", 2: "imitater", 3: "cherry_bomb", 4: "icebloom",
    5: "ghostpepper", 6: "megagatling", 7: "cactus", 8: "powerlily",
}
TARGET_SIZE = (1264, 681)


@dataclass
class PlantEvent:
    when: float
    col: int
    row: int
    plant: str


def _stamp(hour: int, minute: int, second: int) -> float:
    return datetime.now().replace(
        hour=hour, minute=minute, second=second, microsecond=0
    ).timestamp()


def parse_events(path: Path = PLAY_LOG) -> List[PlantEvent]:
    if not path.exists():
        return []
    events: List[PlantEvent] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = re.match(r"(\d{2}):(\d{2}):(\d{2}).*OK col=(\d+) fila=(\d+) -> slot:(\d+)", line)
        if not match:
            continue
        hour, minute, second, col, row, slot = (int(g) for g in match.groups())
        plant = SLOT_TO_PLANT.get(slot)
        if not plant:
            continue
        events.append(PlantEvent(_stamp(hour, minute, second), col, row, plant))
    return sorted(events, key=lambda e: e.when)


def parse_resets(path: Path = PLAY_LOG) -> List[float]:
    """Marcas 'INICIO' que separan una partida de la siguiente."""
    if not path.exists():
        return []
    resets: List[float] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = re.match(r"(\d{2}):(\d{2}):(\d{2}).*\bINICIO\b", line)
        if match:
            hour, minute, second = (int(g) for g in match.groups())
            resets.append(_stamp(hour, minute, second))
    return sorted(resets)


def looks_like_gameplay(image: np.ndarray) -> bool:
    """Descarta mapas, menus y pantallas negras usando la barra de semillas."""
    h, w = image.shape[:2]
    if float(image.mean()) < 70:
        return False
    counter = image[int(0.0 * h):int(0.13 * h), int(0.14 * w):int(0.28 * w)]
    if counter.size == 0:
        return False
    chsv = cv2.cvtColor(counter, cv2.COLOR_BGR2HSV)
    sun = cv2.inRange(chsv, (15, 140, 185), (40, 255, 255)).mean() / 255.0
    if sun < 0.02:
        return False
    top = image[0:int(0.25 * h), int(0.35 * w):int(0.70 * w)]
    if top.size == 0:
        return False
    sat = float(cv2.cvtColor(top, cv2.COLOR_BGR2HSV)[:, :, 1].mean())
    lawn = image[int(0.25 * h):int(0.92 * h), int(0.37 * w):int(0.89 * w)]
    if lawn.size == 0:
        return False
    return sat > 60 and float(lawn.std()) > 25


GAMEPLAY_NAMES = ("live-", "s6-lawn", "s7-end", "s8-result", "state-now", "now3", "after")


def usable_images() -> List[Path]:
    images = [
        p for p in LOGS.glob("*.png")
        if p.is_file() and any(p.name.startswith(prefix) or prefix in p.name for prefix in GAMEPLAY_NAMES)
    ]
    good = []
    for path in images:
        image = cv2.imread(str(path))
        if image is None or image.shape[1] != TARGET_SIZE[0] or image.shape[0] != TARGET_SIZE[1]:
            continue
        if looks_like_gameplay(image):
            good.append(path)
    return sorted(good, key=lambda p: p.stat().st_mtime)


def label_image(
    image_path: Path, events: List[PlantEvent], resets: Optional[List[float]] = None
) -> List[Tuple[int, int, str]]:
    """Estado etiquetado de cada celda segun el ultimo evento anterior a la captura.

    Solo cuentan los eventos posteriores al ultimo INICIO de partida: si no, las
    plantas de una partida anterior seguirian etiquetando un cesped vacio.
    """
    shot_time = image_path.stat().st_mtime
    start = max([r for r in (resets or []) if r <= shot_time], default=None)
    state: Dict[Tuple[int, int], str] = {}
    for event in events:
        if event.when > shot_time:
            break
        if start is not None and event.when < start:
            continue
        state[(event.col, event.row)] = event.plant

    labels: List[Tuple[int, int, str]] = []
    image = cv2.imread(str(image_path))
    if image is None:
        return labels

    for (col, row), plant in state.items():
        if not (1 <= col <= 9 and 1 <= row <= 5):
            continue
        patch = _crop(image, col - 1, row - 1)
        if patch.size == 0:
            continue
        # Descarta celdas que ahora mismo se ven planas (la planta murio).
        grey = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
        if cv2.Laplacian(grey, cv2.CV_32F).var() < 400:
            continue
        labels.append((col, row, plant))
    return labels


def _crop(image: np.ndarray, col: int, row: int) -> np.ndarray:
    h, w = image.shape[:2]
    x1, y1, x2, y2 = cell_rel_box(col, row)
    return image[int(y1 * h):int(y2 * h), int(x1 * w):int(x2 * w)]


def _vectors_for(image_path: Path, labels) -> Tuple[List[np.ndarray], List[str]]:
    image = cv2.imread(str(image_path))
    vectors, names = [], []
    for col, row, plant in labels:
        vector = pvz_embed.embed(_crop(image, col - 1, row - 1))
        if vector is not None:
            vectors.append(vector)
            names.append(plant)
    return vectors, names


# Cada inferencia ONNX cuesta ~13 ms: sin cache, la validacion cruzada repetia
# el trabajo de todas las capturas por cada captura (O(n^2)) y parecia colgada.
_LABEL_CACHE: Dict[str, List[Tuple[int, int, str]]] = {}
_VECTOR_CACHE: Dict[str, Tuple[List[np.ndarray], List[str]]] = {}


def _labels_cached(
    image_path: Path, events: List[PlantEvent], resets: Optional[List[float]]
) -> List[Tuple[int, int, str]]:
    key = str(image_path)
    if key not in _LABEL_CACHE:
        _LABEL_CACHE[key] = label_image(image_path, events, resets)
    return _LABEL_CACHE[key]


def _vectors_cached(
    image_path: Path, events: List[PlantEvent], resets: Optional[List[float]]
) -> Tuple[List[np.ndarray], List[str]]:
    key = str(image_path)
    if key not in _VECTOR_CACHE:
        _VECTOR_CACHE[key] = _vectors_for(image_path, _labels_cached(image_path, events, resets))
    return _VECTOR_CACHE[key]


def _centroids(vectors: List[np.ndarray], names: List[str]) -> Dict[str, np.ndarray]:
    groups: Dict[str, List[np.ndarray]] = {}
    for vector, name in zip(vectors, names):
        groups.setdefault(name, []).append(vector)
    result = {}
    for name, items in groups.items():
        centroid = np.mean(np.vstack(items), axis=0)
        result[name] = centroid / (np.linalg.norm(centroid) + 1e-8)
    return result


def prune_outliers(vectors, names, threshold: float = 0.55):
    centroids = _centroids(vectors, names)
    kept_v, kept_n, dropped = [], [], 0
    for vector, name in zip(vectors, names):
        if float(vector @ centroids[name]) >= threshold:
            kept_v.append(vector)
            kept_n.append(name)
        else:
            dropped += 1
    return kept_v, kept_n, dropped


def evaluate_leave_one_image_out(
    images: List[Path], events: List[PlantEvent], resets: Optional[List[float]] = None
) -> Dict:
    results = []
    total_ok = total = 0
    # Los vectores de cada captura se calculan una sola vez y se reutilizan en cada fold.
    samples = {
        image: _vectors_cached(image, events, resets)
        for image in images
    }
    for test_image in images:
        train_v, train_n = [], []
        for other, (v, n) in samples.items():
            if other == test_image:
                continue
            train_v += v
            train_n += n
        if not train_v:
            continue
        train_v, train_n, _ = prune_outliers(train_v, train_n)

        test_v, test_n = samples[test_image]
        if not test_v:
            continue

        matrix = np.vstack(train_v)
        hits = 0
        details = []
        for vector, truth in zip(test_v, test_n):
            scores = matrix @ vector
            best = int(np.argmax(scores))
            predicted = train_n[best]
            ok = predicted == truth
            hits += ok
            details.append({"real": truth, "predicho": predicted, "score": round(float(scores[best]), 3)})
        results.append({"imagen": test_image.name, "aciertos": hits, "total": len(test_v), "detalle": details})
        total_ok += hits
        total += len(test_v)
    return {
        "capturas": len(results),
        "aciertos": total_ok,
        "total": total,
        "precision": round(total_ok / total, 3) if total else 0.0,
        "por_captura": results,
    }


def train() -> Dict:
    events = parse_events()
    resets = parse_resets()
    images = usable_images()
    if not events:
        return {"error": "sin eventos en vision-play.log"}
    if not images:
        return {"error": "sin capturas utilizables 1264x681"}

    # 1) muestras etiquetadas por captura (cache: una inferencia por celda y captura)
    per_image = {}
    all_v, all_n = [], []
    for image in images:
        v, n = _vectors_cached(image, events, resets)
        if v:
            per_image[image.name] = len(v)
            all_v += v
            all_n += n

    if not all_v:
        return {"error": "ninguna celda etiquetada"}

    # 2) poda de outliers y reconstruccion de la tabla de embeddings
    centroids = _centroids(all_v, all_n)
    rows = []
    for image in images:
        v, n = _vectors_cached(image, events, resets)
        for vector, name in zip(v, n):
            if float(vector @ centroids[name]) >= 0.55:
                rows.append((name, "cell", vector.tobytes(), int(vector.size), image.name))

    with pvz_embed.connect() as connection:
        connection.execute("DELETE FROM embeddings")
        connection.executemany(
            "INSERT INTO embeddings (plant, kind, vector, dim, source) VALUES (?,?,?,?,?)", rows
        )
    pvz_embed._cache["dirty"] = True
    pvz_embed.learn_empty_cells(images[0])

    # 3) validacion cruzada
    validation = evaluate_leave_one_image_out(images, events, resets)

    kept_names = [row[0] for row in rows]
    truth_counts = {name: kept_names.count(name) for name in sorted(set(kept_names))}
    # Linea base honesta: acertar siempre la clase mayoritaria. Sin esto, un 60%
    # parece bueno cuando en realidad apenas supera el azar.
    baseline = round(max(truth_counts.values()) / len(kept_names), 3) if kept_names else 0.0
    per_class: Dict[str, Dict[str, float]] = {}
    for capture in validation["por_captura"]:
        for item in capture["detalle"]:
            bucket = per_class.setdefault(item["real"], {"aciertos": 0, "total": 0})
            bucket["total"] += 1
            if item["real"] == item["predicho"]:
                bucket["aciertos"] += 1
    for bucket in per_class.values():
        bucket["precision"] = round(bucket["aciertos"] / bucket["total"], 3) if bucket["total"] else 0.0

    report = {
        "cuando": time.strftime("%Y-%m-%d %H:%M:%S"),
        "eventos": len(events),
        "partidas": len(resets),
        "capturas": per_image,
        "muestras_tras_poda": len(rows),
        "descartadas": len(all_v) - len(rows),
        "clases": truth_counts,
        "embeddings_totales": pvz_embed.count(),
        "validacion": {
            "capturas": validation["capturas"],
            "precision": validation["precision"],
            "aciertos": validation["aciertos"],
            "total": validation["total"],
            "linea_base": baseline,
            "mejora_sobre_azar": round(validation["precision"] - baseline, 3),
            "por_clase": per_class,
        },
        "advertencia": (
            "Las etiquetas salen del log, que no registra muertes ni zombies: medido en "
            "local, el 72% de las celdas que marca ocupadas estaban vacias. Usar solo para "
            "el detector binario vacio/ocupado, nunca para identificar especies."
        ),
    }
    REPORT.write_text(json.dumps({"report": report, "detalle": validation}, ensure_ascii=False, indent=1),
                      encoding="utf-8")
    return report


@tools_registry.register(
    name="pvz_autotrain",
    description="Entrena el reconocedor de PvZ2 solo con datos locales (logs + capturas), sin API.",
    parameters={"type": "object", "properties": {}, "required": []},
)
def pvz_autotrain() -> Dict:
    return train()


if __name__ == "__main__":
    print(json.dumps(train(), ensure_ascii=False, indent=1))
