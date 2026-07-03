import json
import uvicorn

from contextlib import asynccontextmanager
from typing import Optional, Dict, Any, List

from fastapi import FastAPI, HTTPException, Path
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from config import settings, diagnostic
from memory.db import init_db, save_message, get_chat_history, clear_history, get_connection
from core.model_router import model_router
from tools.registry import tools_registry


# ==============================================================================
# HELPERS - FUNCIONES PRIVADAS REUTILIZABLES
# ==============================================================================

def _extract_tool_call(text: str) -> Optional[Dict[str, Any]]:
    """
    Extrae una llamada a herramienta en formato JSON desde el texto de respuesta del LLM.
    Formato esperado: {"action": "nombre_tool", "arguments": {...}}
    """
    if not text:
        return None

    raw = text.strip()

    if not (raw.startswith("{") and raw.endswith("}")):
        return None

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None

    if not isinstance(payload, dict):
        return None

    if "action" not in payload:
        return None

    if "arguments" not in payload or not isinstance(payload["arguments"], dict):
        payload["arguments"] = {}

    return payload


def _build_agent_prompt() -> Dict[str, str]:
    """Construye el system prompt para modo agente con herramientas disponibles."""
    tools_list = tools_registry.list_tools()
    
    return {
        "role": "system",
        "content": f"""Eres Zero en modo agente.

Dispones de estas herramientas:

{json.dumps(tools_list, ensure_ascii=False, indent=2)}

Si una petición requiere una herramienta:

Responde EXCLUSIVAMENTE JSON.

Formato:

{{
    "action": "nombre_tool",
    "arguments": {{}}
}}

No uses markdown.
No uses texto adicional.

Si NO necesitas herramienta:
responde normalmente."""
    }


def _build_chat_prompt() -> Dict[str, str]:
    """Construye el system prompt para modo chat normal."""
    return {
        "role": "system",
        "content": "Eres Zero, un asistente local útil, directo y claro."
    }


def _execute_tool(tool_name: str, tool_arguments: Dict[str, Any]) -> Dict[str, Any]:
    """
    Ejecuta una herramienta y retorna el resultado.
    Lanza HTTPException si falla.
    """
    result = tools_registry.execute(tool_name, tool_arguments)

    if not result.get("success"):
        raise HTTPException(
            status_code=400,
            detail=f"Error ejecutando la herramienta '{tool_name}': {result.get('error')}"
        )

    return result


def _handle_tool_shortcut(user_msg: str) -> Optional[Dict[str, Any]]:
    """
    Detecta si el mensaje contiene un acceso directo a herramienta (ej: "!status").
    Retorna el resultado de la herramienta o None si no hay shortcut.
    """
    shortcut = detect_tool_shortcut(user_msg)
    
    if not shortcut:
        return None
    
    return _execute_tool(shortcut["action"], shortcut["arguments"])


async def _process_agent_response(
    assistant_reply: str,
    messages_history: List[Dict[str, str]],
    full_messages_payload: List[Dict[str, Any]],
    session_id: str,
    payload: "ChatRequest"
) -> Optional[Dict[str, Any]]:
    """
    Si el modo es agent y el LLM retornó un tool call, lo ejecuta y genera respuesta final.
    Retorna el diccionario con result si hay tool call ejecutado, None si no.
    """
    tool_call = _extract_tool_call(assistant_reply)

    if not tool_call:
        # No hay tool call en la respuesta, retornar None para continuar flujo normal
        return None

    tool_name = tool_call["action"]
    tool_arguments = tool_call.get("arguments", {})

    # Ejecutar herramienta
    tool_result = _execute_tool(tool_name, tool_arguments)

    print("\n=== TOOL RESULT ===")
    print(tool_result)
    print("===================\n")

    # Construir mensajes incluyendo el tool call y su resultado
    tool_messages = full_messages_payload + [
        {"role": "assistant", "content": assistant_reply},
        {"role": "tool", "content": json.dumps(tool_result, ensure_ascii=False)}
    ]

    # Generar respuesta final del LLM basada en resultado de herramienta
    final_response = await model_router.generate_response(
        messages=tool_messages,
        mode=payload.mode,
        provider=payload.provider,
        model=payload.model,
        temperature=payload.temperature,
        max_tokens=payload.max_tokens
    )

    if not final_response.get("success"):
        raise HTTPException(
            status_code=502,
            detail=f"Fallo del servicio Zero: {final_response.get('error')}"
        )

    return {
        "assistant_reply": final_response["content"],
        "model_resolved": final_response["model"],
        "usage_info": final_response["usage"],
        "fallback_activated": final_response.get("fallback_activated", False),
        "original_error": final_response.get("original_error", None),
        "profile_used": final_response.get("profile", "agent")
    }


# ==============================================================================
# LIFESPAN
# ==============================================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    print("\n--- INICIANDO ASISTENTE LOCAL (ZERO) ---")
    diagnostic()
    init_db()
    yield
    print("\n--- APAGANDO ASISTENTE LOCAL (ZERO) ---")
    print("Guardando de forma segura y liberando recursos.")


# ==============================================================================
# APP
# ==============================================================================

