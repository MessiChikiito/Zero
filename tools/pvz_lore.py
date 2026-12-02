"""Base de datos de conocimiento de PvZ2 Gardendless.

Guarda plantas (coste, recarga, vida, dano, alcance, habilidad), zombis, tiempos
y observaciones medidas en partida. Cada fila dice si el dato es de referencia o
medido en este equipo, para no mezclar certezas con estimaciones.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from tools.registry import tools_registry

LOGS = Path("logs")
DB_PATH = LOGS / "pvz_lore.db"
JSON_PATH = LOGS / "pvz_lore.json"

SCHEMA = """
CREATE TABLE IF NOT EXISTS plants (
    slot INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    cost INTEGER,
    recharge_s REAL,
    hp INTEGER,
    damage INTEGER,
    range_tiles INTEGER,
    ability TEXT,
    source TEXT DEFAULT 'referencia'
);
CREATE TABLE IF NOT EXISTS zombies (
    name TEXT PRIMARY KEY,
    hp INTEGER,
    speed_tiles_s REAL,
    damage INTEGER,
    ability TEXT,
    counters TEXT,
    first_seen TEXT,
    source TEXT DEFAULT 'referencia'
);
CREATE TABLE IF NOT EXISTS timings (
    event TEXT,
    level TEXT,
    value REAL,
    unit TEXT,
    source TEXT,
    PRIMARY KEY (event, level, source)
);
CREATE TABLE IF NOT EXISTS mechanics (
    key TEXT PRIMARY KEY,
    value TEXT,
    source TEXT
);
CREATE TABLE IF NOT EXISTS plant_catalog (
    id TEXT PRIMARY KEY,
    medal INTEGER,
    progress INTEGER
);
CREATE TABLE IF NOT EXISTS loadout (
    slot INTEGER PRIMARY KEY,
    plant_id TEXT
);
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT,
    name TEXT,
    key TEXT,
    value TEXT,
    source TEXT,
    at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""

PLANTS = [
    (1, "Sun-shroom", 25, 7.5, 300, 0, 0,
     "Genera sol; sube de nivel y produce mas con el tiempo", "referencia"),
    (2, "Puff-shroom", 25, 7.5, 300, 20, 3,
     "Dispara esporas; alcance corto de 3 casillas", "medido"),
    (3, "Cherry Bomb", 150, 50.0, 300, 1800, 1,
     "Explota en 3x3 y destruye a la mayoria de zombis", "referencia"),
    (4, "Iceberg Lettuce", 200, 30.0, 300, 0, 1,
     "Congela un zombi durante unos segundos", "referencia"),
    (5, "Girasol (sunflower)", 75, 7.5, 300, 0, 0,
     "Produce 50 de sol de forma periodica", "referencia"),
    (6, "Planta 450", 450, None, None, None, None,
     "Sin identificar; el icono muestra una planta verde con casco", "observado"),
    (7, "Planta 175 (E)", 175, None, None, None, None,
     "Sin identificar", "observado"),
    (8, "Planta 175 (R)", 175, None, None, None, None,
     "Sin identificar; bulbo blanco/rosa", "observado"),
]

ZOMBIES = [
    ("Momia basica", 190, 0.32, 100, "Camina y come plantas", "Puff-shroom en columna 2-3",
     "Antiguo Egipto Dia 2", "medido"),
    ("Momia con cono", 560, 0.32, 100, "Mas vida que la basica", "Dos Puff-shroom por carril",
     "referencia", "referencia"),
    ("Momia con cubo", 1100, 0.30, 100, "Mucha vida", "Cherry Bomb o planta de 450",
     "referencia", "referencia"),
    ("Explorador (antorcha)", 190, 0.45, 100, "Quema plantas; inmune al fuego", "Hielo o dano a distancia",
     "referencia", "referencia"),
    ("Zombi Ra", 190, 0.32, 100, "Roba sol", "Matarlo rapido",
     "referencia", "referencia"),
    ("Zombi 90 HP", 90, 0.35, 100, "Variante debil observada", "Un Puff-shroom basta",
     "Antiguo Egipto Dia 2", "medido"),
]

TIMINGS = [
    ("primer_zombi", "Antiguo Egipto Dia 2", 18.0, "s", "medido"),
    ("intervalo_oleadas", "Antiguo Egipto Dia 2", 20.0, "s", "estimado"),
    ("duracion_nivel", "Antiguo Egipto Dia 2", 150.0, "s", "medido"),
    ("caida_sol", "general", 10.0, "s", "estimado"),
    ("recarga_puff_shroom", "general", 7.5, "s", "referencia"),
    ("captura_pantalla", "tecnico", 0.031, "s", "medido"),
    ("fps_vision", "tecnico", 32.6, "fps", "medido"),
]

