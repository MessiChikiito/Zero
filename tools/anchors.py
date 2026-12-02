"""Anclas de pantalla: coordenadas recordadas por funcionalidad.

Evita que el agente tenga que volver a mirar la pantalla y adivinar donde
pulsar cada vez que repite una tarea (compositor de un chat, boton de play...).
"""

import json
import time
from pathlib import Path
from typing import Any, Dict

from tools.registry import tools_registry

ANCHORS_PATH = Path("logs") / "screen_anchors.json"


def _load() -> Dict[str, Any]:
    try:
        return json.loads(ANCHORS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _store(data: Dict[str, Any]) -> None:
    ANCHORS_PATH.parent.mkdir(exist_ok=True)
    ANCHORS_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _relative(name: str, x: int, y: int) -> Dict[str, Any]:
    """Convierte coordenadas absolutas a fracción del rectángulo de la ventana."""
    from tools.windows_control import window_rect

    try:
        rect = window_rect(name)
    except Exception:
        return {}
    if not rect:
        return {}
    left, top, right, bottom = rect
    width = max(1, right - left)
    height = max(1, bottom - top)
    if not (left <= x <= right and top <= y <= bottom):
        return {}
    return {"rx": round((x - left) / width, 4), "ry": round((y - top) / height, 4)}


def resolve_anchor(name: str) -> Dict[str, Any]:
    """Devuelve el ancla con coordenadas absolutas actuales (o error si no existe)."""
    key = (name or "").strip().lower()
    data = _load()
    anchor = data.get(key)
    if not anchor:
        raise LookupError(
            f"No existe el ancla '{key}'. Anclas disponibles: {sorted(data)}"
        )

    if anchor.get("window") and "rx" in anchor and "ry" in anchor:
        from tools.windows_control import window_rect

        rect = window_rect(anchor["window"])
        if rect:
            left, top, right, bottom = rect
            anchor = dict(anchor)
            anchor["x"] = int(left + anchor["rx"] * (right - left))
            anchor["y"] = int(top + anchor["ry"] * (bottom - top))
    return anchor


@tools_registry.register(
    name="save_anchor",
    description=(
        "Guarda las coordenadas de un punto de la pantalla con un nombre, para "
        "reutilizarlas luego con click_anchor (ej. nombre 'instagram.composer')."
    ),
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "x": {"type": "integer"},
            "y": {"type": "integer"},
            "window": {"type": "string"},
            "note": {"type": "string"},
        },
        "required": ["name", "x", "y"],
    },
)
def save_anchor(
    name: str,
    x: int,
    y: int,
    window: str = "",
    note: str = "",
) -> Dict[str, Any]:
    key = (name or "").strip().lower()
    if not key:
        raise ValueError("Indica un nombre para el ancla.")

    data = _load()
    entry = {
        "x": int(x),
        "y": int(y),
        "window": window or "",
        "note": note or "",
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    if window:
        entry.update(_relative(window, int(x), int(y)))
    data[key] = entry
    _store(data)
    return {
        "saved": key,
        "x": int(x),
        "y": int(y),
        "relative": {"rx": entry.get("rx"), "ry": entry.get("ry")},
        "total": len(data),
    }


@tools_registry.register(
    name="click_anchor",
    description=(
        "Hace clic en un ancla guardada con save_anchor. Si el ancla tiene ventana, "
        "la enfoca y verifica el titulo antes de pulsar (nunca clica sobre otra "
        "ventana). Mucho mas rapido que mirar la pantalla otra vez. "
        "Requiere confirmación."
    ),
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "confirmed": {"type": "boolean"},
        },
        "required": ["name", "confirmed"],
    },
)
def click_anchor(name: str, confirmed: bool = False) -> Dict[str, Any]:
    if not confirmed:
        raise PermissionError("Hacer clic requiere confirmación explícita.")

    key = (name or "").strip().lower()
    anchor = resolve_anchor(key)

    from tools.input_control import _load_pyautogui
    from tools.windows_control import foreground_title, force_foreground

    window = anchor.get("window") or ""
    if window:
        force_foreground(window)
        time.sleep(0.25)
        title = (foreground_title() or "").lower()
        if window.lower() not in title:
            raise RuntimeError(
                f"El ancla '{key}' pertenece a '{window}' pero la ventana en primer "
                f"plano es '{foreground_title()}'. No hice clic."
            )
        anchor = resolve_anchor(key)

    pyautogui = _load_pyautogui()
    pyautogui.click(int(anchor["x"]), int(anchor["y"]))
    return {
        "anchor": key,
        "x": anchor["x"],
        "y": anchor["y"],
        "window": window,
        "title": foreground_title(),
    }


@tools_registry.register(
    name="list_anchors",
    description="Lista las anclas de coordenadas guardadas.",
    parameters={"type": "object", "properties": {}, "required": []},
)
def list_anchors() -> Dict[str, Any]:
    data = _load()
    return {"total": len(data), "anchors": data}