app = FastAPI(
    title="Asistente Local Modular - ZERO",
    description="API Gateway local para comandar el asistente renovado ZERO con soporte de SQLite, ruteador multimodelo Ollama/DeepSeek y fallback automático.",
    version="2.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==============================================================================
# MODELOS DE DATOS
# ==============================================================================

class ChatRequest(BaseModel):
    message: str = Field(..., description="El mensaje de texto continuo enviado por el usuario.")
    session_id: str = Field("default", description="Identificador único para aislar los hilos de conversación en SQLite.")
    mode: Optional[str] = Field(None, description="Perfil manual: chat, code, reasoning, agent, creative.")
    provider: Optional[str] = Field(None, description="Override manual del proveedor: ollama o deepseek.")
    model: Optional[str] = Field(None, description="Override manual del modelo.")
    temperature: Optional[float] = Field(None, description="Inclusión de creatividad del modelo si se quiere cambiar dinámicamente.")
    max_tokens: Optional[int] = Field(None, description="Máximo número de tokens a retornar.")


class ChatResponse(BaseModel):
    session_id: str
    user_message: str
    assistant_response: str
    model_used: str
    profile_used: str
    usage: Dict[str, int]
    prompt_context_size: int
    fallback_activated: bool = False
    original_error: Optional[str] = None


class SwitchModelRequest(BaseModel):
    provider: str = Field(..., description="Nombre del proveedor a conmutar ('deepseek' u 'ollama')")
    model: str = Field(..., description="Id del modelo de IA a activar (ej: qwen3:8b, deepseek-chat)")


class ToolExecutionRequest(BaseModel):
    tool_name: str = Field(..., description="Nombre exacto de la herramienta del sistema a disparar.")
    arguments: Dict[str, Any] = Field(default_factory=dict, description="Argumentos adaptados requeridos por la herramienta.")


# ==============================================================================
# ENDPOINTS
# ==============================================================================

@app.get("/", tags=["Diagnóstico"])
async def read_root():
    return {
        "status": "online",
        "app": "Zero Local Assistant Base",
        "doc_url": "/docs"
    }


@app.get("/status", tags=["Diagnóstico"])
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
        "system_telemetry": sys_res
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
            "fallback": f"{settings.fallback_provider} ({settings.fallback_model})"
        },
        "available_local_ollama_models": ollama_models
    }


@app.get("/health", tags=["Salud Híbrida"])
async def get_health():
    sqlite_status = "ERROR"
    try:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            cursor.fetchone()
            sqlite_status = "OK"
    except Exception as e:
        sqlite_status = f"ERROR: {str(e)}"

    deepseek_status = "ERROR"
    if settings.deepseek_api_key == "tu_api_key_aqui" or not settings.deepseek_api_key:
        deepseek_status = "ERROR: Clave de API no configurada en .env"
    else:
        deepseek_status = "OK (Key Detectada)"

    ollama_status = "ERROR"
    try:
        ollama_alive = await model_router.ollama.is_available()
        ollama_status = "OK (Servidor activo)" if ollama_alive else "ERROR (Servidor apagado)"
    except Exception as e:
        ollama_status = f"ERROR: {str(e)}"

    return {
        "asistente": "ZERO",
        "health": {
            "sqlite": sqlite_status,
            "deepseek_api": deepseek_status,
            "ollama_local": ollama_status
        }
    }


@app.post("/switch-model", tags=["Ruteador & Multimodelo"])
async def switch_model_endpoint(payload: SwitchModelRequest):
    provider = payload.provider.strip().lower()
    model = payload.model.strip()

    if provider not in ["deepseek", "ollama"]:
        raise HTTPException(
            status_code=400,
            detail=f"Proveedor inválido: '{provider}'. Los únicos soportados son 'deepseek' u 'ollama'."
        )

    if not model:
        raise HTTPException(status_code=400, detail="El nombre del modelo de lenguaje es un campo requerido.")

    model_router.switch_model(provider, model)

    print(f"\n🔄 [SISTEMA ZERO] Conmutando dinámicamente a PROVEEDOR: {provider.upper()} | MODELO: {model}")

    return {
        "success": True,
        "message": "Frontera de lenguaje modificada con éxito.",
        "active_provider": model_router.active_provider,
        "active_model": model_router.active_model
    }


def detect_tool_shortcut(message: str):
    msg = message.lower()

    if "calculadora" in msg:
        return {
            "action": "open_calculator",
            "arguments": {}
        }

    if "explorador" in msg:
        return {
            "action": "open_local_app",
            "arguments": {
                "app_name": "explorer"
            }
        }

    if "google" in msg:
        return {
            "action": "open_url",
            "arguments": {
                "url": "https://google.com"
            }
        }

    if (
        "información del sistema" in msg
        or "estado del sistema" in msg
        or "sistema" in msg
    ):
        return {
            "action": "get_system_status",
            "arguments": {}
        }

    return None

