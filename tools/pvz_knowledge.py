"""Conocimiento de PvZ2 Gardendless: hechos aprendidos y consultables."""

from typing import Any, Dict

from tools.pvz_db import SEED_COST, SEED_NAME, PvzDB
from tools.registry import tools_registry

MECHANICS = [
    "En PvZ2 Gardendless el sol y los nutrientes se recogen pasando el cursor por encima; no hace falta clicar.",
    "La barra de semillas tiene 8 huecos en dos filas de 4; el 1 y el 2 son setas de 25 de sol.",
    "El Sun-shroom (hueco 1) genera sol; el Puff-shroom (hueco 2) dispara a 3 casillas.",
    "Day 2 de Ancient Egypt exige defensa densa porque el Puff-shroom tiene alcance corto.",
    "La ventana del juego se captura solo en su area de cliente; el raton usa el monitor primario.",
    "La geometria del cesped es 9 columnas x 5 filas en coordenadas relativas a la ventana.",
]


def seed_memories() -> int:
    """Guarda los hechos en la memoria del asistente (idempotente por texto)."""
    try:
        from memory.db import save_memory, search_memories
    except Exception:
        return 0

    stored = 0
    for fact in MECHANICS:
        existing = search_memories(query=fact[:40], layer="long", limit=5)
        if any(fact[:40] in (item.get("content") or "") for item in existing):
            continue
        save_memory(
            content=fact,
            layer="long",
            topic="pvz2",
            importance=4,
            metadata={"source": "vision_play"},
        )
        stored += 1
    return stored


@tools_registry.register(
    name="pvz_knowledge",
    description="Devuelve lo aprendido sobre PvZ2: plantas, costes, geometria y mecanicas.",
    parameters={"type": "object", "properties": {}, "required": []},
)
def pvz_knowledge() -> Dict[str, Any]:
    db = PvzDB()
    return {
        "mecanicas": MECHANICS,
        "plantas": {
            str(slot): {
                "nombre": SEED_NAME[slot],
                "coste": SEED_COST[slot],
                "muestras_en_cesped": len(db.plants[slot].samples),
            }
            for slot in SEED_NAME
        },
        "db": db.describe(),
    }
