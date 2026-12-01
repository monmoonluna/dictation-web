"""YouTube media source for video URLs."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from app.domain.exceptions import InvalidMediaError
from app.domain.ports.caption import CaptionPort, CaptionTrack
from app.domain.ports.downloader import DownloaderPort
from app.domain.ports.media_source import MediaFile, MediaMetadata, MediaSource
from app.domain.services.ingestion_template import MediaIngestionTemplate

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_YOUTUBE_HOSTS: frozenset[str] = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
        "www.youtu.be",
    }
)


def extract_youtube_video_id(url: str) -> str:
    """Validate a YouTube URL and return its 11-character video ID."""
    if not url or not url.strip():
        raise InvalidMediaError("YouTube URL cannot be empty")

    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise InvalidMediaError("YouTube URL must use http or https scheme")

    host = (parsed.hostname or "").lower()
    if host not in _YOUTUBE_HOSTS:
        raise InvalidMediaError(f"Unsupported YouTube host: '{host}'")

    video_id: str | None = None
    if host in {"youtu.be", "www.youtu.be"}:
        parts = [segment for segment in parsed.path.split("/") if segment]
        if parts:
            video_id = parts[0]
    else:
        path = parsed.path
        if path == "/watch":
            query_v = parse_qs(parsed.query).get("v")
            if query_v:
                video_id = query_v[0]
        else:
            parts = [segment for segment in path.split("/") if segment]
            if len(parts) >= 2 and parts[0] in {"shorts", "embed", "live", "v"}:
                video_id = parts[1]

    if not video_id or not _VIDEO_ID_RE.match(video_id):
        raise InvalidMediaError(f"Could not extract a valid YouTube video ID from '{url}'")

    return video_id


class YouTubeSource(MediaSource):
    """MediaSource adapter for YouTube URLs backed by DownloaderPort and CaptionPort."""

    def __init__(
        self,
        url: str,
        downloader: DownloaderPort,
        *,
        caption_port: CaptionPort | None = None,
    ) -> None:
        self._video_id = extract_youtube_video_id(url)
        self._url = url.strip()
        self._downloader = downloader
        self._caption_port = caption_port

    @property
    def url(self) -> str:
        return self._url

    @property
    def video_id(self) -> str:
        return self._video_id

    async def get_metadata(self) -> MediaMetadata:
        """Probe YouTube video duration, size, and format."""
        return await self._downloader.fetch_metadata(self._url)

    async def get_media(self) -> MediaFile:
        """Download audio stream for the YouTube video."""
        return await self._downloader.download_audio(self._url)

    async def get_captions(self, *, language: str = "en") -> CaptionTrack | None:
        """Adapter utility (not part of MediaSource port) to fetch existing captions."""
        if self._caption_port is None:
            return None
        return await self._caption_port.fetch_captions(self._url, language=language)


class YouTubeMediaIngestion(MediaIngestionTemplate):
    """Template Method specialization for YouTube sources."""

    async def fetch(self, source: MediaSource) -> MediaFile:
        return await source.get_media()
