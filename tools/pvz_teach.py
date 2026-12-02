"""Enseñar a Zero a reconocer plantas usando DeepSeek (vision) como maestro.

No se reentrena ningun modelo: DeepSeek etiqueta una captura y devuelve JSON con
que planta hay en cada celda. Esas etiquetas se convierten en plantillas que el
reconocedor local (OpenCV) usa a 30 fps sin gastar tokens.
"""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import httpx
import numpy as np

from config import settings
from tools.pvz_db import COL_REL, ROW_REL, cell_rel_box
from tools.registry import tools_registry

LOGS = Path("logs")
TEMPLATES = LOGS / "templates"
TRAIN_LOG = LOGS / "pvz_training.json"
KNOWN_PLANTS = [
    "sunshroom", "imitater", "cherry_bomb", "icebloom",
    "ghostpepper", "megagatling", "cactus", "powerlily",
]

PROMPT = (
    "Analiza esta captura del juego Plants vs Zombies 2. "
    "NO razones de mas: responde en una sola linea JSON. "
    "Devuelve SOLO JSON valido, sin markdown, con esta forma:\n"
    '{"screen":"playing|menu|cutscene","plants":[{"col":1,"row":1,"name":"cactus"}]}\n'
    "El cesped tiene 9 columnas (1 a la izquierda) y 5 filas (1 arriba). "
    f"Usa solo estos nombres: {', '.join(KNOWN_PLANTS)}. "
    "Si no estas seguro de una celda, omitela."
)


def _encode(image_path: Path, max_width: int = 1280) -> str:
    image = cv2.imread(str(image_path))
    if image is None:
        raise FileNotFoundError(image_path)
    if image.shape[1] > max_width:
        ratio = max_width / image.shape[1]
        image = cv2.resize(image, (max_width, int(image.shape[0] * ratio)))
    ok, buffer = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
    if not ok:
        raise RuntimeError("No pude codificar la imagen.")
    return base64.b64encode(buffer.tobytes()).decode("ascii")


def ask_vision(image_path: Path, prompt: str = PROMPT) -> Dict[str, Any]:
    """Pide a DeepSeek que etiquete la captura y devuelve JSON."""
    key = settings.deepseek_api_key
    if not key or key == "tu_api_key_aqui":
        raise RuntimeError("Falta DEEPSEEK_API_KEY.")

    payload = {
        "model": settings.primary_model or "deepseek-flash",
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url",
                 "image_url": {"url": f"data:image/jpeg;base64,{_encode(image_path)}"}},
            ],
        }],
        "max_tokens": 8000,
        "temperature": 0.1,
    }
    response = httpx.post(
        "https://api.deepseek.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json=payload,
        timeout=120,
    )
    response.raise_for_status()
    data = response.json()
    message = data["choices"][0]["message"]
    content = message.get("content") or ""
    finish = data["choices"][0].get("finish_reason")

    match = re.search(r"\{.*\}", content, re.S)
    if not match:
        razonamiento = (message.get("reasoning_content") or "")[:160]
        raise RuntimeError(
            f"El maestro no devolvio JSON (finish={finish}, "
            f"tokens={data.get('usage', {}).get('completion_tokens')}). "
            f"Razonamiento: {razonamiento}"
        )
    return json.loads(match.group(0))


def crop_cell(image: np.ndarray, col: int, row: int) -> np.ndarray:
    h, w = image.shape[:2]
    x1, y1, x2, y2 = cell_rel_box(col, row)
    return image[int(y1 * h):int(y2 * h), int(x1 * w):int(x2 * w)]


