import httpx
from typing import List, Dict, Any, Optional
from config import settings


def _normalize_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Convierte mensajes estilo OpenAI (content como lista con image_url) al formato
    nativo de Ollama: texto plano + array `images` con base64 puro.
    """
    normalized: List[Dict[str, Any]] = []
    for message in messages:
        role = message.get("role", "user")
        content = message.get("content", "")
        images = list(message.get("images") or [])

        if isinstance(content, list):
            texts: List[str] = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "text":
                    texts.append(part.get("text", ""))
                elif part.get("type") == "image_url":
                    url = (part.get("image_url") or {}).get("url", "")
                    data = url.split("data:image/", 1)[-1] if "data:image/" in url else url
                    data = data.split(",", 1)[-1] if "," in data else data
                    if data:
                        images.append(data)
            content = "\n".join(texts)

        item: Dict[str, Any] = {"role": role, "content": content}
        if images:
            item["images"] = images
        normalized.append(item)
    return normalized


class OllamaProvider:
    """
    Proveedor encapsulado para interactuar con la API de Ollama Local.
    """
    def __init__(self):
        base_url = (
            settings.ollama_base_url
            if hasattr(settings, "ollama_base_url")
            else "http://localhost:11434"
        )
        # En Windows, "localhost" puede resolver a ::1 y llegar a otra instancia de
        # Ollama (sin los modelos descargados). Forzamos IPv4 explícita.
        self.base_url = base_url.replace("//localhost", "//127.0.0.1").rstrip("/")
        self.timeout = httpx.Timeout(90.0, connect=2.0)

    async def generate_response(
        self, 
        model: str,
        messages: List[Dict[str, str]], 
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        json_output: bool | Dict[str, Any] = False,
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
            "messages": _normalize_messages(messages),
            "options": options,
            "stream": False
        }

        if json_output:
            cargo["format"] = "json" if json_output is True else json_output
        if model.startswith("qwen3:"):
            cargo["think"] = False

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
                content = data.get("message", {}).get("content") or ""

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
                "error": "Timeout excedido al esperar respuesta de Ollama local (90 segundos).",
                "details": "TimeoutException"
            }
        except Exception as e:
            return {
                "success": False,
                "error": f"No se pudo conectar a Ollama local en {self.base_url}. Asegúrate de que Ollama esté encendido y ejecutándose.",
                "details": str(e)
            }

    async def generate_vision(
        self,
        model: str,
        image_b64: str,
        prompt: str,
        max_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Describe una imagen usando un modelo de visión de Ollama (/api/chat).
        `image_b64` es el JPEG codificado en base64 puro (sin prefijo data:).
        """
        url = f"{self.base_url}/api/chat"
        num_predict = max_tokens or getattr(settings, "vision_max_tokens", 768)

        # Quita el prefijo data:image/...;base64, por si llega con él.
        data = image_b64
        if "base64," in data:
            data = data.split("base64,", 1)[-1]

        cargo = {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": prompt,
                    "images": [data],
                }
            ],
            "options": {"num_predict": num_predict},
            "stream": False,
        }

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(url, json=cargo, timeout=self.timeout)
                if response.status_code == 404:
                    return {
                        "success": False,
                        "error": (
                            f"Modelo de visión '{model}' no encontrado en Ollama. "
                            f"Descárgalo con: ollama pull {model}"
                        ),
                    }
                response.raise_for_status()
                data_resp = response.json()
                assistant_msg = data_resp.get("message", {})
                content = (
                    assistant_msg.get("content")
                    or assistant_msg.get("thinking")
                    or ""
                )
                return {
                    "success": True,
                    "content": content,
                    "model": data_resp.get("model", model),
                    "usage": {
                        "prompt_tokens": data_resp.get("prompt_eval_count", 0),
                        "completion_tokens": data_resp.get("eval_count", 0),
                        "total_tokens": data_resp.get("prompt_eval_count", 0)
                        + data_resp.get("eval_count", 0),
                    },
                }
        except httpx.TimeoutException:
            return {
                "success": False,
                "error": "Timeout excedido al describir la imagen con Ollama.",
                "details": "TimeoutException",
            }
        except Exception as exc:
            return {
                "success": False,
                "error": (
                    f"No se pudo usar el modelo de visión '{model}' en "
                    f"{self.base_url}. Asegúrate de que Ollama esté encendido."
                ),
                "details": str(exc),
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
