import uvicorn

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Path
from fastapi.middleware.cors import CORSMiddleware

from config import diagnostic, settings
from core.agent_service import execute_tool, handle_chat
from core.model_router import model_router
from memory.db import (
    clear_history,
    get_chat_history,
    get_connection,
    get_session_summary,
    init_db,
    save_memory,
    save_procedure,
    search_memories,
    search_procedures,
    upsert_session_summary,
)
from schemas import (
    ChatRequest,
    ChatResponse,
    MemorySearchRequest,
    MemoryWriteRequest,
    RoutineWriteRequest,
    SessionSummaryRequest,
    SwitchModelRequest,
    ToolExecutionRequest,
)
from tools.bootstrap import load_tools
from tools.registry import tools_registry


load_tools()


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("\n--- INICIANDO ASISTENTE LOCAL (ZERO) ---")
    diagnostic()
    init_db()
    yield
    print("\n--- APAGANDO ASISTENTE LOCAL (ZERO) ---")
    print("Guardando de forma segura y liberando recursos.")


app = FastAPI(
    title="Asistente Local Modular - ZERO",
    description=(
        "API Gateway local para comandar el asistente renovado ZERO con soporte "
        "de SQLite, ruteador multimodelo Ollama/DeepSeek y fallback automatico."
    ),
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", tags=["Diagnostico"])
async def read_root():
    return {
        "status": "online",
        "app": "Zero Local Assistant Base",
        "doc_url": "/docs",
    }


@app.get("/status", tags=["Diagnostico"])
async def get_status():
    try:
        system_info = tools_registry.execute("get_system_status", {})
        sys_res = system_info.get("result", {})
    except Exception:
        sys_res = {"error": "No disponible"}

    return {
        "status": "online",
        "asistente": "ZERO",
        "active_provider": model_router.active_provider,
        "active_model": model_router.active_model,
        "sqlite_db_path": settings.clean_db_path,
        "context_messages_limit": settings.context_limit,
        "temperature_default": settings.temperature,
        "system_telemetry": sys_res,
    }


@app.get("/models", tags=["Ruteador & Multimodelo"])
async def get_models():
    ollama_models = []
    try:
        ollama_models = await model_router.ollama.list_models()
    except Exception:
        pass

    return {
        "status": "active",
        "active_provider": model_router.active_provider,
        "active_model": model_router.active_model,
        "fallback_policy": {
            "primary": f"{settings.primary_provider} ({settings.primary_model})",
            "fallback": f"{settings.fallback_provider} ({settings.fallback_model})",
        },
        "available_local_ollama_models": ollama_models,
    }


@app.get("/health", tags=["Salud Hibrida"])
async def get_health():
    sqlite_status = "ERROR"
    try:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            cursor.fetchone()
            sqlite_status = "OK"
    except Exception as exc:
        sqlite_status = f"ERROR: {str(exc)}"

    if settings.deepseek_api_key == "tu_api_key_aqui" or not settings.deepseek_api_key:
        deepseek_status = "ERROR: Clave de API no configurada en .env"
    else:
        deepseek_status = "OK (Key Detectada)"

    ollama_status = "ERROR"
    try:
        ollama_alive = await model_router.ollama.is_available()
        ollama_status = "OK (Servidor activo)" if ollama_alive else "ERROR (Servidor apagado)"
    except Exception as exc:
        ollama_status = f"ERROR: {str(exc)}"

    return {
        "asistente": "ZERO",
        "health": {
            "sqlite": sqlite_status,
            "deepseek_api": deepseek_status,
            "ollama_local": ollama_status,
        },
    }


@app.post("/switch-model", tags=["Ruteador & Multimodelo"])
async def switch_model_endpoint(payload: SwitchModelRequest):
    provider = payload.provider.strip().lower()
    model = payload.model.strip()

    if provider not in ["deepseek", "ollama"]:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Proveedor invalido: '{provider}'. "
                "Los unicos soportados son 'deepseek' u 'ollama'."
            ),
        )

    if not model:
        raise HTTPException(status_code=400, detail="El nombre del modelo de lenguaje es requerido.")

    model_router.switch_model(provider, model)
    print(f"\n[SISTEMA ZERO] Cambio dinamico a proveedor={provider.upper()} modelo={model}")

    return {
        "success": True,
        "message": "Frontera de lenguaje modificada con exito.",
        "active_provider": model_router.active_provider,
        "active_model": model_router.active_model,
    }


