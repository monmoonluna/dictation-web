"""Fake DownloaderPort and CaptionPort implementations for unit tests."""

from __future__ import annotations

from app.domain.ports.caption import CaptionPort, CaptionSegment, CaptionTrack
from app.domain.ports.downloader import DownloaderPort
from app.domain.ports.media_source import MediaFile, MediaMetadata

DEFAULT_FAKE_REMOTE_MP3: bytes = b"ID3\x04\x00\x00\x00\x00\x00\x00remote-youtube-mp3"


class FakeDownloader(DownloaderPort):
    """In-memory DownloaderPort test double."""

    def __init__(
        self,
        *,
        buffer: bytes = DEFAULT_FAKE_REMOTE_MP3,
        filename: str = "youtube_audio.mp3",
        mime_type: str = "audio/mpeg",
        duration_seconds: float = 120.0,
        media_format: str = "mp3",
    ) -> None:
        self._media = MediaFile(buffer=buffer, mime_type=mime_type, filename=filename)
        self._metadata = MediaMetadata(
            duration_seconds=duration_seconds,
            size_bytes=len(buffer),
            format=media_format,
        )
        self.metadata_urls: list[str] = []
        self.download_urls: list[str] = []

    async def fetch_metadata(self, url: str) -> MediaMetadata:
        self.metadata_urls.append(url)
        return self._metadata

    async def download_audio(self, url: str) -> MediaFile:
        self.download_urls.append(url)
        return self._media


class FakeCaptionProvider(CaptionPort):
    """In-memory CaptionPort test double."""

    def __init__(self, track: CaptionTrack | None = None) -> None:
        self._track = track
        self.requests: list[tuple[str, str]] = []

    @classmethod
    def with_sample_english_track(cls) -> FakeCaptionProvider:
        track = CaptionTrack(
            language="en",
            segments=(
                CaptionSegment(text="Hello world.", start_seconds=0.0, end_seconds=1.5),
                CaptionSegment(text="Welcome to dictation.", start_seconds=1.5, end_seconds=3.5),
            ),
            is_auto_generated=False,
        )
        return cls(track=track)

    async def fetch_captions(
        self,
        url: str,
        *,
        language: str = "en",
    ) -> CaptionTrack | None:
        self.requests.append((url, language))
        return self._track
