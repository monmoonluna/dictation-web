"""CaptionPort interface for fetching existing captions."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class CaptionSegment:
    """Single timed subtitle segment."""

    text: str
    start_seconds: float
    end_seconds: float


@dataclass(frozen=True)
class CaptionTrack:
    """Collection of timed caption segments for a given language."""

    language: str
    segments: tuple[CaptionSegment, ...]
    is_auto_generated: bool = False


class CaptionPort(ABC):
    """Port for retrieving existing captions before falling back to STT."""

    @abstractmethod
    async def fetch_captions(
        self,
        url: str,
        *,
        language: str = "en",
    ) -> CaptionTrack | None:
        """Return available captions for the URL, or None if none exist."""
