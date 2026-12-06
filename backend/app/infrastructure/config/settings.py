"""Application configuration, loaded once from the environment."""

from functools import lru_cache
from typing import Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_MAX_MEDIA_DURATION_SECONDS: float = 15 * 60.0  # 15 minutes
MAX_ALLOWED_MEDIA_DURATION_SECONDS: float = 3600.0  # 1 hour hard ceiling
DEFAULT_FFMPEG_TIMEOUT_SECONDS: float = 120.0
DEFAULT_FFMPEG_QUEUE_TIMEOUT_SECONDS: float = 30.0
DEFAULT_FFMPEG_MAX_CONCURRENCY: int = 2

DEFAULT_SECRET_KEY = "change_me_to_a_random_secret_32_chars_min"

# The default above and the one in .env.example both start like this. Both are
# in the repository, so a token signed with either proves nothing.
PLACEHOLDER_SECRET_PREFIX = "change_me"
PRODUCTION_ENVS = frozenset({"production", "prod"})

# HS256 signs with the key as given, so a short one is brute-forceable whatever
# it says: 32 bytes is the length RFC 7518 section 3.2 asks for.
MIN_SECRET_KEY_LENGTH = 32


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

    secret_key: str = DEFAULT_SECRET_KEY
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

    media_storage_type: str = "local"
    media_storage_path: str = "./storage/media"
    max_upload_size_mb: int = Field(default=50, gt=0)
    max_media_duration_seconds: float = Field(
        default=DEFAULT_MAX_MEDIA_DURATION_SECONDS,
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

    # Off: the worker runs B's real ingestion (FFmpeg, yt-dlp) and the real
    # transcriber. On: placeholder media and a fake transcriber, for a machine
    # without FFmpeg or the speech model.
    worker_demo_mode: bool = False

    transcriber_provider: str = "whisper"
    transcriber_model: str = "base"
    transcriber_language: str = "vi"
    # Transcribing is the expensive call in this project, so the cache in
    # front of it gets its own knob. 0 disables expiry.
    transcript_cache_ttl_seconds: int = 86_400

    # A job that has not finished and has not changed for this long is shown
    # to admins as stalled. The slowest honest step is transcription, so keep
    # this above the time one long file takes.
    job_stalled_after_seconds: int = Field(default=900, gt=0)

    # Rate limits (task 7.6). A count of 0 turns that limit off. Login has
    # per-address and per-address/email budgets; job submissions are per user.
    rate_limit_login_attempts: int = Field(default=10, ge=0)
    rate_limit_login_address_attempts: int = Field(default=100, ge=0)
    rate_limit_login_window_seconds: int = Field(default=60, gt=0)
    rate_limit_job_submissions: int = Field(default=10, ge=0)
    rate_limit_job_window_seconds: int = Field(default=60, gt=0)
    # Opening a progress stream, per user. Every open stream reads the database once a
    # second for up to ten minutes.
    rate_limit_job_streams: int = Field(default=30, ge=0)
    rate_limit_job_stream_window_seconds: int = Field(default=60, gt=0)
    # Progress streams one user may hold open at the same time.
    rate_limit_job_streams_concurrent: int = Field(default=10, ge=0)

    log_level: str = "INFO"

    cors_origins: str = "http://localhost:3000"

    @model_validator(mode="after")
    def _refuse_a_weak_secret_in_production(self) -> Self:
        """Fail at startup rather than sign tokens with a key anyone can guess."""
        if self.app_env.strip().lower() not in PRODUCTION_ENVS:
            return self

        if self.secret_key.startswith(PLACEHOLDER_SECRET_PREFIX):
            problem = "is still the placeholder from the repository"
        elif len(self.secret_key) < MIN_SECRET_KEY_LENGTH:
            # Covers "" as well: an empty key signs tokens anyone can forge.
            problem = f"is shorter than {MIN_SECRET_KEY_LENGTH} characters"
        else:
            return self

        raise ValueError(
            f"SECRET_KEY {problem}. Set it to a random value of at least "
            f"{MIN_SECRET_KEY_LENGTH} characters before running with "
            f"APP_ENV={self.app_env}."
        )

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Single shared Settings instance, resolved through dependency injection."""
    return Settings()
