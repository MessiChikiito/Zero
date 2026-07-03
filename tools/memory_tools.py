from typing import Any, Dict, Optional

from memory.db import (
    get_chat_history,
    get_session_summary,
    save_memory,
    save_procedure,
    search_memories,
    search_procedures,
    upsert_session_summary,
)
from tools.registry import tools_registry


@tools_registry.register(
    name="save_note",
    description="Guarda una nota como memoria de largo plazo.",
    parameters={
        "type": "object",
        "properties": {
            "session_id": {"type": "string"},
            "note": {"type": "string"},
            "topic": {"type": "string"},
            "importance": {"type": "integer", "minimum": 1, "maximum": 5},
        },
        "required": ["session_id", "note"],
    },
)
def save_note(
    session_id: str,
    note: str,
    topic: str = "general",
    importance: int = 3,
) -> Dict[str, Any]:
    memory = save_memory(
        content=note,
        layer="long",
        topic=topic,
        importance=importance,
        source_session_id=session_id,
        metadata={"source": "save_note_tool"},
    )
    return {
        "status": "saved",
        "memory": memory,
    }


@tools_registry.register(
    name="remember_fact",
    description="Guarda un recuerdo curado en memoria media o larga.",
    parameters={
        "type": "object",
        "properties": {
            "content": {"type": "string"},
            "layer": {"type": "string", "enum": ["medium", "long"]},
            "topic": {"type": "string"},
            "importance": {"type": "integer", "minimum": 1, "maximum": 5},
            "session_id": {"type": "string"},
        },
        "required": ["content"],
    },
)
def remember_fact(
    content: str,
    layer: str = "long",
    topic: str = "general",
    importance: int = 3,
    session_id: Optional[str] = None,
) -> Dict[str, Any]:
    memory = save_memory(
        content=content,
        layer=layer,
        topic=topic,
        importance=importance,
        source_session_id=session_id,
        metadata={"source": "remember_fact_tool"},
    )
    return {
        "status": "saved",
        "memory": memory,
    }


@tools_registry.register(
    name="save_session_summary",
    description="Guarda o actualiza el resumen de memoria media para una sesion.",
    parameters={
        "type": "object",
        "properties": {
            "session_id": {"type": "string"},
            "summary": {"type": "string"},
        },
        "required": ["session_id", "summary"],
    },
)
def save_session_summary(session_id: str, summary: str) -> Dict[str, Any]:
    return {
        "status": "saved",
        "summary": upsert_session_summary(
            session_id=session_id,
            summary=summary,
            metadata={"source": "save_session_summary_tool"},
        ),
    }


@tools_registry.register(
    name="get_session_summary",
    description="Recupera el resumen de memoria media de una sesion.",
    parameters={
        "type": "object",
        "properties": {
            "session_id": {"type": "string"},
        },
        "required": ["session_id"],
    },
)
def get_summary(session_id: str) -> Dict[str, Any]:
    return {
        "session_id": session_id,
        "summary": get_session_summary(session_id),
    }


@tools_registry.register(
    name="save_routine",
    description="Guarda una rutina de memoria muscular: cuando pase X, hacer Y.",
    parameters={
        "type": "object",
        "properties": {
            "trigger": {"type": "string"},
            "action": {"type": "string"},
            "rationale": {"type": "string"},
            "priority": {"type": "integer", "minimum": 1, "maximum": 5},
        },
        "required": ["trigger", "action"],
    },
)
def save_routine(
    trigger: str,
    action: str,
    rationale: Optional[str] = None,
    priority: int = 3,
) -> Dict[str, Any]:
    return {
        "status": "saved",
        "routine": save_procedure(
            trigger=trigger,
            action=action,
            rationale=rationale,
            priority=priority,
            metadata={"source": "save_routine_tool"},
        ),
    }


@tools_registry.register(
    name="search_memory",
    description="Busca en memoria corta, media, larga y muscular.",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "session_id": {"type": "string"},
            "layer": {"type": "string", "enum": ["medium", "long"]},
            "limit": {"type": "integer"},
        },
        "required": ["query"],
    },
)
def search_memory(
    query: str,
    session_id: Optional[str] = None,
    layer: Optional[str] = None,
    limit: int = 20,
) -> Dict[str, Any]:
    query_lower = query.lower()
    short_matches = []

    if session_id:
        history = get_chat_history(session_id=session_id, limit=200)
        for item in history:
            content = (item.get("content") or "").lower()
            if query_lower in content:
                short_matches.append(item)

    return {
        "query": query,
        "session_id": session_id,
        "short_term_matches": short_matches[:limit],
        "curated_memories": search_memories(
            query=query,
            layer=layer,
            session_id=session_id,
            limit=limit,
        ),
        "procedural_matches": search_procedures(query=query, limit=min(limit, 10)),
    }
