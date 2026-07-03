import json
import os
import sqlite3
import time
from typing import Any, Dict, List, Optional

from config import settings


MEMORY_LAYERS = {"medium", "long"}


def get_connection() -> sqlite3.Connection:
    """
    Establece una conexion SQLite usando la ruta de config.py.
    Habilita filas dict-like para acceder por nombre de columna.
    """
    db_path = settings.clean_db_path
    dir_name = os.path.dirname(db_path)

    if dir_name:
        os.makedirs(dir_name, exist_ok=True)

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return dict(row)


def init_db() -> None:
    """
    Inicializa la memoria por capas de Zero.

    - messages: corto plazo, historial conversacional crudo.
    - session_summaries: medio plazo, resumen vivo por sesion/proyecto.
    - memories: medio/largo plazo, recuerdos curados y buscables.
    - procedural_memory: memoria muscular, rutinas y habitos operativos.
    - tool_events: bitacora de acciones ejecutadas por herramientas.
    """
    with get_connection() as conn:
        cursor = conn.cursor()

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'system')),
                content TEXT NOT NULL,
                timestamp REAL NOT NULL,
                metadata TEXT
            )
            """
        )

        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_messages_session_time
            ON messages (session_id, timestamp)
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS session_summaries (
                session_id TEXT PRIMARY KEY,
                summary TEXT NOT NULL,
                updated_at REAL NOT NULL,
                metadata TEXT
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                layer TEXT NOT NULL CHECK(layer IN ('medium', 'long')),
                topic TEXT NOT NULL DEFAULT 'general',
                content TEXT NOT NULL,
                importance INTEGER NOT NULL DEFAULT 3 CHECK(importance BETWEEN 1 AND 5),
                source_session_id TEXT,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                last_seen_at REAL,
                metadata TEXT
            )
            """
        )

        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_memories_layer_topic
            ON memories (layer, topic)
            """
        )

        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_memories_source_session
            ON memories (source_session_id)
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS procedural_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trigger TEXT NOT NULL,
                action TEXT NOT NULL,
                rationale TEXT,
                priority INTEGER NOT NULL DEFAULT 3 CHECK(priority BETWEEN 1 AND 5),
                times_used INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                last_used_at REAL,
                metadata TEXT
            )
            """
        )

        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_procedural_priority
            ON procedural_memory (priority, updated_at)
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS tool_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                tool_name TEXT NOT NULL,
                arguments TEXT,
                success INTEGER NOT NULL,
                result TEXT,
                error TEXT,
                timestamp REAL NOT NULL
            )
            """
        )

        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_tool_events_session_time
            ON tool_events (session_id, timestamp)
            """
        )

        conn.commit()

    print(f"Base de datos SQLite inicializada en: '{settings.clean_db_path}'")


def save_message(
    session_id: str,
    role: str,
    content: str,
    extra_metadata: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Guarda un mensaje de corto plazo. Solo acepta roles compatibles con chat.
    """
    now = time.time()

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO messages (session_id, role, content, timestamp, metadata)
            VALUES (?, ?, ?, ?, ?)
            """,
            (session_id, role, content, now, extra_metadata),
        )
        conn.commit()
        last_id = cursor.lastrowid

    return {
        "id": last_id,
        "session_id": session_id,
        "role": role,
        "content": content,
        "timestamp": now,
        "metadata": extra_metadata,
    }


def get_chat_history(session_id: str, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """
    Recupera memoria corta en orden cronologico para alimentar al LLM.
    """
    if limit is None:
        limit = settings.context_limit

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT role, content, timestamp
            FROM (
                SELECT role, content, timestamp
                FROM messages
                WHERE session_id = ?
                ORDER BY timestamp DESC
                LIMIT ?
            )
            ORDER BY timestamp ASC
            """,
            (session_id, limit),
        )
        rows = cursor.fetchall()

    return [{"role": row["role"], "content": row["content"]} for row in rows]


def clear_history(session_id: str) -> bool:
    """
    Borra solo la memoria corta de una sesion.
    """
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        conn.commit()
        changes = cursor.rowcount

    return changes > 0


def upsert_session_summary(
    session_id: str,
    summary: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    now = time.time()
    metadata_json = json.dumps(metadata or {}, ensure_ascii=False)

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO session_summaries (session_id, summary, updated_at, metadata)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                summary = excluded.summary,
                updated_at = excluded.updated_at,
                metadata = excluded.metadata
            """,
            (session_id, summary, now, metadata_json),
        )
        conn.commit()

    return {
        "session_id": session_id,
        "summary": summary,
        "updated_at": now,
        "metadata": metadata or {},
    }


