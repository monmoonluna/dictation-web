"""Shared domain exceptions."""

from app.domain.exceptions.ingestion import (
    AudioProcessingError,
    CaptionUnavailableError,
    IngestionError,
    InvalidMediaError,
    MediaDownloadError,
    MediaDurationExceededError,
    MediaTooLargeError,
    UnsupportedMediaFormatError,
    UnsupportedSourceError,
)

__all__ = [
    "AudioProcessingError",
    "CaptionUnavailableError",
    "IngestionError",
    "InvalidMediaError",
    "MediaDownloadError",
    "MediaDurationExceededError",
    "MediaTooLargeError",
    "UnsupportedMediaFormatError",
    "UnsupportedSourceError",
]
