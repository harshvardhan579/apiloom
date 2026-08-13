from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and an optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )

    app_name: str = "APILoom"
    environment: str = "development"
    database_url: str = "sqlite+aiosqlite:///./apiloom.db"
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4.1-mini"
    connection_encryption_key: SecretStr | None = Field(
        default=None,
        validation_alias="APILOOM_CONNECTION_ENCRYPTION_KEY",
    )
    api_token: SecretStr | None = Field(
        default=None,
        validation_alias="APILOOM_API_TOKEN",
    )
    auto_create_tables: bool = False
    allowed_hosts: str = "localhost,127.0.0.1,::1,test,api"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    private_origin_allowlist: str = ""

    max_prompt_length: int = Field(default=10_000, ge=1, le=100_000)
    max_workflow_inputs: int = Field(default=32, ge=0, le=256)
    max_workflow_steps: int = Field(default=25, ge=1, le=250)
    max_dependency_count: int = Field(default=20, ge=0, le=249)
    max_url_length: int = Field(default=4_096, ge=128, le=65_536)
    max_header_count: int = Field(default=64, ge=1, le=512)
    max_header_bytes: int = Field(default=16_384, ge=512, le=1_048_576)
    max_payload_nesting: int = Field(default=20, ge=1, le=100)
    max_payload_bytes: int = Field(default=262_144, ge=1_024, le=10_485_760)
    max_request_body_bytes: int = Field(default=524_288, ge=1_024, le=20_971_520)
    max_upstream_response_bytes: int = Field(default=1_048_576, ge=1_024, le=52_428_800)
    http_timeout_seconds: float = Field(default=20.0, gt=0, le=300)
    workflow_deadline_seconds: float = Field(default=300.0, gt=0, le=86_400)
    max_retry_attempts: int = Field(default=3, ge=1, le=10)
    retry_min_wait_seconds: float = Field(default=0.25, ge=0, le=60)
    retry_max_wait_seconds: float = Field(default=8.0, ge=0, le=300)
    max_concurrent_workflows: int = Field(default=4, ge=1, le=64)
    preview_rate_limit_per_minute: int = Field(default=20, ge=1, le=10_000)
    workflow_create_rate_limit_per_minute: int = Field(default=10, ge=1, le=10_000)
    max_audit_message_length: int = Field(default=1_000, ge=100, le=10_000)
    retention_days: int = Field(default=30, ge=1, le=3_650)
    stale_workflow_seconds: int = Field(default=600, ge=30, le=86_400)
    preview_token_ttl_seconds: int = Field(default=900, ge=60, le=86_400)

    @field_validator(
        "openai_api_key",
        "connection_encryption_key",
        "api_token",
        mode="before",
    )
    @classmethod
    def blank_optional_secret_is_unset(cls, value: object) -> object | None:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("allowed_hosts", "cors_origins", "private_origin_allowlist")
    @classmethod
    def normalize_csv(cls, value: str) -> str:
        return ",".join(part.strip() for part in value.split(",") if part.strip())

    @property
    def allowed_host_list(self) -> list[str]:
        return self.allowed_hosts.split(",") if self.allowed_hosts else []

    @property
    def cors_origin_list(self) -> list[str]:
        return self.cors_origins.split(",") if self.cors_origins else []

    @property
    def private_origin_list(self) -> list[str]:
        return self.private_origin_allowlist.split(",") if self.private_origin_allowlist else []


@lru_cache
def get_settings() -> Settings:
    return Settings()
