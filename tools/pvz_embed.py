"""Aprendizaje visual local de PvZ2 con embeddings (ONNX + OpenCV DNN).

Cada recorte (celda o icono de semilla) se convierte en un vector de 1000
dimensiones. Clasificar es comparar por coseno: sin API, sin tokens y sin
reentrenar el modelo de lenguaje. Los vectores se guardan en SQLite.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from tools.pvz_db import COL_REL, ROW_REL, SEED_CENTER, SEED_NAME, cell_rel_box

LOGS = Path("logs")
DB_PATH = LOGS / "pvz_lore.db"
MODEL_PATH = Path("models") / "mobilenetv2-12.onnx"

_net = None
_cache: Dict[str, Any] = {"vectors": None, "labels": None, "dirty": True}

SCHEMA = """
CREATE TABLE IF NOT EXISTS embeddings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plant TEXT NOT NULL,
    kind TEXT,
    vector BLOB NOT NULL,
    dim INTEGER,
    source TEXT,
    at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


def _model():
    global _net
    if _net is None:
        if not MODEL_PATH.exists():
            raise RuntimeError(
                f"Falta el modelo {MODEL_PATH}. Descargalo con:\n"
                "  curl.exe -L -o models/mobilenetv2-12.onnx "
                "https://github.com/onnx/models/raw/main/validated/vision/"
                "classification/mobilenet/model/mobilenetv2-12.onnx"
            )
        _net = cv2.dnn.readNetFromONNX(str(MODEL_PATH))
    return _net


def connect() -> sqlite3.Connection:
    LOGS.mkdir(exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.executescript(SCHEMA)
    return connection


def embed(patch: np.ndarray) -> Optional[np.ndarray]:
    """Vector normalizado del recorte; None si es demasiado pequeno."""
    if patch is None or patch.size == 0 or patch.shape[0] < 12 or patch.shape[1] < 12:
        return None
    blob = cv2.dnn.blobFromImage(
        patch, 1.0 / 255.0, (224, 224), (0.485, 0.456, 0.406), swapRB=True
    )
    net = _model()
    net.setInput(blob)
    vector = net.forward().flatten().astype(np.float32)
    norm = float(np.linalg.norm(vector)) + 1e-8
    return vector / norm


def add_sample(plant: str, patch: np.ndarray, kind: str = "cell", source: str = "") -> bool:
    vector = embed(patch)
    if vector is None:
        return False
    with connect() as connection:
        connection.execute(
            "INSERT INTO embeddings (plant, kind, vector, dim, source) VALUES (?,?,?,?,?)",
            (plant, kind, vector.tobytes(), int(vector.size), source),
        )
    _cache["dirty"] = True
    return True


def _matrix() -> Tuple[Optional[np.ndarray], List[str]]:
    if not _cache["dirty"] and _cache["vectors"] is not None:
        return _cache["vectors"], _cache["labels"]

    with connect() as connection:
        rows = connection.execute("SELECT plant, vector, dim FROM embeddings").fetchall()

    if not rows:
        _cache.update({"vectors": None, "labels": [], "dirty": False})
        return None, []

    vectors = np.vstack([np.frombuffer(row["vector"], dtype=np.float32) for row in rows])
    labels = [row["plant"] for row in rows]
    _cache.update({"vectors": vectors, "labels": labels, "dirty": False})
    return vectors, labels


def classify(patch: np.ndarray, min_score: float = 0.55, min_margin: float = 0.02):
    """Devuelve (etiqueta, score, margen) por vecino mas cercano coseno."""
    vector = embed(patch)
    if vector is None:
        return "unknown", 0.0, 0.0
    vectors, labels = _matrix()
    if vectors is None:
        return "unknown", 0.0, 0.0

    scores = vectors @ vector
    best = int(np.argmax(scores))
    best_score = float(scores[best])
    best_label = labels[best]

    others = np.delete(scores, best)
    second = float(others.max()) if others.size else 0.0
    margin = best_score - second

    if best_score < min_score or margin < min_margin:
        return "unknown", round(best_score, 3), round(margin, 3)
    return best_label, round(best_score, 3), round(margin, 3)


# ---------------------------------------------------------------- ensenanza ---
def _crop(image: np.ndarray, rel) -> np.ndarray:
    h, w = image.shape[:2]
    return image[int(rel[1] * h):int(rel[3] * h), int(rel[0] * w):int(rel[2] * w)]


def learn_seed_icons(image_path: Path) -> int:
    """Los 8 iconos estan etiquetados por el orden del loadout: verdad gratis."""
    image = cv2.imread(str(image_path))
    if image is None:
        return 0
    added = 0
    for slot, (fx, fy) in SEED_CENTER.items():
        half_x, half_y = 0.030, 0.036
        patch = _crop(image, (fx - half_x, fy - half_y, fx + half_x, fy + half_y))
        name = SEED_NAME[slot].split(" (")[0].strip().lower().replace(" ", "")
        if name == "sun-shroom":
            name = "sunshroom"
        elif name.startswith("imitater"):
            name = "imitater"
        elif name.startswith("cherry"):
            name = "cherry_bomb"
        elif name.startswith("ice"):
            name = "icebloom"
        elif name.startswith("ghost"):
            name = "ghostpepper"
        elif name.startswith("mega"):
            name = "megagatling"
        elif name == "cactus":
            name = "cactus"
        elif name.startswith("power"):
            name = "powerlily"
        if add_sample(name, patch, kind="icon", source=image_path.name):
            added += 1
    return added


def learn_empty_cells(image_path: Path, max_cells: int = 45) -> int:
    image = cv2.imread(str(image_path))
    if image is None:
        return 0
    added = 0
    for row in range(5):
        for col in range(9):
            if added >= max_cells:
                break
            patch = _crop(image, cell_rel_box(col, row))
            grey = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY) if patch.size else None
            if grey is None or cv2.Laplacian(grey, cv2.CV_32F).var() > 3000:
                continue
            if add_sample("empty", patch, kind="cell", source=image_path.name):
                added += 1
    return added