def get_session_summary(session_id: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT session_id, summary, updated_at, metadata
            FROM session_summaries
            WHERE session_id = ?
            """,
            (session_id,),
        )
        row = cursor.fetchone()

    return _row_to_dict(row) if row else None


def save_memory(
    content: str,
    layer: str = "long",
    topic: str = "general",
    importance: int = 3,
    source_session_id: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if layer not in MEMORY_LAYERS:
        raise ValueError(f"Capa de memoria invalida: {layer}. Usa: {sorted(MEMORY_LAYERS)}")

    now = time.time()
    metadata_json = json.dumps(metadata or {}, ensure_ascii=False)

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO memories (
                layer, topic, content, importance, source_session_id,
                created_at, updated_at, last_seen_at, metadata
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                layer,
                topic or "general",
                content,
                importance,
                source_session_id,
                now,
                now,
                None,
                metadata_json,
            ),
        )
        conn.commit()
        memory_id = cursor.lastrowid

    return {
        "id": memory_id,
        "layer": layer,
        "topic": topic or "general",
        "content": content,
        "importance": importance,
        "source_session_id": source_session_id,
        "created_at": now,
        "updated_at": now,
        "metadata": metadata or {},
    }


def search_memories(
    query: str,
    layer: Optional[str] = None,
    session_id: Optional[str] = None,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    pattern = f"%{query.strip()}%" if query else "%"
    clauses = ["(topic LIKE ? OR content LIKE ?)"]
    params: List[Any] = [pattern, pattern]

    if layer:
        clauses.append("layer = ?")
        params.append(layer)

    if session_id:
        clauses.append("(source_session_id = ? OR source_session_id IS NULL)")
        params.append(session_id)

    params.append(limit)

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            f"""
            SELECT id, layer, topic, content, importance, source_session_id,
                   created_at, updated_at, last_seen_at, metadata
            FROM memories
            WHERE {' AND '.join(clauses)}
            ORDER BY importance DESC, updated_at DESC
            LIMIT ?
            """,
            params,
        )
        rows = cursor.fetchall()

        ids = [row["id"] for row in rows]
        if ids:
            placeholders = ",".join("?" for _ in ids)
            cursor.execute(
                f"UPDATE memories SET last_seen_at = ? WHERE id IN ({placeholders})",
                [time.time(), *ids],
            )
            conn.commit()

    return [_row_to_dict(row) for row in rows]


def save_procedure(
    trigger: str,
    action: str,
    rationale: Optional[str] = None,
    priority: int = 3,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    now = time.time()
    metadata_json = json.dumps(metadata or {}, ensure_ascii=False)

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO procedural_memory (
                trigger, action, rationale, priority, times_used,
                created_at, updated_at, last_used_at, metadata
            )
            VALUES (?, ?, ?, ?, 0, ?, ?, NULL, ?)
            """,
            (trigger, action, rationale, priority, now, now, metadata_json),
        )
        conn.commit()
        procedure_id = cursor.lastrowid

    return {
        "id": procedure_id,
        "trigger": trigger,
        "action": action,
        "rationale": rationale,
        "priority": priority,
        "times_used": 0,
        "created_at": now,
        "updated_at": now,
        "metadata": metadata or {},
    }


def search_procedures(query: str = "", limit: int = 10) -> List[Dict[str, Any]]:
    pattern = f"%{query.strip()}%" if query else "%"

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, trigger, action, rationale, priority, times_used,
                   created_at, updated_at, last_used_at, metadata
            FROM procedural_memory
            WHERE trigger LIKE ? OR action LIKE ? OR COALESCE(rationale, '') LIKE ?
            ORDER BY priority DESC, times_used DESC, updated_at DESC
            LIMIT ?
            """,
            (pattern, pattern, pattern, limit),
        )
        rows = cursor.fetchall()

    return [_row_to_dict(row) for row in rows]


def record_tool_event(
    tool_name: str,
    arguments: Dict[str, Any],
    success: bool,
    session_id: Optional[str] = None,
    result: Optional[Any] = None,
    error: Optional[str] = None,
) -> Dict[str, Any]:
    now = time.time()

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO tool_events (
                session_id, tool_name, arguments, success, result, error, timestamp
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                tool_name,
                json.dumps(arguments or {}, ensure_ascii=False),
                1 if success else 0,
                json.dumps(result, ensure_ascii=False) if result is not None else None,
                error,
                now,
            ),
        )
        conn.commit()
        event_id = cursor.lastrowid

    return {
        "id": event_id,
        "session_id": session_id,
        "tool_name": tool_name,
        "success": success,
        "timestamp": now,
    }


def build_memory_context(session_id: str, query: str, limit: int = 8) -> Optional[Dict[str, str]]:
    """
    Construye un bloque de contexto para el LLM con memoria media, larga y muscular.
    """
    summary = get_session_summary(session_id)
    memories = search_memories(query=query, session_id=session_id, limit=limit)
    procedures = search_procedures(query=query, limit=5)

    sections: List[str] = []

    if summary:
        sections.append(f"Resumen de esta sesion:\n- {summary['summary']}")

    if memories:
        memory_lines = [
            f"- [{item['layer']}/{item['topic']}/importancia {item['importance']}] {item['content']}"
            for item in memories
        ]
        sections.append("Memoria relevante:\n" + "\n".join(memory_lines))

    if procedures:
        procedure_lines = [
            f"- Si {item['trigger']}: {item['action']}"
            for item in procedures
        ]
        sections.append("Memoria muscular relevante:\n" + "\n".join(procedure_lines))

    if not sections:
        return None

    return {
        "role": "system",
        "content": "Contexto interno de memoria de Zero:\n\n" + "\n\n".join(sections),
    }
