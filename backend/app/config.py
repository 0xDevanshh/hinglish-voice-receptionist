from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    """Settings read from environment variables, then from the root .env file."""

    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    # Set as a JSON list, e.g. CORS_ORIGINS=["http://localhost:3000"]
    cors_origins: list[str] = ["http://localhost:3000"]
    # Use "production" behind HTTPS. Login cookies then only travel over HTTPS.
    environment: Literal["development", "production"] = "development"
    sarvam_api_key: SecretStr = SecretStr("")
    # Mixed into every patient PIN before it is hashed. Changing it makes all saved PINs useless.
    pin_secret: SecretStr = SecretStr("")
    sarvam_model: str = "sarvam-105b-conversations"

    # Voice calls. Shorter silence answers faster, but cuts in on slow speakers.
    voice_stt_model: Literal["saaras:v4", "saaras:v3-realtime"] = "saaras:v4"
    voice_stt_stream_type: Literal["fast", "balanced", "simulated"] = "fast"
    voice_silence_ms: int = Field(400, ge=200, le=3000)
    voice_tts_model: str = "bulbul:v4-flash"
    voice_tts_voice: str = "aparna_hi_customer"
    voice_tts_pace: float = Field(1.0, ge=0.5, le=2.0)
    voice_max_calls: int = Field(2, ge=1, le=20)
    # Calls a day, counted only in production: for one visitor (IP address), and for everyone.
    voice_daily_calls_per_visitor: int = Field(2, ge=1)
    voice_daily_calls: int = Field(20, ge=1)

    # Neon connection strings. SecretStr keeps them out of logs and error messages.
    database_url: SecretStr = SecretStr("")
    test_database_url: SecretStr = SecretStr("")


@lru_cache
def get_settings() -> Settings:
    return Settings()
