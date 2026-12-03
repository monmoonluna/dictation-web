"""Template Method framework for the media ingestion pipeline."""

from __future__ import annotations

import asyncio
import math
from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.domain.exceptions import (
    InvalidMediaError,
    MediaDurationExceededError,
    MediaTooLargeError,
    UnsupportedMediaFormatError,
)
from app.domain.ports.audio_processor import AudioProcessorPort, ProcessedAudio
from app.domain.ports.media_source import (
    ALLOWED_MEDIA_FORMATS,
    MediaFile,
    MediaMetadata,
    MediaSource,
)
from app.domain.services.media_hash import compute_media_sha256

DEFAULT_ALLOWED_FORMATS: frozenset[str] = ALLOWED_MEDIA_FORMATS
DEFAULT_MAX_DURATION_SECONDS: float = 15 * 60.0  # 15 minutes


@dataclass(frozen=True)
class IngestedMedia:
    """Result produced by the ingestion Template Method."""

    media: MediaFile
    metadata: MediaMetadata
    processed_audio: ProcessedAudio
    content_hash: str
    duration_seconds: float


class MediaIngestionTemplate(ABC):
    """Template Method defining the fixed ingestion skeleton: validate -> fetch -> extract_audio.

    Subclasses customize source-specific retrieval by overriding `fetch()`.
    """

    def __init__(
        self,
        audio_processor: AudioProcessorPort,
        *,
        max_size_bytes: int,
        allowed_formats: frozenset[str] = DEFAULT_ALLOWED_FORMATS,
        max_duration_seconds: float = DEFAULT_MAX_DURATION_SECONDS,
    ) -> None:
        if max_size_bytes <= 0:
            raise ValueError("max_size_bytes must be a positive integer")
        if not math.isfinite(max_duration_seconds) or max_duration_seconds <= 0:
            raise ValueError("max_duration_seconds must be positive")
        self._audio_processor = audio_processor
        self._allowed_formats = frozenset(fmt.strip().lower() for fmt in allowed_formats)
        self._max_size_bytes = max_size_bytes
        self._max_duration_seconds = max_duration_seconds

    def _validate_size(self, size_bytes: int) -> None:
        if size_bytes <= 0:
            raise InvalidMediaError("Media file cannot be empty")
        if size_bytes > self._max_size_bytes:
            raise MediaTooLargeError(
                f"Media size ({size_bytes} bytes) exceeds limit ({self._max_size_bytes} bytes)"
            )

    def _validate_duration(self, duration_seconds: float, *, allow_zero: bool = False) -> None:
        if not math.isfinite(duration_seconds):
            raise InvalidMediaError("Media duration must be a finite number")
        if duration_seconds < 0:
            raise InvalidMediaError("Media duration cannot be negative")
        if not allow_zero and duration_seconds == 0:
            raise InvalidMediaError("Media duration must be positive")
        if duration_seconds > self._max_duration_seconds:
            raise MediaDurationExceededError(
                f"Media duration ({duration_seconds}s) exceeds limit "
                f"({self._max_duration_seconds}s)"
            )

    async def ingest(self, source: MediaSource) -> IngestedMedia:
        """Execute the standard ingestion workflow in fixed order."""
        metadata = await self.validate(source)
        media = await self.fetch(source)
        actual_size = len(media.buffer)
        self._validate_size(actual_size)
        if metadata.duration_seconds == 0.0:
            probed_duration = await self._audio_processor.probe_duration(media)
            self._validate_duration(probed_duration)
        content_hash = await asyncio.to_thread(compute_media_sha256, media.buffer)
        processed_audio = await self.extract_audio(media)
        self._validate_duration(processed_audio.duration_seconds)
        if actual_size != metadata.size_bytes:
            metadata = MediaMetadata(
                duration_seconds=metadata.duration_seconds,
                size_bytes=actual_size,
                format=metadata.format,
            )
        return IngestedMedia(
            media=media,
            metadata=metadata,
            processed_audio=processed_audio,
            content_hash=content_hash,
            duration_seconds=processed_audio.duration_seconds,
        )

    async def validate(self, source: MediaSource) -> MediaMetadata:
        """Validate container format, size, and duration constraints."""
        metadata = await source.get_metadata()
        fmt = metadata.format.strip().lower()
        if fmt not in self._allowed_formats:
            allowed = ", ".join(sorted(self._allowed_formats))
            raise UnsupportedMediaFormatError(
                f"Unsupported media format '{metadata.format}'. Allowed: {allowed}"
            )
        self._validate_size(metadata.size_bytes)
        self._validate_duration(metadata.duration_seconds, allow_zero=True)
        return metadata

    @abstractmethod
    async def fetch(self, source: MediaSource) -> MediaFile:
        """Retrieve raw media bytes from the given source."""

    async def extract_audio(self, media: MediaFile) -> ProcessedAudio:
        """Extract and normalize audio to 16kHz mono WAV via AudioProcessorPort."""
        return await self._audio_processor.extract_and_normalize(
            media,
            max_duration_seconds=self._max_duration_seconds,
        )


class StandardMediaIngestion(MediaIngestionTemplate):
    """Default Template Method implementation that fetches directly via MediaSource."""

    async def fetch(self, source: MediaSource) -> MediaFile:
        return await source.get_media()
