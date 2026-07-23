"""Application settings loaded strictly from environment (zero fallback secrets)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Fail-fast configuration loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="development")
    app_name: str = Field(default="VietLaw EdTech Enterprise API")
    app_version: str = Field(default="1.0.0")

    # Mandatory secrets & connection URIs — NO default fallbacks allowed.
    database_url: str = Field(..., min_length=12)
    redis_url: str = Field(..., min_length=8)
    jwt_secret_key: str = Field(..., min_length=32)

    jwt_algorithm: str = Field(default="HS256")
    access_token_expire_minutes: int = Field(default=30, ge=5, le=240)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=60)

    cors_allowed_origins: str = Field(default="http://localhost:5173")
    trusted_proxy_ips: str = Field(default="")

    rate_limit_auth_rpm: int = Field(default=20, ge=1, le=5000)
    rate_limit_search_rpm: int = Field(default=60, ge=1, le=10000)
    rate_limit_study_rpm: int = Field(default=30, ge=1, le=5000)
    max_upload_megabytes: int = Field(default=10, ge=1, le=50)

    embedding_dim: int = Field(default=384, ge=64, le=4096)
    embedding_api_url: str = Field(default="")
    embedding_api_key: str = Field(default="")
    embedding_model_name: str = Field(default="")

    # Pluggable Multi-Provider LLM Gateway (Optional — deterministic fallback when unset)
    llm_provider: str = Field(default="auto")
    llm_base_url: str = Field(default="")
    llm_api_key: str = Field(default="")
    llm_model_name: str = Field(default="")
    llm_fast_model_name: str = Field(default="")
    llm_timeout_seconds: float = Field(default=60.0, ge=2.0, le=300.0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)

    # Production Observability & Structured Logging (Wave 5)
    otel_enabled: bool = Field(default=False)
    otel_service_name: str = Field(default="vietlaw-edtech-api")
    otel_exporter_otlp_endpoint: str = Field(default="")
    log_format: str = Field(default="auto")
    log_level: str = Field(default="INFO")

    @field_validator("log_format")
    @classmethod
    def _validate_log_format(cls, value: str) -> str:
        cleaned = value.strip().lower() or "auto"
        if cleaned not in {"auto", "json", "text"}:
            raise ValueError("LOG_FORMAT must be one of: auto, json, text.")
        return cleaned

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        cleaned = value.strip().upper() or "INFO"
        if cleaned not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("LOG_LEVEL must be one of: DEBUG, INFO, WARNING, ERROR, CRITICAL.")
        return cleaned

    @field_validator("llm_provider")
    @classmethod
    def _validate_llm_provider(cls, value: str) -> str:
        cleaned = value.strip().lower() or "auto"
        allowed = {
            "auto",
            "openai",
            "gemini",
            "openrouter",
            "openai_compatible",
            "vllm",
            "llamacpp",
            "offline",
        }
        if cleaned not in allowed:
            raise ValueError(
                f"Unsupported LLM_PROVIDER '{value}'. Must be one of {sorted(allowed)}."
            )
        return cleaned

    @field_validator("database_url")
    @classmethod
    def _validate_postgres_asyncpg(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned.startswith("postgresql+asyncpg://"):
            raise ValueError("DATABASE_URL must use the postgresql+asyncpg:// driver.")
        return cleaned

    @field_validator("redis_url")
    @classmethod
    def _validate_redis_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not (cleaned.startswith("redis://") or cleaned.startswith("rediss://")):
            raise ValueError("REDIS_URL must start with redis:// or rediss://.")
        return cleaned

    @field_validator("jwt_secret_key")
    @classmethod
    def _reject_blank_secret(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 non-whitespace characters.")
        return cleaned

    @property
    def cors_origins_list(self) -> list[str]:
        return [item.strip() for item in self.cors_allowed_origins.split(",") if item.strip()]

    @property
    def trusted_proxy_set(self) -> set[str]:
        return {item.strip() for item in self.trusted_proxy_ips.split(",") if item.strip()}

    @property
    def resolved_log_format(self) -> str:
        if self.log_format == "auto":
            return "json" if self.app_env.strip().lower() == "production" else "text"
        return self.log_format


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached validated Settings instance."""
    return Settings()