def learn_from_training_log() -> int:
    """Usa las celdas que el maestro (DeepSeek) etiqueto en pvz_training.json."""
    path = LOGS / "pvz_training.json"
    if not path.exists():
        return 0
    try:
        history = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return 0

    added = 0
    for session in history:
        image_path = Path(session.get("image", ""))
        image = cv2.imread(str(image_path))
        if image is None:
            continue
        for item in session.get("detalle", []):
            col, row = int(item["col"]) - 1, int(item["row"]) - 1
            patch = _crop(image, cell_rel_box(col, row))
            if add_sample(item["plant"], patch, kind="cell", source=image_path.name):
                added += 1
    return added


def build(
    seed_images: List[str],
    empty_image: Optional[str] = None,
    include_teacher_labels: bool = True,
) -> Dict[str, Any]:
    """Reconstruye la base de embeddings desde cero."""
    with connect() as connection:
        connection.execute("DELETE FROM embeddings")
    _cache["dirty"] = True

    icons = sum(learn_seed_icons(Path(name)) for name in seed_images if Path(name).exists())
    empties = learn_empty_cells(Path(empty_image)) if empty_image and Path(empty_image).exists() else 0
    cells = learn_from_training_log() if include_teacher_labels else 0

    return {
        "iconos": icons,
        "celdas_vacias": empties,
        "celdas_etiquetadas": cells,
        "total": count(),
    }


def count() -> int:
    with connect() as connection:
        return connection.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]


def report() -> Dict[str, Any]:
    with connect() as connection:
        rows = connection.execute(
            "SELECT plant, COUNT(*) n FROM embeddings GROUP BY plant ORDER BY n DESC"
        ).fetchall()
    return {
        "modelo": str(MODEL_PATH),
        "modelo_existe": MODEL_PATH.exists(),
        "muestras": {row["plant"]: row["n"] for row in rows},
        "total": count(),
    }


def classify_cell(image_path: Path, col: int, row: int) -> Dict[str, Any]:
    image = cv2.imread(str(image_path))
    if image is None:
        raise FileNotFoundError(image_path)
    patch = _crop(image, cell_rel_box(col, row))
    label, score, margin = classify(patch)
    return {"col": col + 1, "row": row + 1, "label": label, "score": score, "margin": margin}


def classify_grid(image_path: Path, cols: int = 6, rows: int = 5) -> List[Dict[str, Any]]:
    return [
        classify_cell(image_path, col, row)
        for row in range(rows)
        for col in range(cols)
    ]


if __name__ == "__main__":
    print(json.dumps(report(), ensure_ascii=False, indent=1))