MECHANICS = [
    ("recoger_sol", "El sol y los nutrientes se recogen pasando el cursor por encima; no hace falta clicar", "medido"),
    ("loadout", "memoryPlantChoose del guardado: sunshroom, imitater, cherry_bomb, icebloom, ghostpepper, megagatling, cactus, powerlily", "juego"),
    ("catalogo", "El guardado del juego lista 205 plantas con su progreso y medallas", "juego"),
    ("cesped", "Rejilla de 9 columnas x 5 filas; los zombis entran por la derecha", "medido"),
    ("barra_semillas", "8 huecos en 2 filas de 4; la recarga se ve como tarjeta gris", "medido"),
    ("cortacesped", "Cada carril tiene un cortacesped de un solo uso", "referencia"),
    ("pala", "Retira una planta y libera la celda", "referencia"),
    ("adelantar", "Boton de avance rapido duplica la velocidad del nivel", "medido"),
    ("ventana", "Capturar solo el area de cliente; el raton usa el monitor primario", "medido"),
]


def connect() -> sqlite3.Connection:
    LOGS.mkdir(exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db() -> None:
    with connect() as connection:
        connection.executescript(SCHEMA)
        connection.executemany(
            "INSERT OR REPLACE INTO plants VALUES (?,?,?,?,?,?,?,?,?)", PLANTS
        )
        connection.executemany(
            "INSERT OR REPLACE INTO zombies VALUES (?,?,?,?,?,?,?,?)", ZOMBIES
        )
        connection.executemany(
            "INSERT OR REPLACE INTO timings VALUES (?,?,?,?,?)", TIMINGS
        )
        connection.executemany(
            "INSERT OR REPLACE INTO mechanics VALUES (?,?,?)", MECHANICS
        )
    export_json()


def record(kind: str, name: str, key: str, value: Any, source: str = "medido") -> None:
    with connect() as connection:
        connection.execute(
            "INSERT INTO observations (kind, name, key, value, source) VALUES (?,?,?,?,?)",
            (kind, name, key, str(value), source),
        )
    export_json()


def _table_exists(connection: sqlite3.Connection, name: str) -> bool:
    row = connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def summary() -> Dict[str, Any]:
    with connect() as connection:
        counts = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("plants", "zombies", "timings", "mechanics", "observations",
                          "plant_catalog", "loadout", "levels", "zombie_catalog")
            if _table_exists(connection, table)
        }
    return {"db": str(DB_PATH), "json": str(JSON_PATH), "filas": counts}


def query_db(topic: str = "all", text: str = "", limit: int = 25) -> Dict[str, Any]:
    topic = (topic or "all").lower()
    pattern = f"%{text.lower()}%" if text else "%"
    result: Dict[str, Any] = {}
    with connect() as connection:
        if topic in {"all", "plants"}:
            result["plants"] = [
                dict(row) for row in connection.execute(
                    "SELECT * FROM plants WHERE lower(name) LIKE ? LIMIT ?", (pattern, limit)
                )
            ]
        if topic in {"all", "zombies"}:
            result["zombies"] = [
                dict(row) for row in connection.execute(
                    "SELECT * FROM zombies WHERE lower(name) LIKE ? OR lower(ability) LIKE ? LIMIT ?",
                    (pattern, pattern, limit),
                )
            ]
        if topic in {"all", "timings"}:
            result["timings"] = [
                dict(row) for row in connection.execute(
                    "SELECT * FROM timings WHERE lower(event) LIKE ? LIMIT ?", (pattern, limit)
                )
            ]
        if topic in {"all", "mechanics"}:
            result["mechanics"] = [
                dict(row) for row in connection.execute(
                    "SELECT * FROM mechanics WHERE lower(key) LIKE ? OR lower(value) LIKE ? LIMIT ?",
                    (pattern, pattern, limit),
                )
            ]
        if topic in {"all", "catalog"}:
            result["catalog"] = [
                dict(row) for row in connection.execute(
                    "SELECT * FROM plant_catalog WHERE lower(id) LIKE ? LIMIT ?", (pattern, limit)
                )
            ]
        if topic in {"all", "loadout"}:
            result["loadout"] = [
                dict(row) for row in connection.execute(
                    "SELECT l.slot, l.plant_id, p.name, p.cost FROM loadout l "
                    "LEFT JOIN plants p ON p.slot = l.slot ORDER BY l.slot"
                )
            ]
        if topic in {"all", "levels"} and _table_exists(connection, "levels"):
            result["levels"] = [
                dict(row) for row in connection.execute(
                    "SELECT * FROM levels WHERE lower(id) LIKE ? ORDER BY id LIMIT ?", (pattern, limit)
                )
            ]
        if topic in {"all", "zombies_catalog"} and _table_exists(connection, "zombie_catalog"):
            result["zombies_catalog"] = [
                dict(row) for row in connection.execute(
                    "SELECT * FROM zombie_catalog WHERE lower(id) LIKE ? ORDER BY id LIMIT ?", (pattern, limit)
                )
            ]
        if topic in {"all", "observations"}:
            result["observations"] = [
                dict(row) for row in connection.execute(
                    "SELECT * FROM observations WHERE lower(name) LIKE ? OR lower(key) LIKE ? "
                    "ORDER BY id DESC LIMIT ?",
                    (pattern, pattern, limit),
                )
            ]
    return result


