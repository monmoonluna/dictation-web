"""AudioProcessorPort interface for audio extraction and normalization."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.domain.ports.media_source import MediaFile


@dataclass(frozen=True)
class ProcessedAudio:
    """Normalized audio output ready for speech-to-text transcription."""

    buffer: bytes
    sample_rate: int
    channels: int
    format: str
    duration_seconds: float


class AudioProcessorPort(ABC):
    """Port for extracting and normalizing audio streams (e.g., 16kHz mono WAV)."""

    @abstractmethod
    async def extract_and_normalize(
        self,
        media: MediaFile,
        *,
        target_sample_rate: int = 16_000,
        target_channels: int = 1,
        target_format: str = "wav",
        max_duration_seconds: float | None = None,
    ) -> ProcessedAudio:
        """Extract audio from media and normalize it for transcription.

        When ``max_duration_seconds`` is provided, implementations may fail fast with
        ``MediaDurationExceededError`` before decoding and cap extraction at
        ``max_duration_seconds + 1.0`` seconds as an overflow sentinel so oversized
        media is never decoded unboundedly.
        """

    @abstractmethod
    async def probe_duration(self, media: MediaFile) -> float:
        """Return the media duration in seconds."""
