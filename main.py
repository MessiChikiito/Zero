import sys

from core.settings_migration import migrate_store_settings

# Antes de importar módulos que leen ajustes del disco.
migrate_store_settings()

import uvicorn

from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException, Path, Request
from fastapi.middleware.cors import CORSMiddleware

from config import diagnostic, settings
from core.agent_service import DESKTOP_LOCK, execute_tool, handle_chat, run_control_tool, stop_task, task_progress, uses_desktop
from core.fast_actions import SHORTCUT_EXAMPLES
from core.model_router import model_router
from memory.db import (
    clear_history,
    get_chat_history,
    get_task_feedback,
    save_task_feedback,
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
    TaskFeedbackRequest,
    MemorySearchRequest,
    MemoryWriteRequest,
    RoutineWriteRequest,
    SessionSummaryRequest,
    SwitchModelRequest,
    ToolExecutionRequest,
    ControlExecutionRequest,
)
from tools.bootstrap import load_tools
from tools import autonomy
from tools.browser_control import close_browser_if_running
from tools.pc_control import get_control_token

# Las consolas de Windows usan cp1252 por defecto y los logs de Zero incluyen
# emojis; sin esto, un simple print revienta con UnicodeEncodeError.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
from tools.registry import tools_registry


load_tools()


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("\n--- INICIANDO ASISTENTE LOCAL (ZERO) ---")
    diagnostic()
    init_db()
    autonomy.install_stop_hotkey()
    try:
        yield
    finally:
        await run_control_tool(close_browser_if_running)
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
            "fallback": "deepseek (deepseek-flash)" if settings.fallback_provider == "deepseek" else None,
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
async def chat_endpoint(
    payload: ChatRequest, request: Request, authorization: str | None = Header(default=None),
):
    if uses_desktop(payload):
        _require_local_or_control(request, authorization)
    return await handle_chat(payload)


def _require_local_or_control(request: Request, authorization: str | None):
    host = request.client.host if request.client else ""
    if host not in {"127.0.0.1", "::1", "localhost"} or request.headers.get("origin"):
        require_control_auth(authorization)


@app.get("/tasks/{task_id}")
async def read_task_progress(task_id: str, request: Request, authorization: str | None = Header(default=None)):
    _require_local_or_control(request, authorization)
    return {"phase": task_progress(task_id)}


@app.post("/tasks/{task_id}/stop")
async def stop_active_task(task_id: str, request: Request, authorization: str | None = Header(default=None)):
    _require_local_or_control(request, authorization)
    return {"stopping": stop_task(task_id)}


@app.get("/feedback/{session_id}/{response_id}")
@app.get("/feedback/{session_id}/latest")
def read_feedback(session_id: str, request: Request, response_id: int | None = None,
                  authorization: str | None = Header(default=None)):
    _require_local_or_control(request, authorization)
    result = get_task_feedback(session_id, response_id)
    if result is None:
        raise HTTPException(status_code=404, detail="No encontré esa tarea.")
    return result


@app.put("/feedback/{session_id}/{response_id}")
def update_feedback(session_id: str, response_id: int, payload: TaskFeedbackRequest,
                    request: Request, authorization: str | None = Header(default=None)):
    _require_local_or_control(request, authorization)
    note = payload.note.strip()
    if payload.remember and not note:
        raise HTTPException(status_code=422, detail="Escribe una corrección para recordar.")
    result = save_task_feedback(session_id, response_id, payload.rating, note, payload.remember)
    if result is None:
        raise HTTPException(status_code=404, detail="No encontré esa tarea.")
    return result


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
async def execute_tool_endpoint(
    payload: ToolExecutionRequest, authorization: str | None = Header(default=None),
):
    require_control_auth(authorization)
    if DESKTOP_LOCK.locked():
        raise HTTPException(status_code=409, detail="Zero ya está usando el escritorio.")
    async with DESKTOP_LOCK:
        return await run_control_tool(execute_tool, payload.tool_name, payload.arguments)


CONTROL_TOOLS = {
    "capture_screen",
    "open_allowed_app",
    "open_browser_url",
    "read_allowed_file",
    "write_allowed_file",
    "list_windows",
    "inspect_window",
    "invoke_window_control",
    "focus_window",
    "move_window",
    "close_window",
    "dismiss_dialog",
    "move_mouse",
    "click",
    "drag",
    "scroll",
    "wait",
    "wait_for_window",
    "save_anchor",
    "click_anchor",
    "list_anchors",
    "open_url_in_window",
    "open_url_in_new_window",
    "read_window_text",
    "send_instagram_dm",
    "send_whatsapp_message",
    "open_steam_game",
    "wallpaper_engine",
    "type_text",
    "press_hotkey",
    "open_application",
    "open_folder",
    "open_in_opera",
    "search_in_opera",
    "browser_navigate",
    "browser_click",
    "browser_type",
    "browser_read",
    "browser_screenshot",
    "browser_close",
    "look_at_screen",
    "search_web_data",
    "fetch_web_page",
    "create_word_document",
    "read_word_document",
    "pvz_lore",
    "pvz_knowledge",
    "pvz_teach",
    "pvz_train",
    "pvz_autotrain",
}


def require_control_auth(authorization: str | None) -> None:
    expected = f"Bearer {get_control_token()}"
    if authorization != expected:
        raise HTTPException(status_code=401, detail="Token de control inválido.")


@app.get("/control/shortcuts", tags=["Control del PC"])
async def control_shortcuts(authorization: str | None = Header(default=None)):
    require_control_auth(authorization)
    return {"total": len(SHORTCUT_EXAMPLES), "examples": SHORTCUT_EXAMPLES}


@app.get("/control/status", tags=["Control del PC"])
async def control_status(authorization: str | None = Header(default=None)):
    require_control_auth(authorization)
    return {
        "enabled": True,
        "host": settings.host,
        "port": settings.port,
        "remote_access": settings.host not in {"127.0.0.1", "localhost", "::1"},
        "allowed_folders_configured": bool(settings.control_allowed_folders),
        "allowed_apps": settings.control_allowed_apps,
        "allowed_windows": settings.control_allowed_windows,
        "allowed_domains": settings.control_allowed_domains,
        "tools": sorted(CONTROL_TOOLS),
    }


@app.get("/control/bootstrap-token", tags=["Control del PC"])
async def control_bootstrap_token(request: Request):
    client_host = request.client.host if request.client else ""
    if client_host not in {"127.0.0.1", "::1", "localhost"} or request.headers.get("origin"):
        raise HTTPException(status_code=403, detail="Solo está disponible desde el equipo local.")
    if settings.control_api_token:
        return {"configured": True, "message": "Usa el token definido en CONTROL_API_TOKEN."}
    return {"configured": False, "token": get_control_token()}


@app.post("/control/execute", tags=["Control del PC"])
async def control_execute(
    payload: ControlExecutionRequest,
    authorization: str | None = Header(default=None),
):
    require_control_auth(authorization)
    if payload.tool_name not in CONTROL_TOOLS:
        raise HTTPException(
            status_code=403,
            detail="La herramienta no está disponible en la superficie de control.",
        )
    if DESKTOP_LOCK.locked():
        raise HTTPException(status_code=409, detail="Zero ya está usando el escritorio.")
    async with DESKTOP_LOCK:
        return await run_control_tool(
            execute_tool, payload.tool_name, payload.arguments, allow_sensitive=True,
        )


if __name__ == "__main__":
    uvicorn.run("main:app", host=settings.host, port=settings.port, reload=True)
