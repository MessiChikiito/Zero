from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    task_id: str | None = Field(default=None, max_length=64)
    message: str = Field(..., description="El mensaje de texto continuo enviado por el usuario.")
    session_id: str = Field("default", description="Identificador unico para aislar los hilos de conversacion en SQLite.")
    mode: Optional[str] = Field(None, description="Perfil manual: chat, code, reasoning, agent, creative.")
    provider: Optional[str] = Field(None, description="Override manual del proveedor: ollama o deepseek.")
    model: Optional[str] = Field(None, description="Override manual del modelo.")
    temperature: Optional[float] = Field(None, description="Inclusion de creatividad del modelo si se quiere cambiar dinamicamente.")
    max_tokens: Optional[int] = Field(None, description="Maximo numero de tokens a retornar.")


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

    response_id: int | None = None
    task_status: Literal["verified", "unverified", "blocked", "stopped"] | None = None
    browser: str | None = None
    browser_fallback: str | None = None
    verified_links: list[str] = Field(default_factory=list)
    models_used: list[str] = Field(default_factory=list)


class TaskFeedbackRequest(BaseModel):
    rating: Literal["fulfilled", "partial", "failed"] | None = None
    note: str = Field(default="", max_length=1000)
    remember: bool = False


class SwitchModelRequest(BaseModel):
    provider: str = Field(..., description="Nombre del proveedor a conmutar ('deepseek' u 'ollama')")
    model: str = Field(..., description="Id del modelo de IA a activar (ej: qwen3:1.7b, deepseek-flash)")


class ToolExecutionRequest(BaseModel):
    tool_name: str = Field(..., description="Nombre exacto de la herramienta del sistema a disparar.")
    arguments: Dict[str, Any] = Field(default_factory=dict, description="Argumentos adaptados requeridos por la herramienta.")


class ControlExecutionRequest(BaseModel):
    tool_name: str = Field(..., description="Herramienta de control permitida.")
    arguments: Dict[str, Any] = Field(default_factory=dict)


class MemoryWriteRequest(BaseModel):
    content: str = Field(..., description="Contenido curado a recordar.")
    layer: str = Field("long", description="Capa de memoria: medium o long.")
    topic: str = Field("general", description="Tema del recuerdo.")
    importance: int = Field(3, ge=1, le=5, description="Importancia de 1 a 5.")
    session_id: Optional[str] = Field(None, description="Sesion de origen opcional.")


class MemorySearchRequest(BaseModel):
    query: str = Field("", description="Texto a buscar en la memoria.")
    layer: Optional[str] = Field(None, description="Filtrar por medium o long.")
    session_id: Optional[str] = Field(None, description="Filtrar por sesion de origen.")
    limit: int = Field(20, ge=1, le=100)


class SessionSummaryRequest(BaseModel):
    summary: str = Field(..., description="Resumen curado de la sesion.")


class RoutineWriteRequest(BaseModel):
    trigger: str = Field(..., description="Condicion o patron que activa la rutina.")
    action: str = Field(..., description="Accion que Zero debe ejecutar o recordar.")
    rationale: Optional[str] = Field(None, description="Por que existe esta rutina.")
    priority: int = Field(3, ge=1, le=5, description="Prioridad de 1 a 5.")
