"""Sesiones de juego automaticas de PvZ2: entra al nivel, juega y registra.

Cada sesion usa una semilla distinta para generar datos de entrenamiento con
plantas variadas. Todo local: no llama a ninguna API.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Dict, List, Optional

from tools import pvz_lore
from tools.registry import tools_registry
from tools.vision_controller import VisionPlayer
from tools.vision_play import capture, classify_screen, enter_level, find_game_window

LOGS = Path("logs")
SESSIONS_PATH = LOGS / "pvz-sessions.json"

# Semillas del loadout real (del guardado del juego).
SEED_NAMES = {
    1: "sunshroom",
    2: "imitater",
    3: "cherry_bomb",
    4: "icebloom",
    5: "ghostpepper",
    6: "megagatling",
    7: "cactus",
    8: "powerlily",
}
DEFAULT_SLOTS = [7, 5, 8, 4, 3]


def _load_history() -> List[Dict]:
    if SESSIONS_PATH.exists():
        try:
            return json.loads(SESSIONS_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
    return []


def _save_history(history: List[Dict]) -> None:
    LOGS.mkdir(exist_ok=True)
    SESSIONS_PATH.write_text(json.dumps(history, ensure_ascii=False, indent=1), encoding="utf-8")


def _ensure_playing(level: int, tries: int = 3) -> str:
    hwnd = find_game_window()
    if not hwnd:
        raise RuntimeError("No encuentro la ventana de PvZ2.")
    screen = "unknown"
    for _ in range(tries):
        frame = capture(hwnd)
        if frame is not None:
            screen = classify_screen(frame)
            if screen == "playing":
                # Confirmar que la partida es estable y no una transicion.
                time.sleep(0.7)
                frame = capture(hwnd)
                if frame is not None and classify_screen(frame) == "playing":
                    return "playing"
        screen = enter_level(hwnd=hwnd, level=level, verbose=False)
        if screen == "playing":
            time.sleep(0.7)
            frame = capture(hwnd)
            if frame is not None and classify_screen(frame) == "playing":
                return "playing"
        time.sleep(1.0)
    return screen


def run_sessions(
    count: int = 5,
    seconds: float = 42.0,
    slots: Optional[List[int]] = None,
    level: int = 2,
) -> Dict:
    """Juega `count` sesiones cambiando de semilla y devuelve el resumen."""
    slots = slots or (DEFAULT_SLOTS * ((count // len(DEFAULT_SLOTS)) + 1))[:count]
    history = _load_history()
    sessions: List[Dict] = []
    started = time.time()

    for index, slot in enumerate(slots, start=1):
        screen = _ensure_playing(level)
        entry = {
            "sesion": index,
            "cuando": time.strftime("%Y-%m-%d %H:%M:%S"),
            "semilla": slot,
            "planta": SEED_NAMES.get(slot, f"slot{slot}"),
            "pantalla_inicial": screen,
        }
        if screen != "playing":
            entry.update({"error": "no se pudo entrar al nivel", "plantas": 0})
            sessions.append(entry)
            continue
        try:
            player = VisionPlayer(
                lanes_to_fill=4,
                seed_slot=slot,
                verbose=False,
                tag=f"{time.strftime('%m%d-%H%M')}-{index}{SEED_NAMES.get(slot, slot)[:3]}",
            )
            summary = player.run(seconds=seconds, shot_every=10.0)
            entry.update(summary)
        except Exception as exc:  # noqa: BLE001 - una sesion rota no debe frenar el resto
            entry.update({"error": f"{type(exc).__name__}: {exc}", "plantas": 0})
        sessions.append(entry)

    hwnd = find_game_window()
    final_screen = classify_screen(capture(hwnd)) if hwnd else "sin ventana"
    totals = {
        "sesiones": len(sessions),
        "plantas": sum(item.get("plantas", 0) for item in sessions),
        "soles": sum(item.get("soles", 0) for item in sessions),
        "nutrientes": sum(item.get("nutrientes", 0) for item in sessions),
        "intentos": sum(item.get("intentos", 0) for item in sessions),
        "fallos": sum(item.get("fallos", 0) for item in sessions),
        "segundos": round(time.time() - started, 1),
    }
    history.append({"cuando": totals, "sesiones": sessions})
    _save_history(history)

    try:
        pvz_lore.record(
            "sesion",
            f"lote {len(sessions)}",
            "plantas",
            totals["plantas"],
            "vision",
        )
    except Exception:  # noqa: BLE001 - el registro de lore es opcional
        pass

    return {"totales": totals, "pantalla_final": final_screen, "sesiones": sessions}


@tools_registry.register(
    name="pvz_sessions",
    description="Juega sesiones automaticas de PvZ2 (entra al nivel, planta y registra) para generar datos locales.",
    parameters={
        "type": "object",
        "properties": {
            "count": {"type": "integer", "description": "Numero de sesiones (por defecto 5)"},
            "seconds": {"type": "number", "description": "Duracion de cada sesion en segundos"},
            "level": {"type": "integer", "description": "Nivel de Antiguo Egipto a jugar"},
        },
        "required": [],
    },
)
def pvz_sessions(count: int = 5, seconds: float = 42.0, level: int = 2) -> Dict:
    return run_sessions(count=count, seconds=seconds, level=level)


if __name__ == "__main__":
    print(json.dumps(run_sessions(), ensure_ascii=False, indent=1))
