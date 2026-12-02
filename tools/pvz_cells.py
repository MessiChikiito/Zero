"""Aprende a distinguir celda vacia de celda ocupada con verdad fiable.

El log de `vision-play.log` no registra muertes, zombies ni soles, asi que usarlo
como verdad ensenaba ruido: al medirlo, la clase "vacia" incluia zombies y el
detector quedaba inservible. La unica verdad limpia que produce el propio bot son
los pares `cell-*-before.png` / `cell-*-after.png`: el mismo recorte justo antes y
justo despues de plantar, donde el resultado lo confirma el juego.

Con esos pares se ajusta un umbral de textura (varianza del laplaciano) que separa
vacio de planta, y se valida dejando un par fuera.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from tools.registry import tools_registry

LOGS = Path("logs")
MODEL = LOGS / "pvz_cells.json"
WEIGHTS = LOGS / "pvz_cells.npz"
SIZE = (64, 64)


def features(patch: np.ndarray) -> Dict[str, float]:
    """Describe un recorte de celda con medidas que separan planta de cesped."""
    if patch is None or patch.size == 0:
        return {"textura": 0.0, "saturacion": 0.0, "bordes": 0.0, "verde": 0.0}
    small = cv2.resize(patch, SIZE)
    grey = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    edges = cv2.Canny(grey, 60, 140).mean() / 255.0
    green = cv2.inRange(hsv, (35, 80, 40), (90, 255, 255)).mean() / 255.0
    return {
        "textura": round(float(cv2.Laplacian(grey, cv2.CV_32F).var()), 2),
        "saturacion": round(float(hsv[:, :, 1].mean()), 2),
        "bordes": round(float(edges), 4),
        "verde": round(float(green), 4),
    }


def pairs() -> List[Tuple[Path, Path, str]]:
    """Parejas (vacia, con planta, slot) que el bot confirmo al plantar."""
    found: List[Tuple[Path, Path, str]] = []
    for before in sorted(LOGS.glob("cell-*-before.png")):
        after = before.with_name(before.name.replace("-before", "-after"))
        if not after.exists():
            continue
        slot = before.stem.rsplit("-s", 1)[-1]
        found.append((before, after, f"slot:{slot}"))
    return found


def _vector(measures: Dict[str, float]) -> List[float]:
    return [measures["textura"], measures["bordes"], measures["saturacion"], measures["verde"]]


def _load(path: Path) -> Optional[np.ndarray]:
    image = cv2.imread(str(path))
    return image if image is not None and image.size else None


def dataset() -> Tuple[np.ndarray, np.ndarray]:
    """Matriz (n, 4) con vacia=0 / planta=1 a partir de los pares confirmados."""
    rows: List[List[float]] = []
    labels: List[int] = []
    for before, after, _slot in pairs():
        b, a = _load(before), _load(after)
        if b is None or a is None:
            continue
        rows.append(_vector(features(b)))
        labels.append(0)
        rows.append(_vector(features(a)))
        labels.append(1)
    if not rows:
        return np.zeros((0, 4)), np.zeros(0)
    return np.array(rows, dtype=np.float64), np.array(labels, dtype=np.float64)


def _epochs(samples: int) -> int:
    """Con pocos datos hace falta iterar mas; con muchos, menos, para no eternizarse."""
    return int(max(150, min(900, 40000 / max(1, samples))))


def _fit(X: np.ndarray, y: np.ndarray, epochs: int = 900, lr: float = 0.5) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Regresion logistica por descenso de gradiente, en numpy puro."""
    mu = X.mean(axis=0)
    sd = X.std(axis=0) + 1e-8
    Z = np.hstack([(X - mu) / sd, np.ones((len(X), 1))])
    weights = np.zeros(Z.shape[1])
    for _ in range(epochs):
        prob = 1.0 / (1.0 + np.exp(-np.clip(Z @ weights, -30, 30)))
        gradient = (Z.T @ (prob - y)) / len(y) + 1e-3 * weights
        weights -= lr * gradient
    return weights, mu, sd


def _predict_weights(patch: np.ndarray, weights: np.ndarray, mu: np.ndarray, sd: np.ndarray) -> float:
    z = (np.array(_vector(features(patch))) - mu) / sd
    z = np.append(z, 1.0)
    return float(1.0 / (1.0 + np.exp(-np.clip(z @ weights, -30, 30))))


def _best_threshold(empty: List[float], full: List[float]) -> Dict[str, float]:
    """Umbral que maximiza el equilibrio entre acertar vacio y acertar planta."""
    values = np.array(empty + full)
    if values.size == 0:
        return {"umbral": 0.0, "aciertos_vacio": 0.0, "aciertos_planta": 0.0, "equilibrio": 0.0}
    empty_a = np.array(empty)
    full_a = np.array(full)
    best: Dict[str, float] = {"equilibrio": -1.0, "umbral": float(values.mean())}
    for cut in np.arange(values.min(), values.max(), max(1.0, (values.max() - values.min()) / 200)):
        hit_empty = float((empty_a <= cut).mean()) if empty_a.size else 0.0
        hit_full = float((full_a > cut).mean()) if full_a.size else 0.0
        balance = (hit_empty + hit_full) / 2
        if balance > best["equilibrio"]:
            best = {
                "equilibrio": round(balance, 3),
                "umbral": round(float(cut), 2),
                "aciertos_vacio": round(hit_empty, 3),
                "aciertos_planta": round(hit_full, 3),
            }
    return best


