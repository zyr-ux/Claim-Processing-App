from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_env: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+pg8000://app:app@localhost:5432/claims"
    session_secret: SecretStr
    allowed_hosts: list[str] = Field(default_factory=lambda: ["localhost", "127.0.0.1"])
    allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173"]
    )
    upload_dir: Path = Path(".uploads")
    max_upload_mb: int = Field(default=12, ge=1, le=12)
    session_ttl_hours: int = Field(default=12, ge=1, le=168)
    cookie_secure: bool = False

    @field_validator("database_url")
    @classmethod
    def require_pg8000(cls, value: str) -> str:
        if not value.startswith("postgresql+pg8000://"):
            raise ValueError("DATABASE_URL must use the postgresql+pg8000 dialect")
        try:
            parsed = make_url(value)
        except ArgumentError as exc:
            raise ValueError("DATABASE_URL is malformed") from exc
        if (
            not parsed.host
            or not parsed.database
            or not parsed.username
            or parsed.password is None
        ):
            raise ValueError(
                "DATABASE_URL must include host, database, username and password"
            )
        return value

    @field_validator("session_secret")
    @classmethod
    def require_secret_strength(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if len(secret) < 32 or secret.startswith("replace-with-"):
            raise ValueError("SESSION_SECRET must contain at least 32 characters")
        return value

    @model_validator(mode="after")
    def require_production_cookie(self) -> "Settings":
        if not self.allowed_hosts or not self.allowed_origins:
            raise ValueError("Allowed hosts and origins must not be empty")
        if self.app_env == "production" and (
            "*" in self.allowed_hosts or "*" in self.allowed_origins
        ):
            raise ValueError("Wildcard hosts and origins are not allowed in production")
        if self.app_env == "production" and not self.cookie_secure:
            raise ValueError("COOKIE_SECURE must be enabled in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
