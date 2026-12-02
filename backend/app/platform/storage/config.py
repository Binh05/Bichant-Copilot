from functools import lru_cache
from typing import Any

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class S3StorageSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="S3_",
        case_sensitive=False,
        extra="ignore",
    )

    endpoint_url: str | None = None
    region: str = "ap-east-1"
    access_key_id: str = Field(..., min_length=1)
    secret_access_key: SecretStr = Field(..., min_length=1)
    bucket_name: str = Field(..., min_length=1)

    force_path_style: bool = False
    session_token: SecretStr | None = None
    public_base_url: str | None = None

    @property
    def client_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "aws_access_key_id": self.access_key_id,
            "aws_secret_access_key": self.secret_access_key.get_secret_value(),
            "region_name": self.region,
        }

        if self.endpoint_url:
            kwargs["endpoint_url"] = self.endpoint_url
        if self.session_token:
            kwargs["aws_session_token"] = self.session_token.get_secret_value()

        return kwargs


@lru_cache
def get_s3_settings() -> S3StorageSettings:
    return S3StorageSettings()
