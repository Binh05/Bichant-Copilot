from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Self
from urllib.parse import quote_plus

from pydantic import (
    BaseModel,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict


class StaffScope(StrEnum):
    CONSOLE_READ = "console:read"
    RISK_REVIEW = "risk:review"
    APPEAL_REVIEW = "appeal:review"


class PartnerScope(StrEnum):
    RISK_CHECK = "risk:check"


class McpScope(StrEnum):
    CHECK = "mcp:check"


KeyId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._-]{1,62}$")]
CredentialSecret = Annotated[SecretStr, Field(min_length=32, max_length=256)]
ServerSecret = Annotated[SecretStr, Field(min_length=32, max_length=256)]


class StaffCredentialConfig(BaseModel):
    key_id: KeyId
    secret: CredentialSecret
    scopes: frozenset[StaffScope] = Field(min_length=1)


class PartnerCredentialConfig(BaseModel):
    key_id: KeyId
    secret: CredentialSecret
    scopes: frozenset[PartnerScope] = Field(min_length=1)


class McpCredentialConfig(BaseModel):
    key_id: KeyId
    secret: CredentialSecret
    scopes: frozenset[McpScope] = Field(min_length=1)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    database_url: str | None = Field(default=None, validation_alias="DATABASE_URL")
    database_scheme: str = "postgresql+asyncpg"
    database_host: str = ""
    database_port: int = 6543
    database_name: str = "postgres"
    database_user: str = ""
    database_password: str = ""
    database_pool_size: int = 5
    database_max_overflow: int = 5
    database_pool_timeout: int = 10
    database_pool_recycle: int = 1800

    cors_allowed_origins: list[str] = Field(default_factory=list)

    staff_credentials: list[StaffCredentialConfig] = Field(default_factory=list)
    partner_credentials: list[PartnerCredentialConfig] = Field(default_factory=list)
    mcp_credentials: list[McpCredentialConfig] = Field(default_factory=list)
    mcp_client_key: SecretStr | None = Field(default=None, max_length=512)
    mcp_tool_timeout_seconds: float = Field(default=5.0, gt=0, le=60)
    mcp_message_check_timeout_seconds: float = Field(default=45.0, gt=0, le=120)
    signing_secret: ServerSecret | None = None
    entity_fingerprint_secret: ServerSecret | None = None

    public_rate_limit_per_minute: int = Field(default=30, ge=1)
    public_rate_limit_burst: int = Field(default=10, ge=1)
    partner_rate_limit_per_minute: int = Field(default=60, ge=1)
    partner_rate_limit_burst: int = Field(default=20, ge=1)

    idempotency_ttl_seconds: int = Field(default=86400, ge=86400)

    storage_local_root: Path | None = None
    storage_public_base_url: str | None = None

    vision_provider: str = "disabled"
    vision_timeout_seconds: float = Field(default=120.0, gt=0, le=120)
    ai_max_concurrency: int = Field(default=8, ge=1, le=64)
    ai_checker_timeout_seconds: float = Field(default=40.0, gt=0, le=120)
    ai_agent_timeout_seconds: float = Field(default=90.0, gt=0, le=120)
    scam_check_daily_budget_usd: float = Field(default=1.0, ge=0)

    pdf_font_path: Path | None = None

    worker_interval_seconds: int = Field(default=300, ge=1)

    @model_validator(mode="after")
    def validate_credentials_are_distinct(self) -> Self:
        secrets = [
            credential.secret.get_secret_value()
            for credential in (*self.staff_credentials, *self.partner_credentials, *self.mcp_credentials)
        ]
        key_ids = [
            credential.key_id
            for credential in (*self.staff_credentials, *self.partner_credentials, *self.mcp_credentials)
        ]
        if len(set(secrets)) != len(secrets) or len(set(key_ids)) != len(key_ids):
            raise ValueError("Credentials must have unique key ids and unique secrets")
        return self

    @field_validator("cors_allowed_origins")
    @classmethod
    def reject_wildcard_origin(cls, origins: list[str]) -> list[str]:
        if "*" in origins:
            raise ValueError("Wildcard CORS origin is not allowed")
        return origins

    @property
    def sqlalchemy_database_url(self) -> str:
        if self.database_url:
            return self.database_url.replace("postgresql://", "postgresql+asyncpg://", 1)
        if not self.database_host or not self.database_user:
            raise RuntimeError(
                "DATABASE_HOST and DATABASE_USER are not configured. "
                "Copy .env.example to .env and set the database connection."
            )
        if not self.database_password or self.database_password == "YOUR_DATABASE_PASSWORD":
            raise RuntimeError(
                "DATABASE_PASSWORD is not configured. Copy .env.example to .env "
                "and set the database password."
            )
        password = quote_plus(self.database_password)
        return (
            f"{self.database_scheme}://{quote_plus(self.database_user)}:{password}"
            f"@{self.database_host}:{self.database_port}/{self.database_name}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
