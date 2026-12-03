"""Application configuration, loaded once from the environment."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.domain.services.ingestion_template import DEFAULT_MAX_DURATION_SECONDS
from app.infrastructure.adapters.ffmpeg_adapter import (
    DEFAULT_FFMPEG_MAX_CONCURRENCY,
    DEFAULT_FFMPEG_QUEUE_TIMEOUT_SECONDS,
    DEFAULT_FFMPEG_TIMEOUT_SECONDS,
)

MAX_ALLOWED_MEDIA_DURATION_SECONDS: float = 3600.0  # 1 hour hard ceiling


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Dictation Web"
    app_env: str = "development"
    debug: bool = False

    host: str = "0.0.0.0"
    port: int = 8000

    database_url: str
    redis_url: str = "redis://localhost:6379/0"

    secret_key: str = "change_me_to_a_random_secret_32_chars_min"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

    media_storage_type: str = "local"
    media_storage_path: str = "./storage/media"
    max_upload_size_mb: int = Field(default=50, gt=0)
    max_media_duration_seconds: float = Field(
        default=DEFAULT_MAX_DURATION_SECONDS,
        gt=0,
        le=MAX_ALLOWED_MEDIA_DURATION_SECONDS,
        allow_inf_nan=False,
    )
    ffmpeg_timeout_seconds: float = Field(
        default=DEFAULT_FFMPEG_TIMEOUT_SECONDS, gt=0, allow_inf_nan=False
    )
    ffmpeg_queue_timeout_seconds: float = Field(
        default=DEFAULT_FFMPEG_QUEUE_TIMEOUT_SECONDS, gt=0, allow_inf_nan=False
    )
    ffmpeg_max_concurrency: int = Field(default=DEFAULT_FFMPEG_MAX_CONCURRENCY, gt=0)

    transcriber_provider: str = "whisper"
    transcriber_model: str = "base"
    transcriber_language: str = "vi"
    # Transcribing is the expensive call in this project, so the cache in
    # front of it gets its own knob. 0 disables expiry.
    transcript_cache_ttl_seconds: int = 86_400

    log_level: str = "INFO"

    cors_origins: str = "http://localhost:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Single shared Settings instance, resolved through dependency injection."""
    return Settings()
