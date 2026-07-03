import json
import unicodedata
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from config import settings
from core.model_router import model_router
from memory.db import build_memory_context, get_chat_history, record_tool_event, save_message
from schemas import ChatRequest, ChatResponse
from tools.registry import tools_registry


def extract_tool_call(text: str) -> Optional[Dict[str, Any]]:
    """
    Extrae una llamada a herramienta en formato JSON.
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

    if not isinstance(payload, dict) or "action" not in payload:
        return None

    if "arguments" not in payload or not isinstance(payload["arguments"], dict):
        payload["arguments"] = {}

    return payload


def build_agent_prompt() -> Dict[str, str]:
    tools_list = tools_registry.list_tools()

    return {
        "role": "system",
        "content": f"""Eres Zero en modo agente.

Dispones de estas herramientas:

{json.dumps(tools_list, ensure_ascii=False, indent=2)}

Si una peticion requiere una herramienta:

Responde EXCLUSIVAMENTE JSON.

Formato:

{{
    "action": "nombre_tool",
    "arguments": {{}}
}}

No uses markdown.
No uses texto adicional.

Si NO necesitas herramienta:
responde normalmente.""",
    }


def build_chat_prompt() -> Dict[str, str]:
    return {
        "role": "system",
        "content": "Eres Zero, un asistente local util, directo y claro.",
    }


def execute_tool(
    tool_name: str,
    tool_arguments: Dict[str, Any],
    session_id: Optional[str] = None,
) -> Dict[str, Any]:
    result = tools_registry.execute(tool_name, tool_arguments)
    record_tool_event(
        tool_name=tool_name,
        arguments=tool_arguments,
        success=bool(result.get("success")),
        session_id=session_id,
        result=result.get("result"),
        error=result.get("error"),
    )

    if not result.get("success"):
        raise HTTPException(
            status_code=400,
            detail=f"Error ejecutando la herramienta '{tool_name}': {result.get('error')}",
        )

    return result


def normalize_shortcut_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text.lower())
    return "".join(char for char in normalized if not unicodedata.combining(char))


def detect_tool_shortcut(message: str) -> Optional[Dict[str, Any]]:
    msg = normalize_shortcut_text(message)

    if "calculadora" in msg:
        return {
            "action": "open_local_app",
            "arguments": {"app_name": "calc"},
        }

    if "explorador" in msg:
        return {
            "action": "open_local_app",
            "arguments": {"app_name": "explorer"},
        }

    if "google" in msg:
        return {
            "action": "open_url",
            "arguments": {"url": "https://google.com"},
        }

    if (
        "informacion del sistema" in msg
        or "estado del sistema" in msg
        or "sistema" in msg
    ):
        return {
            "action": "get_system_status",
            "arguments": {},
        }

    return None


def handle_tool_shortcut(user_msg: str, session_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    shortcut = detect_tool_shortcut(user_msg)

    if not shortcut:
        return None

    return execute_tool(shortcut["action"], shortcut["arguments"], session_id=session_id)


async def resolve_agent_tool_call(
    assistant_reply: str,
    full_messages_payload: List[Dict[str, Any]],
    payload: ChatRequest,
) -> Optional[Dict[str, Any]]:
    tool_call = extract_tool_call(assistant_reply)

    if not tool_call:
        return None

    tool_name = tool_call["action"]
    tool_arguments = tool_call.get("arguments", {})
    session_id = payload.session_id.strip() or "default"
    tool_result = execute_tool(tool_name, tool_arguments, session_id=session_id)

    print("\n=== TOOL RESULT ===")
    print(tool_result)
    print("===================\n")

    tool_messages = full_messages_payload + [
        {"role": "assistant", "content": assistant_reply},
        {"role": "tool", "content": json.dumps(tool_result, ensure_ascii=False)},
    ]

    final_response = await model_router.generate_response(
        messages=tool_messages,
        mode=payload.mode,
        provider=payload.provider,
        model=payload.model,
        temperature=payload.temperature,
        max_tokens=payload.max_tokens,
    )

    if not final_response.get("success"):
        raise HTTPException(
            status_code=502,
            detail=f"Fallo del servicio Zero: {final_response.get('error')}",
        )

    return {
        "assistant_reply": final_response["content"],
        "model_resolved": final_response["model"],
        "usage_info": final_response["usage"],
        "fallback_activated": final_response.get("fallback_activated", False),
        "original_error": final_response.get("original_error", None),
        "profile_used": final_response.get("profile", "agent"),
    }


async def handle_chat(payload: ChatRequest) -> ChatResponse:
    user_msg = payload.message.strip()
    session_id = payload.session_id.strip() or "default"

    if not user_msg:
        raise HTTPException(status_code=400, detail="El mensaje del usuario no puede estar vacio.")

    save_message(session_id=session_id, role="user", content=user_msg)
    messages_history = get_chat_history(session_id=session_id, limit=settings.context_limit)

    if payload.mode == "agent":
        tool_shortcut_result = handle_tool_shortcut(user_msg, session_id=session_id)

        if tool_shortcut_result:
            shortcut_response = json.dumps(
                tool_shortcut_result["result"],
                ensure_ascii=False,
                indent=2,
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
                original_error=None,
            )

    system_prompt = build_agent_prompt() if payload.mode == "agent" else build_chat_prompt()
    memory_prompt = build_memory_context(session_id=session_id, query=user_msg)
    full_messages_payload = [system_prompt]

    if memory_prompt:
        full_messages_payload.append(memory_prompt)

    full_messages_payload.extend(messages_history)

    response_data = await model_router.generate_response(
        messages=full_messages_payload,
        mode=payload.mode,
        provider=payload.provider,
        model=payload.model,
        temperature=payload.temperature,
        max_tokens=payload.max_tokens,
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

    if payload.mode == "agent":
        agent_result = await resolve_agent_tool_call(
            assistant_reply=assistant_reply,
            full_messages_payload=full_messages_payload,
            payload=payload,
        )

        if agent_result:
            assistant_reply = agent_result["assistant_reply"]
            model_resolved = agent_result["model_resolved"]
            usage_info = agent_result["usage_info"]
            fallback_activated = agent_result["fallback_activated"]
            original_error = agent_result["original_error"]
            profile_used = agent_result["profile_used"]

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
        original_error=original_error,
    )
