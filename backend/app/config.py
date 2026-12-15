from __future__ import annotations

from urllib.parse import quote_plus

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Backend configuration sourced from environment variables (see .env.example)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = "dev"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    app_log_level: str = "INFO"

    database_url: str = ""
    mysql_host: str = "localhost"
    mysql_port: int = 3306
    mysql_database: str = "procurepilot"
    mysql_user: str = "procurepilot"
    mysql_password: str = "procurepilot"

    redis_url: str = "redis://localhost:6379/0"
    fixture_base_url: str = "http://localhost:8100"
    fixture_admin_token: str = ""
    fixture_timeout_seconds: float = Field(default=5.0, gt=0)

    approval_signing_secret: str = ""
    approval_timeout_seconds: int = Field(default=600, ge=0)

    max_steps: int = Field(default=30, ge=1)
    max_tokens_per_run: int = Field(default=80000, ge=1)
    max_seconds_per_run: int = Field(default=300, ge=1)

    rate_limit_window_seconds: int = Field(default=60, ge=1)
    rate_limit_create_run_max: int = Field(default=60, ge=1)
    rate_limit_approval_max: int = Field(default=120, ge=1)

    def resolved_database_url(self) -> str:
        if self.database_url.strip():
            return self.database_url.strip()
        user = quote_plus(self.mysql_user)
        password = quote_plus(self.mysql_password)
        return (
            f"mysql+pymysql://{user}:{password}@"
            f"{self.mysql_host}:{self.mysql_port}/{self.mysql_database}?charset=utf8mb4"
        )

    def validate_runtime(self) -> None:
        if not self.approval_signing_secret.strip():
            raise RuntimeError(
                "APPROVAL_SIGNING_SECRET must be set to a non-empty value "
                "(fail-closed; it must match the fixture FIXTURE_APPROVAL_SECRET)"
            )
