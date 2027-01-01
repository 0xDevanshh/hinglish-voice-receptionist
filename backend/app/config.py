from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    """Settings read from environment variables, then from the root .env file."""

    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    # Set as a JSON list, e.g. CORS_ORIGINS=["http://localhost:3000"]
    cors_origins: list[str] = ["http://localhost:3000"]
    sarvam_api_key: SecretStr = SecretStr("")
    sarvam_model: str = "sarvam-105b-conversations"

    # Neon connection strings. SecretStr keeps them out of logs and error messages.
    database_url: SecretStr = SecretStr("")
    test_database_url: SecretStr = SecretStr("")


@lru_cache
def get_settings() -> Settings:
    return Settings()