def train() -> Dict[str, Any]:
    X, y = dataset()
    if len(y) < 12:
        return {
            "error": "hacen falta al menos 6 pares antes/despues",
            "pares_disponibles": len(pairs()),
            "como_generar": "lanza una partida con vision_player; cada plantacion deja un par",
        }

    # Modelo lineal de referencia: una sola caracteristica y un umbral a mano.
    keys = ("textura", "bordes", "saturacion", "verde")
    best_key, best_lineal = "textura", {"equilibrio": -1.0, "umbral": 0.0, "aciertos_vacio": 0.0, "aciertos_planta": 0.0}
    for index, key in enumerate(keys):
        column = X[:, index]
        cut = _best_threshold(
            [float(v) for v, t in zip(column, y) if t == 0],
            [float(v) for v, t in zip(column, y) if t == 1],
        )
        if cut["equilibrio"] > best_lineal["equilibrio"]:
            best_key, best_lineal = key, cut

    weights, mu, sd = _fit(X, y, epochs=_epochs(len(y)))
    proba = 1.0 / (1.0 + np.exp(-np.clip(np.hstack([(X - mu) / sd, np.ones((len(X), 1))]) @ weights, -30, 30)))
    predicted = (proba >= 0.5).astype(float)
    hits_empty = float((predicted[y == 0] == 0).mean())
    hits_plant = float((predicted[y == 1] == 1).mean())

    # Validacion dejando un par (vacio + planta) fuera y reentrenando el modelo.
    ok = total = 0
    for index in range(len(y) // 2):
        keep = [i for i in range(len(y)) if i // 2 != index]
        w2, mu2, sd2 = _fit(X[keep], y[keep], epochs=_epochs(len(keep)))
        Z = np.hstack([(X[[index * 2, index * 2 + 1]] - mu2) / sd2, np.ones((2, 1))])
        p2 = 1.0 / (1.0 + np.exp(-np.clip(Z @ w2, -30, 30)))
        ok += int(p2[0] < 0.5) + int(p2[1] >= 0.5)
        total += 2

    np.savez(
        WEIGHTS,
        weights=weights,
        mu=mu,
        sd=sd,
    )

    result = {
        "modelo": "regresion_logistica_numpy",
        "caracteristicas": list(keys),
        "pares": len(y) // 2,
        "muestras": int(len(y)),
        "aciertos_vacio": round(hits_empty, 3),
        "aciertos_planta": round(hits_plant, 3),
        "equilibrio": round((hits_empty + hits_plant) / 2, 3),
        "validacion_leave_one_pair_out": round(ok / total, 3) if total else 0.0,
        "muestras_validadas": total,
        "lineal_referencia": {"caracteristica": best_key, **best_lineal},
        "pesos": [round(float(w), 4) for w in weights],
    }
    MODEL.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


def model() -> Optional[Dict[str, Any]]:
    if not MODEL.exists():
        return None
    try:
        return json.loads(MODEL.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def is_occupied(patch: np.ndarray) -> Optional[bool]:
    """True/False si hay un modelo entrenado; None si todavia no se puede decidir."""
    if patch is None or not patch.size:
        return None
    if WEIGHTS.exists():
        try:
            loaded = np.load(WEIGHTS)
            return _predict_weights(patch, loaded["weights"], loaded["mu"], loaded["sd"]) >= 0.5
        except (OSError, KeyError, ValueError):
            pass
    learned = model()
    if not learned:
        return None
    key = learned.get("caracteristica", "textura")
    return features(patch)[key] > learned["umbral"]


@tools_registry.register(
    name="pvz_cells_train",
    description=(
        "Entrena el detector celda-vacia vs celda-ocupada de PvZ2 usando los pares "
        "antes/despues que deja cada plantacion real, sin APIs."
    ),
    parameters={"type": "object", "properties": {}, "required": []},
)
def pvz_cells_train() -> Dict[str, Any]:
    return train()


@tools_registry.register(
    name="pvz_cells_status",
    description="Muestra el detector celda-vacia/ocupada aprendido y cuantos pares lo respaldan.",
    parameters={"type": "object", "properties": {}, "required": []},
)
def pvz_cells_status() -> Dict[str, Any]:
    learned = model()
    if not learned:
        return {"entrenado": False, "pares_disponibles": len(pairs())}
    return {"entrenado": True, **learned}


if __name__ == "__main__":
    print(json.dumps(train(), ensure_ascii=False, indent=1))
