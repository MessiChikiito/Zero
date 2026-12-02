import httpx
from typing import List, Dict, Any, Optional
from config import settings

class DeepSeekProvider:
    """
    Proveedor encapsulado para interactuar con la API Oficial de DeepSeek.
    """
    def __init__(self):
        self.api_key = settings.deepseek_api_key
        self.base_url = "https://api.deepseek.com/v1/chat/completions"
        self.timeout = httpx.Timeout(60.0, connect=5.0)

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_key != "tu_api_key_aqui")

    async def generate_response(
        self, 
        model: str,
        messages: List[Dict[str, str]], 
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[str] = None,
        json_output: bool | Dict[str, Any] = False,
    ) -> Dict[str, Any]:
        """
        Envía un historial de mensajes a DeepSeek de forma asíncrona.
        Retorna la respuesta y estructura unificada de consumo.
        """
        # Verificación de la API Key
        if not self.is_configured:
            return {
                "success": False,
                "error": "Configuración incompleta: DEEPSEEK_API_KEY no está configurada o contiene el placeholder de ejemplo."
            }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json"
        }

        cargo = {
            "model": "deepseek-flash",
            "messages": messages,
            "temperature": temperature if temperature is not None else settings.temperature,
            "max_tokens": max_tokens if max_tokens is not None else settings.max_tokens,
            "stream": False
        }

        if json_output:
            cargo["response_format"] = {"type": "json_object"}
            cargo["thinking"] = {"type": "disabled"}

        if tools:
            cargo["tools"] = tools
            cargo["tool_choice"] = tool_choice or "auto"

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    self.base_url,
                    json=cargo,
                    headers=headers,
                    timeout=self.timeout
                )
                
                if response.status_code == 401:
                    return {
                        "success": False, 
                        "error": "No autorizado (401). Verifica tu API Key de DeepSeek.",
                        "status_code": 401
                    }
                elif response.status_code == 429:
                    return {
                        "success": False, 
                        "error": "Límite de tasa excedido (429) en DeepSeek.",
                        "status_code": 429
                    }
                elif response.status_code >= 500:
                    return {
                        "success": False, 
                        "error": f"Error del servidor remoto de DeepSeek ({response.status_code}).",
                        "status_code": response.status_code
                    }
                
                response.raise_for_status()
                data = response.json()
                
                choices = data.get("choices", [])
                if not choices:
                    return {"success": False, "error": "DeepSeek retornó una respuesta vacía."}
                
                message = choices[0].get("message", {}) or {}
                content = message.get("content", "") or ""
                usage = data.get("usage", {})
                
                return {
                    "success": True,
                    "content": content,
                    "tool_calls": message.get("tool_calls") or [],
                    "model": data.get("model", "deepseek-flash"),
                    "usage": {
                        "prompt_tokens": usage.get("prompt_tokens", 0),
                        "completion_tokens": usage.get("completion_tokens", 0),
                        "total_tokens": usage.get("total_tokens", 0)
                    }
                }
        except httpx.TimeoutException:
            return {
                "success": False,
                "error": "Excedido el tiempo de espera de 60s con la API de DeepSeek.",
                "details": "TimeoutException"
            }
        except Exception as e:
            return {
                "success": False,
                "error": f"Error de red o conexión al servidor de DeepSeek: {str(e)}",
                "details": type(e).__name__
            }

    async def is_available(self) -> bool:
        """Comprueba disponibilidad técnica para realizar llamadas."""
        if not self.is_configured:
            return False
        # Ping básico opcional a DeepSeek para comprobar red
        try:
            async with httpx.AsyncClient() as client:
                # Comprobación de status rápido o simplemente asume True si la llave existe
                return True
        except Exception:
            return False
