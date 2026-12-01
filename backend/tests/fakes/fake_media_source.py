"""Fake MediaSource implementation for decoupled testing and parallel work."""

from __future__ import annotations

from app.domain.ports.media_source import MediaFile, MediaMetadata, MediaSource
from app.domain.services.media_hash import compute_media_sha256

DEFAULT_FAKE_MP3_BYTES: bytes = b"ID3\x04\x00\x00\x00\x00\x00\x00fake-audio-payload"


class FakeMediaSource(MediaSource):
    """In-memory MediaSource test double for pipeline and scoring tests."""

    def __init__(
        self,
        *,
        buffer: bytes = DEFAULT_FAKE_MP3_BYTES,
        filename: str = "sample.mp3",
        mime_type: str = "audio/mpeg",
        duration_seconds: float = 12.5,
        media_format: str = "mp3",
    ) -> None:
        self._media_file = MediaFile(
            buffer=buffer,
            mime_type=mime_type,
            filename=filename,
        )
        self._metadata = MediaMetadata(
            duration_seconds=duration_seconds,
            size_bytes=len(buffer),
            format=media_format,
        )
        self.get_media_calls: int = 0
        self.get_metadata_calls: int = 0

    async def get_media(self) -> MediaFile:
        self.get_media_calls += 1
        return self._media_file

    async def get_metadata(self) -> MediaMetadata:
        self.get_metadata_calls += 1
        return self._metadata

    async def compute_hash(self) -> str:
        """Test helper (not part of the MediaSource port) to hash the fake buffer."""
        return compute_media_sha256(self._media_file.buffer)
