from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and an optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "APILoom"
    environment: str = "development"
    database_url: str = "sqlite+aiosqlite:///./apiloom.db"
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4.1-mini"
    auto_create_tables: bool = True
    http_timeout_seconds: float = 20.0
    max_retry_attempts: int = 4
    retry_min_wait_seconds: float = 0.1
    retry_max_wait_seconds: float = 8.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
