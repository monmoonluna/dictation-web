"""Template Method framework for the media ingestion pipeline."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.domain.exceptions import (
    InvalidMediaError,
    MediaDurationExceededError,
    MediaTooLargeError,
    UnsupportedMediaFormatError,
)
from app.domain.ports.audio_processor import AudioProcessorPort, ProcessedAudio
from app.domain.ports.media_source import MediaFile, MediaMetadata, MediaSource
from app.domain.services.media_hash import compute_media_sha256

DEFAULT_ALLOWED_FORMATS: frozenset[str] = frozenset({"mp3", "wav", "mp4", "m4a"})
DEFAULT_MAX_DURATION_SECONDS: float = 15 * 60.0  # 15 minutes


@dataclass(frozen=True)
class IngestedMedia:
    """Result produced by the ingestion Template Method."""

    media: MediaFile
    metadata: MediaMetadata
    processed_audio: ProcessedAudio
    content_hash: str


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
        if max_duration_seconds <= 0:
            raise ValueError("max_duration_seconds must be positive")
        self._audio_processor = audio_processor
        self._allowed_formats = allowed_formats
        self._max_size_bytes = max_size_bytes
        self._max_duration_seconds = max_duration_seconds

    async def ingest(self, source: MediaSource) -> IngestedMedia:
        """Execute the standard ingestion workflow in fixed order."""
        metadata = await self.validate(source)
        media = await self.fetch(source)
        content_hash = compute_media_sha256(media.buffer)
        processed_audio = await self.extract_audio(media)
        return IngestedMedia(
            media=media,
            metadata=metadata,
            processed_audio=processed_audio,
            content_hash=content_hash,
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
        if metadata.size_bytes <= 0:
            raise InvalidMediaError("Media file cannot be empty")
        if metadata.size_bytes > self._max_size_bytes:
            raise MediaTooLargeError(
                f"Media size ({metadata.size_bytes} bytes) exceeds limit "
                f"({self._max_size_bytes} bytes)"
            )
        if metadata.duration_seconds < 0:
            raise InvalidMediaError("Media duration cannot be negative")
        if metadata.duration_seconds > self._max_duration_seconds:
            raise MediaDurationExceededError(
                f"Media duration ({metadata.duration_seconds}s) exceeds limit "
                f"({self._max_duration_seconds}s)"
            )
        return metadata

    @abstractmethod
    async def fetch(self, source: MediaSource) -> MediaFile:
        """Retrieve raw media bytes from the given source."""

    async def extract_audio(self, media: MediaFile) -> ProcessedAudio:
        """Extract and normalize audio to 16kHz mono WAV via AudioProcessorPort."""
        return await self._audio_processor.extract_and_normalize(media)


class StandardMediaIngestion(MediaIngestionTemplate):
    """Default Template Method implementation that fetches directly via MediaSource."""

    async def fetch(self, source: MediaSource) -> MediaFile:
        return await source.get_media()
