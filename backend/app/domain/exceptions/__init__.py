"""Shared domain exceptions."""

from app.domain.exceptions.ingestion import (
    IngestionError,
    InvalidMediaError,
    MediaTooLargeError,
    UnsupportedMediaFormatError,
    UnsupportedSourceError,
)

__all__ = [
    "IngestionError",
    "InvalidMediaError",
    "MediaTooLargeError",
    "UnsupportedMediaFormatError",
    "UnsupportedSourceError",
]
