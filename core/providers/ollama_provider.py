import httpx
from typing import List, Dict, Any, Optional
from config import settings

class OllamaProvider:
    """
    Proveedor encapsulado para interactuar con la API de Ollama Local.
    """
    def __init__(self):
        self.base_url = settings.ollama_base_url if hasattr(settings, "ollama_base_url") else "http://localhost:11434"
        self.timeout = None

    async def generate_response(
        self, 
        model: str,
        messages: List[Dict[str, str]], 
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Envía un historial de mensajes a Ollama local de forma asíncrona usando /api/chat.
        Soporta reintento amigable si el modelo no está cargado.
        """
        url = f"{self.base_url}/api/chat"
        
        # Mapeo de parámetros
        options = {}
        if temperature is not None:
            options["temperature"] = temperature
        elif hasattr(settings, "temperature"):
            options["temperature"] = settings.temperature
            
        if max_tokens is not None:
            options["num_predict"] = max_tokens
        elif hasattr(settings, "max_tokens"):
            options["num_predict"] = settings.max_tokens

        cargo = {
            "model": model,
            "messages": messages,
            "options": options,
            "stream": False
        }

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    url,
                    json=cargo,
                    timeout=self.timeout
                )
                
                if response.status_code == 404:
                    return {
                        "success": False,
                        "error": f"Modelo '{model}' no encontrado o no disponible en tu servidor local Ollama. ¿Ejecutaste 'ollama run {model}'?"
                    }
                
                response.raise_for_status()
                data = response.json()
                print("\n=== OLLAMA CHAT RESPONSE ===")
                print(data)
                print("============================\n")
                
                assistant_msg = data.get("message", {})
                content = (
                    assistant_msg.get("content")
                    or assistant_msg.get("thinking")
                    or ""
                )
                print(
                "content:",
                len(assistant_msg.get("content", "")),
                "thinking:",
                len(assistant_msg.get("thinking", ""))
)
                
                # Ollama usa prompt_eval_count (tokens de entrada) y eval_count (tokens generados)
                prompt_tokens = data.get("prompt_eval_count", 0)
                completion_tokens = data.get("eval_count", 0)
                
                return {
                    "success": True,
                    "content": content,
                    "model": data.get("model", model),
                    "usage": {
                        "prompt_tokens": prompt_tokens,
                        "completion_tokens": completion_tokens,
                        "total_tokens": prompt_tokens + completion_tokens
                    }
                }
        except httpx.TimeoutException:
            return {
                "success": False,
                "error": "Timeout excedido al esperar respuesta de Ollama local (30 segundos).",
                "details": "TimeoutException"
            }
        except Exception as e:
            return {
                "success": False,
                "error": f"No se pudo conectar a Ollama local en {self.base_url}. Asegúrate de que Ollama esté encendido y ejecutándose.",
                "details": str(e)
            }

    async def list_models(self) -> List[str]:
        """
        Consigue la lista de modelos locales listos en Ollama usando /api/tags
        """
        url = f"{self.base_url}/api/tags"
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(url, timeout=2.0)
                if response.status_code == 200:
                    data = response.json()
                    response.raise_for_status()
                    data = response.json()

                    print("\n=== OLLAMA RESPONSE ===")
                    print(data)
                    print("=======================\n")
                    models_list = data.get("models", [])
                    return [m.get("name") for m in models_list]
        except Exception:
            pass
        return []

    async def is_available(self) -> bool:
        """
        Verifica si el servidor de Ollama está levantado.
        """
        url = f"{self.base_url}/"
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(url, timeout=1.5)
                return response.status_code == 200
        except Exception:
            return False
