"""Port for fetching media (uploaded file, URL, podcast feed, ...)."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

ALLOWED_MEDIA_MIME_TYPES: Mapping[str, str] = MappingProxyType(
    {
        "mp3": "audio/mpeg",
        "wav": "audio/wav",
        "mp4": "video/mp4",
        "m4a": "audio/mp4",
    }
)
ALLOWED_MEDIA_FORMATS: frozenset[str] = frozenset(ALLOWED_MEDIA_MIME_TYPES)


@dataclass(frozen=True)
class MediaFile:
    buffer: bytes
    mime_type: str
    filename: str


@dataclass(frozen=True)
class MediaMetadata:
    duration_seconds: float
    size_bytes: int
    format: str


class MediaSource(ABC):
    """One implementation per media origin, all behind the same contract."""

    @abstractmethod
    async def get_media(self) -> MediaFile:
        """Download or read the media bytes."""

    @abstractmethod
    async def get_metadata(self) -> MediaMetadata:
        """Return duration, size and container format without full download."""
