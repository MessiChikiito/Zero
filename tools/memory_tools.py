from typing import Dict, Any

from tools.registry import tools_registry
from memory.db import get_chat_history, save_message


@tools_registry.register(
    name="save_note",
    description="Guarda una nota corta en la memoria SQLite.",
    parameters={
        "type": "object",
        "properties": {
            "session_id": {"type": "string"},
            "note": {"type": "string"}
        },
        "required": ["session_id", "note"]
    }
)
def save_note(session_id: str, note: str) -> Dict[str, Any]:
    save_message(session_id=session_id, role="note", content=note)
    return {
        "session_id": session_id,
        "status": "saved",
        "note": note,
    }


@tools_registry.register(
    name="search_memory",
    description="Busca texto dentro del historial de una sesión.",
    parameters={
        "type": "object",
        "properties": {
            "session_id": {"type": "string"},
            "query": {"type": "string"}
        },
        "required": ["session_id", "query"]
    }
)
def search_memory(session_id: str, query: str) -> Dict[str, Any]:
    history = get_chat_history(session_id=session_id, limit=200)
    matches = []

    query_lower = query.lower()
    for item in history:
        content = (item.get("content") or "").lower()
        if query_lower in content:
            matches.append(item)

    return {
        "session_id": session_id,
        "query": query,
        "matches": matches[:20],
        "total_matches": len(matches),
    }