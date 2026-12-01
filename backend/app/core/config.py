from functools import lru_cache
from urllib.parse import quote_plus

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str | None = Field(default=None, validation_alias="DATABASE_URL")
    database_scheme: str = "postgresql+asyncpg"
    database_host: str = "aws-1-ap-southeast-1.pooler.supabase.com"
    database_port: int = 6543
    database_name: str = "postgres"
    database_user: str = "postgres.upgigifazoboeptkhylq"
    database_password: str = ""
    database_pool_size: int = 5
    database_max_overflow: int = 5
    database_pool_timeout: int = 10
    database_pool_recycle: int = 1800

    @property
    def sqlalchemy_database_url(self) -> str:
        """Return an async SQLAlchemy URL with a safely encoded password."""
        if self.database_url:
            return self.database_url.replace("postgresql://", "postgresql+asyncpg://", 1)

        if not self.database_password or self.database_password == "YOUR_DATABASE_PASSWORD":
            raise RuntimeError(
                "DATABASE_PASSWORD is not configured. Copy .env.example to .env "
                "and set the Supabase database password."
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