def teach_from_image(image_path: Path, min_size: int = 24) -> Dict[str, Any]:
    """Etiqueta con el maestro y guarda plantillas por planta."""
    image = cv2.imread(str(image_path))
    if image is None:
        raise FileNotFoundError(image_path)

    answer = ask_vision(image_path)
    TEMPLATES.mkdir(parents=True, exist_ok=True)
    saved: List[Dict[str, Any]] = []

    for item in answer.get("plants", []):
        name = str(item.get("name", "")).strip().lower()
        if name not in KNOWN_PLANTS:
            continue
        try:
            col = int(item["col"]) - 1
            row = int(item["row"]) - 1
        except (KeyError, TypeError, ValueError):
            continue
        if not (0 <= col < 9 and 0 <= row < 5):
            continue

        patch = crop_cell(image, col, row)
        if patch.shape[0] < min_size or patch.shape[1] < min_size:
            continue

        existing = len(list(TEMPLATES.glob(f"{name}_*.png")))
        path = TEMPLATES / f"{name}_{existing:02d}.png"
        cv2.imwrite(str(path), patch)
        saved.append({"plant": name, "col": col + 1, "row": row + 1, "file": path.name})

    report = {
        "image": str(image_path),
        "screen": answer.get("screen"),
        "plantas_etiquetadas": len(saved),
        "detalle": saved,
        "plantillas_totales": {name: len(list(TEMPLATES.glob(f"{name}_*.png"))) for name in KNOWN_PLANTS},
    }
    history = []
    if TRAIN_LOG.exists():
        try:
            history = json.loads(TRAIN_LOG.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            history = []
    history.append(report)
    TRAIN_LOG.write_text(json.dumps(history, ensure_ascii=False, indent=1), encoding="utf-8")
    return report


def load_templates() -> Dict[str, List[np.ndarray]]:
    templates: Dict[str, List[np.ndarray]] = {}
    if not TEMPLATES.exists():
        return templates
    for path in TEMPLATES.glob("*.png"):
        name = path.stem.rsplit("_", 1)[0]
        image = cv2.imread(str(path))
        if image is not None:
            templates.setdefault(name, []).append(image)
    return templates


def match_cell(frame: np.ndarray, col: int, row: int) -> Tuple[str, float]:
    """Reconoce la celda por plantilla (multi-escala) contra las ensenadas."""
    templates = load_templates()
    if not templates:
        return "unknown", 0.0

    patch = crop_cell(frame, col, row)
    if patch.size == 0:
        return "unknown", 0.0

    best_name, best_score = "unknown", 0.0
    for name, items in templates.items():
        for template in items:
            for scale in (0.9, 1.0, 1.1):
                resized = cv2.resize(
                    template, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA
                )
                if resized.shape[0] > patch.shape[0] or resized.shape[1] > patch.shape[1]:
                    continue
                result = cv2.matchTemplate(patch, resized, cv2.TM_CCOEFF_NORMED)
                score = float(result.max())
                if score > best_score:
                    best_name, best_score = name, score
    return best_name, round(best_score, 3)


def train_from_image(image_path: Path) -> Dict[str, Any]:
    """Etiqueta con el maestro y reconstruye los embeddings locales."""
    report = teach_from_image(image_path)
    from tools import pvz_embed

    build = pvz_embed.build(
        seed_images=["logs/s6-lawn.png", "logs/s7-end.png", "logs/s8-result.png"],
        empty_image="logs/s6-lawn.png",
    )
    report["embeddings"] = build
    return report


@tools_registry.register(
    name="pvz_train",
    description="Etiqueta una captura con vision de DeepSeek y reentrena los embeddings locales.",
    parameters={
        "type": "object",
        "properties": {"image_path": {"type": "string"}},
        "required": ["image_path"],
    },
)
def pvz_train(image_path: str) -> Dict[str, Any]:
    return train_from_image(Path(image_path))


@tools_registry.register(
    name="pvz_teach",
    description="Ensenia a reconocer plantas: usa vision de DeepSeek para etiquetar una captura.",
    parameters={
        "type": "object",
        "properties": {"image_path": {"type": "string"}},
        "required": ["image_path"],
    },
)
def pvz_teach(image_path: str) -> Dict[str, Any]:
    return teach_from_image(Path(image_path))


if __name__ == "__main__":
    import sys

    target = Path(sys.argv[1]) if len(sys.argv) > 1 else LOGS / "s8-result.png"
    print(json.dumps(teach_from_image(target), ensure_ascii=False, indent=1))
