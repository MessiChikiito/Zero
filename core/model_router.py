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
        self._active_model = model.strip()

    def _detect_mode(self, messages: List[Dict[str, str]]) -> str:
        """
        Detección simple del perfil más adecuado en base al último mensaje.
        Más adelante puede reemplazarse por un clasificador más sofisticado.
        """
        if not messages:
            return settings.default_profile

        last_text = messages[-1].get("content", "").lower()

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
        max_tokens: Optional[int] = None
    ) -> Dict[str, Any]:
        """Hace la llamada delegando en el cliente de bajo nivel correspondiente."""
        provider = (provider or "").strip().lower()

        if provider == "deepseek":
            return await self.deepseek.generate_response(model, messages, temperature, max_tokens)

        if provider == "ollama":
            return await self.ollama.generate_response(model, messages, temperature, max_tokens)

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
        model: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Punto de entrada unificado de alto nivel.
        Selecciona perfil, llama al proveedor y ejecuta fallback si corresponde.
        """
        start_time = time.time()

        profile_name = (mode or self._detect_mode(messages) or settings.default_profile).lower()
        profile = settings.get_profile(profile_name)

        provider_to_use = (provider or profile["provider"]).strip().lower()
        model_to_use = (model or profile["model"]).strip()

        temperature = temperature if temperature is not None else profile["temperature"]
        max_tokens = max_tokens if max_tokens is not None else profile["max_tokens"]

        print(f"[ZERO] Perfil: {profile_name}")
        print(f"[ZERO] Provider: {provider_to_use}")
        print(f"[ZERO] Model: {model_to_use}")

        # Solo activamos fallback automático cuando el flujo base coincide con el primario configurado.
        primary_provider = getattr(settings, "primary_provider", None)
        primary_model = getattr(settings, "primary_model", None)
        fallback_provider = getattr(settings, "fallback_provider", None)
        fallback_model = getattr(settings, "fallback_model", None)

        use_fallback_logic = (
            primary_provider is not None
            and fallback_provider is not None
            and provider_to_use == str(primary_provider).strip().lower()
            and model_to_use == str(primary_model).strip()
        )

        # Primera llamada
        result = await self._call_provider(
            provider_to_use,
            model_to_use,
            messages,
            temperature,
            max_tokens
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

            # Fallback automático
            if use_fallback_logic:
                fallback_reason = result.get("error", "Error imprevisto")

                print(
                    f"\n⚠️ [SISTEMA ZERO] Falló proveedor primario ({provider_to_use}). "
                    f"Activando respaldo en {fallback_provider}..."
                )

                start_fallback_time = time.time()
                fallback_result = await self._call_provider(
                    str(fallback_provider).strip().lower(),
                    str(fallback_model).strip(),
                    messages,
                    temperature,
                    max_tokens
                )
                fallback_duration = time.time() - start_fallback_time

                if fallback_result.get("success"):
                    fallback_result["fallback_activated"] = True
                    fallback_result["original_error"] = fallback_reason
                    fallback_result["profile"] = profile_name

                    self.log_interaction(
                        provider=str(fallback_provider).strip().lower(),
                        model=str(fallback_model).strip(),
                        duration=fallback_duration,
                        success=True,
                        usage=fallback_result.get("usage")
                    )
                    return fallback_result

                # Falló también el fallback
                self.log_interaction(
                    provider=str(fallback_provider).strip().lower(),
                    model=str(fallback_model).strip(),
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


# Instancia global del router accesible por toda la aplicación Zero
model_router = ModelRouter()