def export_json() -> None:
    data = query_db("all", "", limit=200)
    data["summary"] = summary()
    JSON_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


LOADOUT_REAL = {
    1: ("sunshroom", "Sun-shroom", 25),
    2: ("imitater", "Imitater (copia otra planta)", 25),
    3: ("cherry_bomb", "Cherry Bomb", 150),
    4: ("icebloom", "Ice Bloom", 200),
    5: ("ghostpepper", "Ghost Pepper", 75),
    6: ("megagatling", "Mega Gatling", 450),
    7: ("cactus", "Cactus", 175),
    8: ("powerlily", "Power Lily", 175),
}


def import_game_data() -> Dict[str, Any]:
    """Importa catalogo y loadout extraidos del almacenamiento del juego."""
    catalog_path = LOGS / "pvz_catalog.json"
    loadout_path = LOGS / "pvz_loadout.json"
    if not catalog_path.exists():
        return {"error": "falta logs/pvz_catalog.json"}

    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    with connect() as connection:
        connection.executemany(
            "INSERT OR REPLACE INTO plant_catalog VALUES (?,?,?)",
            [(item["id"], int(bool(item.get("medal"))), int(item.get("progress", 0))) for item in catalog],
        )
        for slot, (plant_id, name, cost) in LOADOUT_REAL.items():
            connection.execute("INSERT OR REPLACE INTO loadout VALUES (?,?)", (slot, plant_id))
            connection.execute(
                "UPDATE plants SET name=?, cost=?, source='juego' WHERE slot=?", (name, cost, slot)
            )
    if loadout_path.exists():
        data = json.loads(loadout_path.read_text(encoding="utf-8"))
        with connect() as connection:
            for slot, plant_id in enumerate(data.get("slots", []), start=1):
                connection.execute("INSERT OR REPLACE INTO loadout VALUES (?,?)", (slot, plant_id))
    export_json()
    return summary()


def seed_memories() -> int:
    """Manda los hechos clave a la memoria del asistente."""
    try:
        from memory.db import save_memory, search_memories
    except Exception:
        return 0

    facts = [
        "PvZ2 Gardendless: el sol y los nutrientes se recogen pasando el cursor por encima, no clicando.",
        "PvZ2 Gardendless: el cesped es 9 columnas x 5 filas y los zombis entran por la derecha.",
        "PvZ2 Gardendless: Puff-shroom cuesta 25, tiene 300 de vida y dispara a 3 casillas.",
        "PvZ2 Gardendless: Cherry Bomb cuesta 150 y limpia un area 3x3.",
        "PvZ2 Gardendless: la momia basica tiene 190 de vida y el primer zombi llega a los ~18 s.",
        "PvZ2 no tiene planta de largo alcance en este loadout: conviene muro denso y Cherry Bomb.",
    ]
    stored = 0
    for fact in facts:
        existing = search_memories(query=fact[:40], layer="long", limit=5)
        if any(fact[:40] in (item.get("content") or "") for item in existing):
            continue
        save_memory(content=fact, layer="long", topic="pvz2", importance=4,
                    metadata={"source": "pvz_lore"})
        stored += 1
    return stored


@tools_registry.register(
    name="pvz_lore",
    description="Consulta la base de datos de PvZ2: plantas, zombis, tiempos, mecanicas y observaciones.",
    parameters={
        "type": "object",
        "properties": {
            "topic": {"type": "string", "description": "all, plants, zombies, timings, mechanics, observations"},
            "query": {"type": "string", "description": "texto a filtrar"},
        },
        "required": [],
    },
)
def pvz_lore(topic: str = "all", query: str = "") -> Dict[str, Any]:
    return query_db(topic, query)


if __name__ == "__main__":
    init_db()
    print(json.dumps(summary(), ensure_ascii=False, indent=2))
    print(json.dumps(query_db("all", "", limit=50), ensure_ascii=False)[:1200])
