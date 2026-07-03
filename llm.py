from typing import List, Dict, Any, Optional
from core.model_router import model_router

class DynamicMultiModelClient:
    """
    Cliente LLM dinámico compatible hacia atrás.
    Delega de forma transparente la inferencia al ModelRouter central de Zero
    habilitando redirección inteligente a DeepSeek, Ollama local y fallback automático.
    """
    async def generate_response(
        self, 
        messages: List[Dict[str, str]], 
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Envía los mensajes al ruteador de modelos y hereda la respuesta formateada.
        """
        return await model_router.generate_response(
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens
        )

# Instancia global compatible para mantener activa la arquitectura modular intacta
llm_client = DynamicMultiModelClient()
