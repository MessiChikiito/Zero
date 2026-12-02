"""Registro de episodios: la memoria con la que el asistente aprende de jugar.

Cada partida deja una fila con lo que paso (intentos, fallos, soles reales, plantas)
y el resultado. Es la base para comparar estrategias sin inventar: las decisiones se
apoyan en datos medidos, no en el log suelto, que no registra muertes ni zombies.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from tools.registry import tools_registry

LOGS = Path("logs")
DB = LOGS / "pvz_episodes.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS episodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cuando TEXT NOT NULL,
    tag TEXT,
    nivel INTEGER,
    segundos REAL,
    plantas INTEGER,
    intentos INTEGER,
    fallos INTEGER,
    soles_reales INTEGER,
    motivo TEXT,
    modelo_pares INTEGER,
    modelo_validacion REAL,
    extra TEXT
)
"""


def _connect() -> sqlite3.Connection:
    LOGS.mkdir(exist_ok=True)
    connection = sqlite3.connect(DB)
    connection.execute(SCHEMA)
    return connection


def record(summary: Dict[str, Any], level: Optional[int] = None) -> Dict[str, Any]:
    """Guarda un episodio a partir del resumen que devuelve el controlador."""
    cells = summary.get("creencias") or {}
    learned = summary.get("modelo_celdas") or {}
    row = (
        time.strftime("%Y-%m-%d %H:%M:%S"),
        summary.get("tag") or "",
        level,
        summary.get("segundos"),
        summary.get("plantas"),
        summary.get("intentos"),
        summary.get("fallos"),
        summary.get("soles_reales"),
        summary.get("motivo"),
        learned.get("pares"),
        learned.get("validacion"),
        json.dumps(cells, ensure_ascii=False),
    )
    with _connect() as connection:
        cursor = connection.execute(
            "INSERT INTO episodes (cuando, tag, nivel, segundos, plantas, intentos, fallos,"
            " soles_reales, motivo, modelo_pares, modelo_validacion, extra)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            row,
        )
        episode_id = cursor.lastrowid
    return {"id": episode_id, "guardado": True}


def stats() -> Dict[str, Any]:
    with _connect() as connection:
        total = connection.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
        recent = connection.execute(
            "SELECT cuando, plantas, intentos, fallos, soles_reales, motivo"
            " FROM episodes ORDER BY id DESC LIMIT 10"
        ).fetchall()
        aggregate = connection.execute(
            "SELECT AVG(plantas), AVG(intentos), AVG(fallos), MAX(plantas) FROM episodes"
        ).fetchone()
    return {
        "episodios": total,
        "medias": {
            "plantas": round(aggregate[0], 2) if aggregate[0] is not None else None,
            "intentos": round(aggregate[1], 2) if aggregate[1] is not None else None,
            "fallos": round(aggregate[2], 2) if aggregate[2] is not None else None,
            "max_plantas": aggregate[3],
        },
        "ultimos": [list(item) for item in recent],
    }


@tools_registry.register(
    name="pvz_episodes",
    description="Historico de partidas de PvZ2 con sus resultados, para comparar estrategias.",
    parameters={"type": "object", "properties": {}, "required": []},
)
def pvz_episodes() -> Dict[str, Any]:
    return stats()