@app.post("/chat", response_model=ChatResponse, tags=["Asistente Core"])
async def chat_endpoint(payload: ChatRequest):
    """
    Endpoint principal del asistente.
    Maneja tres caminos mutuamente excluyentes:
    1. Tool Shortcut: acceso directo a herramientas (ej: !status)
    2. Tool Calling (Agent Mode): LLM genera JSON para invocar herramientas
    3. Chat Normal: conversación sin herramientas
    """
    user_msg = payload.message.strip()
    session_id = payload.session_id.strip() or "default"

    if not user_msg:
        raise HTTPException(status_code=400, detail="El mensaje del usuario no puede estar vacío.")

    # Guardar mensaje del usuario
    save_message(session_id=session_id, role="user", content=user_msg)
    messages_history = get_chat_history(session_id=session_id, limit=settings.context_limit)

    # =========================================================================
    # CAMINO 1: TOOL SHORTCUT (acceso directo a herramientas)
    # =========================================================================
    if payload.mode == "agent":
        tool_shortcut_result = _handle_tool_shortcut(user_msg)
        
        if tool_shortcut_result:
            shortcut_response = json.dumps(
                tool_shortcut_result["result"],
                ensure_ascii=False,
                indent=2
            )
            save_message(session_id=session_id, role="assistant", content=shortcut_response)
            
            return ChatResponse(
                session_id=session_id,
                user_message=user_msg,
                assistant_response=shortcut_response,
                model_used="tool-shortcut",
                profile_used="agent",
                usage={},
                prompt_context_size=len(messages_history),
                fallback_activated=False,
                original_error=None
            )

    # =========================================================================
    # CAMINO 2 & 3: CHAT NORMAL O AGENT MODE (con LLM)
    # =========================================================================
    
    # Seleccionar system prompt según modo
    system_prompt = _build_agent_prompt() if payload.mode == "agent" else _build_chat_prompt()
    full_messages_payload = [system_prompt] + messages_history

    # Generar respuesta inicial del LLM
    response_data = await model_router.generate_response(
        messages=full_messages_payload,
        mode=payload.mode,
        provider=payload.provider,
        model=payload.model,
        temperature=payload.temperature,
        max_tokens=payload.max_tokens
    )

    if not response_data.get("success"):
        error_msg = response_data.get("error", "Fallo total de respuesta del lenguaje.")
        raise HTTPException(status_code=502, detail=f"Fallo del servicio Zero: {error_msg}")

    assistant_reply = response_data["content"]
    model_resolved = response_data["model"]
    usage_info = response_data["usage"]
    fallback_activated = response_data.get("fallback_activated", False)
    original_error = response_data.get("original_error", None)
    profile_used = response_data.get("profile", "chat")

    # =========================================================================
    # CAMINO 2: AGENT MODE - PROCESAR TOOL CALL SI EXISTE
    # =========================================================================
    if payload.mode == "agent":
        agent_result = await _process_agent_response(
            assistant_reply=assistant_reply,
            messages_history=messages_history,
            full_messages_payload=full_messages_payload,
            session_id=session_id,
            payload=payload
        )

        if agent_result:
            # Había tool call: usar respuesta procesada
            assistant_reply = agent_result["assistant_reply"]
            model_resolved = agent_result["model_resolved"]
            usage_info = agent_result["usage_info"]
            fallback_activated = agent_result["fallback_activated"]
            original_error = agent_result["original_error"]
            profile_used = agent_result["profile_used"]

    # =========================================================================
    # GUARDAR Y RETORNAR
    # =========================================================================
    save_message(session_id=session_id, role="assistant", content=assistant_reply)

    return ChatResponse(
        session_id=session_id,
        user_message=user_msg,
        assistant_response=assistant_reply,
        model_used=model_resolved,
        profile_used=profile_used,
        usage=usage_info,
        prompt_context_size=len(messages_history),
        fallback_activated=fallback_activated,
        original_error=original_error
    )


@app.get("/history/{session_id}", tags=["Memoria"])
async def get_history_endpoint(session_id: str = Path(..., description="ID de la sesión de chat a recuperar")):
    history = get_chat_history(session_id=session_id, limit=100)
    return {
        "session_id": session_id,
        "total_messages": len(history),
        "history": history
    }


@app.delete("/history/{session_id}", tags=["Memoria"])
async def clear_history_endpoint(session_id: str = Path(..., description="ID de la sesión de chat a vaciar")):
    was_cleared = clear_history(session_id=session_id)
    return {
        "session_id": session_id,
        "cleared": was_cleared,
        "message": f"La memoria de la sesión '{session_id}' ha sido vaciada." if was_cleared else f"No se encontraron mensajes para la sesión '{session_id}'."
    }


@app.get("/tools", tags=["Herramientas (Sustrato de Agentes)"])
async def list_available_tools():
    tools = tools_registry.list_tools()
    return {
        "total_tools": len(tools),
        "tools": tools,
        "agent_compatibility": {
            "tool_calling": True,
            "file_system_search": True,
            "windows_automation": True
        }
    }


@app.post("/tools/execute", tags=["Herramientas (Sustrato de Agentes)"])
async def execute_tool_endpoint(payload: ToolExecutionRequest):
    result = _execute_tool(payload.tool_name, payload.arguments)
    return result


if __name__ == "__main__":
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)