"""Application settings loaded from environment variables (prefix ``IIC_``) and ``backend/.env``."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="IIC_",
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Enterprise Incident Investigation Copilot"
    environment: Literal["development", "test", "production"] = "development"
    debug: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    database_url: str = "sqlite:///./data/incident_copilot.db"
    database_echo: bool = False

    # Evidence import limits (per uploaded file).
    max_upload_bytes: int = Field(default=2 * 1024 * 1024, ge=1)
    max_import_records: int = Field(default=5000, ge=1)

    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)

    @field_validator("database_url")
    @classmethod
    def _resolve_sqlite_url(cls, value: str) -> str:
        """Accept SQLite only, and anchor relative file paths to the backend directory."""
        url = make_url(value)
        if url.get_backend_name() != "sqlite":
            raise ValueError("only sqlite:// database URLs are supported in the MVP")
        database = url.database
        if database and database != ":memory:" and not Path(database).is_absolute():
            url = url.set(database=str((BACKEND_DIR / database).resolve()))
        return url.render_as_string(hide_password=False)


@lru_cache
def get_settings() -> Settings:
    return Settings()
