"""Curriculum: que nivel tocar y que se aprendio de el.

Los niveles y los catalogos vienen del propio juego (`pvz_lore.db`), pero solo traen
`id` y `progress`, sin costes ni oleadas detalladas. Por eso aqui no se inventan
planes ricos: se ordena por progreso real y se guarda que paso en cada intento,
apoyandose en los episodios medidos para decidir el siguiente paso.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from tools.registry import tools_registry

LOGS = Path("logs")
LORE = LOGS / "pvz_lore.db"
EPISODES = LOGS / "pvz_episodes.db"

# Plan base medido en partidas reales: llenar las primeras columnas con la planta
# de daño del loadout y priorizar las filas con amenaza (lo calcula el controlador).
DEFAULT_PLAN = {
    "columnas": 4,
    "slot": 7,
    "filas": [0, 1, 2, 3, 4],
    "nota": "plan base: 4 columnas con la planta de dano; filas reordenadas por amenaza",
}


def levels() -> List[Dict[str, Any]]:
    if not LORE.exists():
        return []
    connection = sqlite3.connect(LORE)
    try:
        # `progress` solo dice si esta desbloqueado; el orden jugable es mundo y dia.
        rows = connection.execute(
            "SELECT id, world, day, progress FROM levels"
            " ORDER BY progress DESC, world, CAST(day AS INTEGER)"
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        connection.close()
    return [{"id": r[0], "world": r[1], "day": r[2], "progress": r[3]} for r in rows]


def played() -> Dict[Optional[int], Dict[str, Any]]:
    """Resumen por nivel de lo ya intentado."""
    if not EPISODES.exists():
        return {}
    connection = sqlite3.connect(EPISODES)
    try:
        rows = connection.execute(
            "SELECT nivel, COUNT(*), MAX(plantas), SUM(fallos), SUM(intentos) FROM episodes GROUP BY nivel"
        ).fetchall()
    except sqlite3.Error:
        return {}
    finally:
        connection.close()
    return {
        r[0]: {"intentos_partida": r[1], "max_plantas": r[2], "fallos": r[3], "intentos": r[4]}
        for r in rows
    }


def next_targets(count: int = 5) -> List[Dict[str, Any]]:
    """Siguientes niveles por progreso, marcando los ya jugados."""
    done = played()
    out = []
    for item in levels():
        record = done.get(item["id"]) or done.get(item["progress"])
        out.append({**item, "jugado": bool(record), "historial": record})
        if len(out) >= count:
            break
    return out


def plan_for(level: Any) -> Dict[str, Any]:
    return {**DEFAULT_PLAN, "nivel": level}


@tools_registry.register(
    name="pvz_curriculum",
    description=(
        "Propone los siguientes niveles de PvZ2 por progreso real, con su historial de "
        "partidas y el plan de plantado base."
    ),
    parameters={
        "type": "object",
        "properties": {"cantidad": {"type": "integer", "description": "Cuantos niveles listar"}},
        "required": [],
    },
)
def pvz_curriculum(cantidad: int = 5) -> Dict[str, Any]:
    targets = next_targets(cantidad)
    return {
        "niveles_totales": len(levels()),
        "siguientes": targets,
        "plan_base": DEFAULT_PLAN,
    }


@tools_registry.register(
    name="pvz_plan",
    description="Devuelve el plan de plantado para un nivel concreto (columnas, slot y orden de filas).",
    parameters={
        "type": "object",
        "properties": {"nivel": {"type": "string", "description": "Id del nivel, por ejemplo egypt2"}},
        "required": ["nivel"],
    },
)
def pvz_plan(nivel: str = "") -> Dict[str, Any]:
    return plan_for(nivel)
