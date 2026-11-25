"""Shared domain exceptions."""

from app.domain.exceptions.ingestion import (
    AudioProcessingError,
    IngestionError,
    InvalidMediaError,
    MediaDurationExceededError,
    MediaTooLargeError,
    UnsupportedMediaFormatError,
    UnsupportedSourceError,
)

__all__ = [
    "AudioProcessingError",
    "IngestionError",
    "InvalidMediaError",
    "MediaDurationExceededError",
    "MediaTooLargeError",
    "UnsupportedMediaFormatError",
    "UnsupportedSourceError",
]
