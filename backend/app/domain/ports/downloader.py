"""DownloaderPort interface for fetching remote media."""

from __future__ import annotations

from abc import ABC, abstractmethod

from app.domain.ports.media_source import MediaFile, MediaMetadata


class DownloaderPort(ABC):
    """Port for probing and downloading media from remote URLs (e.g., YouTube)."""

    @abstractmethod
    async def fetch_metadata(self, url: str) -> MediaMetadata:
        """Probe duration, size, and format of remote media without full download."""

    @abstractmethod
    async def download_audio(self, url: str) -> MediaFile:
        """Download the remote media audio stream."""
