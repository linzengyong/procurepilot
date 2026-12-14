from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DATABASE_URL = "sqlite:///./data/fixture.db"


class Settings(BaseSettings):
    """Fixture configuration sourced from FIXTURE_* environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    fixture_database_url: str = DEFAULT_DATABASE_URL
    fixture_approval_secret: str = ""
    fixture_dev_mode: bool = False
    fixture_admin_token: str = ""

    def validate_runtime(self) -> None:
        if not self.fixture_approval_secret.strip():
            raise RuntimeError(
                "FIXTURE_APPROVAL_SECRET must be set to a non-empty value "
                "(see .env.example; never use a real production secret in the fixture)"
            )
