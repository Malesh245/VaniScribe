"""Application settings loaded from environment variables."""

from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for FastAPI, PostgreSQL, and Whisper STT."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "VaniScribe Faster-Whisper Transcriptor API"
    app_version: str = "1.1.0"
    environment: str = "development"

    # PostgreSQL connection string (supports DATABASE_URL and Vercel POSTGRES_URL)
    database_url: str = Field(
        default="postgresql+psycopg://postgres:postgres@localhost:5433/transcriptor",
        validation_alias=AliasChoices(
            "database_url",
            "DATABASE_URL",
            "POSTGRES_URL",
            "POSTGRES_URL_NON_POOLING",
        ),
    )
    sql_echo: bool = False

    # Local Faster-Whisper STT settings (primary local provider)
    whisper_model: str = "tiny"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    whisper_download_root: str = ""
    preload_whisper_on_startup: bool = True

    # Optional OpenAI-compatible Whisper endpoint (for Vercel serverless deployments)
    whisper_api_base_url: str = ""
    whisper_api_key: str = ""
    whisper_remote_model: str = "whisper-large-v3-turbo"

    # Optional custom Text-to-Speech endpoint (browser Web Speech Synthesis used by default)
    tts_api_url: str = ""
    tts_api_key: str = ""

    # Audio buffering / chunk-based inference parameters
    stream_sample_rate: int = 16000
    vad_rms_threshold: float = 0.01
    vad_silence_commit_ms: int = 850
    stream_partial_interval_ms: int = 800
    max_utterance_seconds: float = 10.0
    max_upload_mb: int = 25

    # CORS
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173,*"

    # Vercel environment flag (kept for deployment compatibility checks)
    vercel: str = ""

    @property
    def is_serverless(self) -> bool:
        """Return True when running in a serverless environment."""
        return self.vercel == "1"

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse comma-separated CORS origins."""
        origins = [item.strip() for item in self.allowed_origins.split(",") if item.strip()]
        return origins or ["*"]


@lru_cache
def get_settings() -> Settings:
    """Return cached settings singleton."""
    return Settings()
