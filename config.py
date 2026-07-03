from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):

    # ==========================================================================
    # CONFIGURACIÓN GENERAL
    # ==========================================================================

    env: str = Field(default="development", validation_alias="ENV")
    host: str = Field(default="127.0.0.1", validation_alias="HOST")
    port: int = Field(default=8000, validation_alias="PORT")

    default_profile: str = Field(default="chat", validation_alias="DEFAULT_PROFILE")

    # ==========================================================================
    # PERFIL CHAT
    # ==========================================================================

    chat_provider: str = Field(default="ollama", validation_alias="CHAT_PROVIDER")
    chat_model: str = Field(default="qwen3:1.7b", validation_alias="CHAT_MODEL")
    chat_max_tokens: int = Field(default=512, validation_alias="CHAT_MAX_TOKENS")
    chat_temperature: float = Field(default=0.6, validation_alias="CHAT_TEMPERATURE")

    # ==========================================================================
    # PERFIL CODE
    # ==========================================================================

    code_provider: str = Field(default="ollama", validation_alias="CODE_PROVIDER")
    code_model: str = Field(default="qwen3:4b", validation_alias="CODE_MODEL")
    code_max_tokens: int = Field(default=2048, validation_alias="CODE_MAX_TOKENS")
    code_temperature: float = Field(default=0.2, validation_alias="CODE_TEMPERATURE")

    # ==========================================================================
    # PERFIL REASONING
    # ==========================================================================

    reasoning_provider: str = Field(default="deepseek", validation_alias="REASONING_PROVIDER")
    reasoning_model: str = Field(default="deepseek-chat", validation_alias="REASONING_MODEL")
    reasoning_max_tokens: int = Field(default=4096, validation_alias="REASONING_MAX_TOKENS")
    reasoning_temperature: float = Field(default=0.4, validation_alias="REASONING_TEMPERATURE")

    # ==========================================================================
    # PERFIL AGENT
    # ==========================================================================

    agent_provider: str = Field(default="ollama", validation_alias="AGENT_PROVIDER")
    agent_model: str = Field(default="qwen3:1.7b", validation_alias="AGENT_MODEL")
    agent_max_tokens: int = Field(default=256, validation_alias="AGENT_MAX_TOKENS")
    agent_temperature: float = Field(default=0.1, validation_alias="AGENT_TEMPERATURE")

    # ==========================================================================
    # PERFIL CREATIVE
    # ==========================================================================

    creative_provider: str = Field(default="ollama", validation_alias="CREATIVE_PROVIDER")
    creative_model: str = Field(default="qwen3:4b", validation_alias="CREATIVE_MODEL")
    creative_max_tokens: int = Field(default=2048, validation_alias="CREATIVE_MAX_TOKENS")
    creative_temperature: float = Field(default=0.9, validation_alias="CREATIVE_TEMPERATURE")

    # ==========================================================================
    # COMPATIBILIDAD LEGACY
    # ==========================================================================

    model_provider: str = Field(default="ollama", validation_alias="MODEL_PROVIDER")
    model_name: str = Field(default="qwen3:1.7b", validation_alias="MODEL_NAME")

    primary_provider: str = Field(default="deepseek", validation_alias="PRIMARY_PROVIDER")
    primary_model: str = Field(default="deepseek-chat", validation_alias="PRIMARY_MODEL")

    fallback_provider: str = Field(default="ollama", validation_alias="FALLBACK_PROVIDER")
    fallback_model: str = Field(default="qwen3:1.7b", validation_alias="FALLBACK_MODEL")

    # ==========================================================================
    # DEEPSEEK
    # ==========================================================================

    deepseek_api_key: str = Field(
        default="tu_api_key_aqui",
        validation_alias="DEEPSEEK_API_KEY"
    )

    deepseek_model: str = Field(
        default="deepseek-chat",
        validation_alias="DEEPSEEK_MODEL"
    )

    # ==========================================================================
    # OLLAMA
    # ==========================================================================

    ollama_base_url: str = Field(
        default="http://localhost:11434",
        validation_alias="OLLAMA_BASE_URL"
    )

    # ==========================================================================
    # GENERACIÓN
    # ==========================================================================

    max_tokens: int = Field(default=512, validation_alias="MAX_TOKENS")
    temperature: float = Field(default=0.6, validation_alias="TEMPERATURE")

    # ==========================================================================
    # MEMORIA
    # ==========================================================================

    database_path: str = Field(
        default="sqlite:///zero_memory.db",
        validation_alias="DATABASE_PATH"
    )

    context_limit: int = Field(
        default=15,
        validation_alias="CONTEXT_LIMIT"
    )

    # ==========================================================================
    # CONFIG Pydantic
    # ==========================================================================

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    # ==========================================================================
    # HELPERS
    # ==========================================================================

    @property
    def clean_db_path(self) -> str:
        db_url = self.database_path

        if db_url.startswith("sqlite:///"):
            return db_url.replace("sqlite:///", "")

        return db_url

    def get_profile(self, profile_name: str):
        profile_name = (profile_name or self.default_profile).lower()

        profiles = {
            "chat": {
                "provider": self.chat_provider,
                "model": self.chat_model,
                "max_tokens": self.chat_max_tokens,
                "temperature": self.chat_temperature,
            },
            "code": {
                "provider": self.code_provider,
                "model": self.code_model,
                "max_tokens": self.code_max_tokens,
                "temperature": self.code_temperature,
            },
            "reasoning": {
                "provider": self.reasoning_provider,
                "model": self.reasoning_model,
                "max_tokens": self.reasoning_max_tokens,
                "temperature": self.reasoning_temperature,
            },
            "agent": {
                "provider": self.agent_provider,
                "model": self.agent_model,
                "max_tokens": self.agent_max_tokens,
                "temperature": self.agent_temperature,
            },
            "creative": {
                "provider": self.creative_provider,
                "model": self.creative_model,
                "max_tokens": self.creative_max_tokens,
                "temperature": self.creative_temperature,
            },
        }

        return profiles.get(
            profile_name,
            profiles[self.default_profile]
        )


settings = Settings()


def diagnostic():
    print("=== ZERO CONFIG DIAGNOSTIC ===")
    print(f"Entorno: {settings.env}")
    print(f"Host: {settings.host}:{settings.port}")
    print(f"Perfil por defecto: {settings.default_profile}")
    print(f"DB: {settings.clean_db_path}")
    print("==============================")


if __name__ == "__main__":
    print(Settings.model_fields.keys())
    diagnostic()