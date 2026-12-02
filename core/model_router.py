import os
import time
import datetime
from typing import List, Dict, Any, Optional

from config import settings
from core.providers.deepseek_provider import DeepSeekProvider
from core.providers.ollama_provider import OllamaProvider


class ModelRouter:
    """
    Router inteligente de selección y fallback de LLM.
    Coordina la redirección hacia DeepSeek u Ollama local en base a configuración
    y habilita conmutación instantánea mediante fallback automático.
    """

    def __init__(self):
        self.deepseek = DeepSeekProvider()
        self.ollama = OllamaProvider()

        # Proveedor y modelo activos por defecto
        self._active_provider = getattr(settings, "model_provider", "ollama")
        self._active_model = getattr(settings, "model_name", "qwen3:1.7b")

        # Logs
        self.log_dir = "logs"
        self.log_file = os.path.join(self.log_dir, "zero_system.log")
        self._ensure_log_setup()

    def _ensure_log_setup(self):
        """Garantiza la existencia del directorio de logs."""
        try:
            os.makedirs(self.log_dir, exist_ok=True)
        except Exception:
            pass

    def log_interaction(
        self,
        provider: str,
        model: str,
        duration: float,
        success: bool,
        usage: Optional[Dict[str, int]] = None,
        error: Optional[str] = None
    ):
        """
        Registra cada llamada y fallback en un archivo de texto simple.
        """
        try:
            from core.app_settings import activity_log_enabled

            if not activity_log_enabled():
                return
        except Exception:
            pass
        self._ensure_log_setup()
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        tokens_str = "N/A"
        if usage:
            tokens_str = (
                f"Prompt: {usage.get('prompt_tokens', 0)} | "
                f"Comp: {usage.get('completion_tokens', 0)} | "
                f"Total: {usage.get('total_tokens', 0)}"
            )

        status = "ÉXITO" if success else "FALLO"
        log_line = (
            f"[{timestamp}] [{status}] Proveedor: {provider} | Modelo: {model} | "
            f"Duración: {duration:.3f}s | Tokens: {tokens_str}"
        )

        if error:
            log_line += f" | Error: {error}"

        log_line += "\n"

        try:
            if os.path.exists(self.log_file) and os.path.getsize(self.log_file) > 5 * 1024 * 1024:
                backup_file = self.log_file + ".bak"
                try:
                    if os.path.exists(backup_file):
                        os.remove(backup_file)
                except Exception:
                    pass
                os.rename(self.log_file, backup_file)

            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(log_line)
        except Exception as e:
            print(f"Error escribiendo en logs: {e}")

    @property
    def active_provider(self) -> str:
        return self._active_provider

    @property
    def active_model(self) -> str:
        return self._active_model

    def switch_model(self, provider: str, model: str):
        """Permite conmutar dinámicamente de proveedor y modelo principal."""
        self._active_provider = provider.strip().lower()
        self._active_model = "deepseek-flash" if self._active_provider == "deepseek" else model.strip()

    def _detect_mode(self, messages: List[Dict[str, str]]) -> str:
        """
        Detección simple del perfil más adecuado en base al último mensaje.
        Más adelante puede reemplazarse por un clasificador más sofisticado.
        """
        if not messages:
            return settings.default_profile

        last_text = str(messages[-1].get("content") or "").lower()

        code_keywords = [
            "python", "javascript", "typescript", "fastapi",
            "sql", "codigo", "código", "bug", "error",
            "api", "funcion", "function", "clase",
            "script", "json", "regex", "programa",
            "proyecto", "archivo", "debug", "refactor"
        ]

        reasoning_keywords = [
            "analiza", "comparar", "explica",
            "arquitectura", "diseña",
            "resuelve", "razona",
            "estrategia", "planifica"
        ]

        creative_keywords = [
            "escribe una historia",
            "slogan",
            "nombre",
            "poema",
            "copy",
            "descripcion creativa"
        ]

        if any(k in last_text for k in creative_keywords):
            return "creative"

        if any(k in last_text for k in reasoning_keywords):
            return "reasoning"

        if any(k in last_text for k in code_keywords):
            return "code"

        return "chat"

    async def _call_provider(
        self,
        provider: str,
        model: str,
        messages: List[Dict[str, str]],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        json_output: bool | Dict[str, Any] = False,
    ) -> Dict[str, Any]:
        """Hace la llamada delegando en el cliente de bajo nivel correspondiente."""
        provider = (provider or "").strip().lower()

        if provider == "deepseek":
            return await self.deepseek.generate_response(
                model, [message for message in messages if not message.get("local_only")],
                temperature, max_tokens, tools=tools, json_output=json_output
            )

        if provider == "ollama":
            return await self.ollama.generate_response(model, messages, temperature, max_tokens, json_output=json_output)

        return {
            "success": False,
            "error": f"Proveedor de LLM desconocido o no implementado: '{provider}'."
        }

    async def generate_response(
        self,
        messages: List[Dict[str, str]],
        mode: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        json_output: bool | Dict[str, Any] = False,
    ) -> Dict[str, Any]:
        """
        Punto de entrada unificado de alto nivel.
        Selecciona perfil, llama al proveedor y ejecuta fallback si corresponde.
        """
        start_time = time.time()

        profile_name = (mode or self._detect_mode(messages) or settings.default_profile).lower()
        profile = settings.get_profile(profile_name)

        has_image = any(
            isinstance(message.get("content"), list)
            and any(part.get("type") == "image_url" for part in message["content"])
            for message in messages
        )
        default_provider = (settings.vision_provider if has_image else profile["provider"]).strip().lower()
        default_model = settings.vision_model if has_image else profile["model"]
        provider_to_use = (provider or default_provider).strip().lower()
        if provider_to_use == "deepseek":
            model_to_use = "deepseek-flash"
        elif model:
            model_to_use = model.strip()
        elif provider_to_use == default_provider:
            model_to_use = default_model.strip()
        else:
            model_to_use = "qwen3-vl:2b-instruct" if has_image else "qwen3:1.7b"

        temperature = temperature if temperature is not None else profile["temperature"]
        max_tokens = max_tokens if max_tokens is not None else profile["max_tokens"]
        fallback_provider = settings.fallback_provider.strip().lower()
        fallback_model = "deepseek-flash"
        use_fallback_logic = (
            provider_to_use == "ollama"
            and fallback_provider == "deepseek"
            and self.deepseek.is_configured
            and (not has_image or settings.cloud_screen_fallback)
        )
        # Camino inverso: si la nube falla (sin red, 429, 5xx) se responde con
        # Ollama. Las capturas nunca salen del equipo, asi que no aplica a imagenes.
        local_fallback_model = (settings.ollama_model or "qwen3:1.7b").strip()
        use_local_fallback = (
            provider_to_use == "deepseek"
            and not has_image
            and local_fallback_model != model_to_use
        )

        # Primera llamada
        result = await self._call_provider(
            provider_to_use,
            model_to_use,
            messages,
            temperature,
            max_tokens,
            tools=tools,
            json_output=json_output,
        )
        duration = time.time() - start_time

        if not result.get("success"):
            # Registro del fallo inicial
            self.log_interaction(
                provider=provider_to_use,
                model=model_to_use,
                duration=duration,
                success=False,
                error=result.get("error", "Error desconocido")
            )

            # Fallback automatico: nube<->local según quién falló
            if use_fallback_logic or use_local_fallback:
                fallback_reason = result.get("error", "Error imprevisto")
                target_provider = (
                    str(fallback_provider).strip().lower()
                    if use_fallback_logic
                    else "ollama"
                )
                target_model = (
                    str(fallback_model).strip()
                    if use_fallback_logic
                    else local_fallback_model
                )

                start_fallback_time = time.time()
                fallback_result = await self._call_provider(
                    target_provider,
                    target_model,
                    messages,
                    temperature,
                    max_tokens,
                    tools=tools,
                    json_output=json_output,
                )
                fallback_duration = time.time() - start_fallback_time

                if fallback_result.get("success"):
                    fallback_result["fallback_activated"] = True
                    fallback_result["original_error"] = fallback_reason
                    fallback_result["profile"] = profile_name

                    self.log_interaction(
                        provider=target_provider,
                        model=target_model,
                        duration=fallback_duration,
                        success=True,
                        usage=fallback_result.get("usage")
                    )
                    return fallback_result

                # Falló también el fallback
                self.log_interaction(
                    provider=target_provider,
                    model=target_model,
                    duration=fallback_duration,
                    success=False,
                    error=f"Fallo también en fallback: {fallback_result.get('error')}"
                )

                fallback_result["profile"] = profile_name
                fallback_result["fallback_activated"] = False
                fallback_result["original_error"] = fallback_reason
                return fallback_result

            # Sin fallback o no aplicó
            result["profile"] = profile_name
            return result

        # Éxito normal
        self.log_interaction(
            provider=provider_to_use,
            model=model_to_use,
            duration=duration,
            success=True,
            usage=result.get("usage")
        )

        result["profile"] = profile_name
        result.setdefault("fallback_activated", False)
        result.setdefault("original_error", None)
        return result

    async def describe_image(self, image_b64: str, prompt: str) -> Dict[str, Any]:
        """
        Describe una captura usando el proveedor/modelo de visión configurado.
        Devuelve la misma estructura unificada que generate_response.
        """
        messages = [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
            ],
        }]
        return await self.generate_response(
            messages, mode="agent", temperature=0.1, max_tokens=settings.vision_max_tokens,
        )


# Instancia global del router accesible por toda la aplicación Zero
model_router = ModelRouter()