@app.post("/chat", response_model=ChatResponse, tags=["Asistente Core"])
async def chat_endpoint(payload: ChatRequest):
    return await handle_chat(payload)


@app.get("/history/{session_id}", tags=["Memoria"])
async def get_history_endpoint(session_id: str = Path(..., description="ID de la sesion de chat a recuperar")):
    history = get_chat_history(session_id=session_id, limit=100)
    return {
        "session_id": session_id,
        "total_messages": len(history),
        "history": history,
    }


@app.delete("/history/{session_id}", tags=["Memoria"])
async def clear_history_endpoint(session_id: str = Path(..., description="ID de la sesion de chat a vaciar")):
    was_cleared = clear_history(session_id=session_id)
    message = (
        f"La memoria de la sesion '{session_id}' ha sido vaciada."
        if was_cleared
        else f"No se encontraron mensajes para la sesion '{session_id}'."
    )
    return {
        "session_id": session_id,
        "cleared": was_cleared,
        "message": message,
    }


@app.post("/memory", tags=["Memoria"])
async def save_memory_endpoint(payload: MemoryWriteRequest):
    return save_memory(
        content=payload.content,
        layer=payload.layer,
        topic=payload.topic,
        importance=payload.importance,
        source_session_id=payload.session_id,
        metadata={"source": "api"},
    )


@app.post("/memory/search", tags=["Memoria"])
async def search_memory_endpoint(payload: MemorySearchRequest):
    return {
        "query": payload.query,
        "memories": search_memories(
            query=payload.query,
            layer=payload.layer,
            session_id=payload.session_id,
            limit=payload.limit,
        ),
        "procedures": search_procedures(query=payload.query, limit=min(payload.limit, 20)),
    }


@app.get("/memory/summary/{session_id}", tags=["Memoria"])
async def get_session_summary_endpoint(session_id: str):
    return {
        "session_id": session_id,
        "summary": get_session_summary(session_id),
    }


@app.put("/memory/summary/{session_id}", tags=["Memoria"])
async def save_session_summary_endpoint(session_id: str, payload: SessionSummaryRequest):
    return upsert_session_summary(
        session_id=session_id,
        summary=payload.summary,
        metadata={"source": "api"},
    )


@app.post("/memory/routines", tags=["Memoria Muscular"])
async def save_routine_endpoint(payload: RoutineWriteRequest):
    return save_procedure(
        trigger=payload.trigger,
        action=payload.action,
        rationale=payload.rationale,
        priority=payload.priority,
        metadata={"source": "api"},
    )


@app.get("/memory/routines", tags=["Memoria Muscular"])
async def search_routines_endpoint(query: str = "", limit: int = 20):
    return {
        "query": query,
        "routines": search_procedures(query=query, limit=limit),
    }


@app.get("/tools", tags=["Herramientas"])
async def list_available_tools():
    tools = tools_registry.list_tools()
    return {
        "total_tools": len(tools),
        "tools": tools,
        "agent_compatibility": {
            "tool_calling": True,
            "file_system_search": True,
            "windows_automation": True,
        },
    }


@app.post("/tools/execute", tags=["Herramientas"])
async def execute_tool_endpoint(payload: ToolExecutionRequest):
    return execute_tool(payload.tool_name, payload.arguments)


if __name__ == "__main__":
    uvicorn.run("main:app", host=settings.host, port=settings.port, reload=True)
