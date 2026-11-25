"""Podcast media source (extensibility / Open-Closed demonstration)."""
from __future__ import annotations

from urllib.parse import urlparse
import xml.etree.ElementTree as ET

from app.domain.exceptions import InvalidMediaError
from app.domain.ports.downloader import DownloaderPort
from app.domain.ports.media_source import MediaFile, MediaMetadata, MediaSource
from app.domain.services.ingestion_template import MediaIngestionTemplate


def validate_podcast_url(url: str) -> str:
    """Validate that the podcast episode or RSS URL is a well-formed HTTP(S) URL."""
    if not url or not url.strip():
        raise InvalidMediaError("Podcast URL cannot be empty")

    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"}:
        raise InvalidMediaError("Podcast URL must use http or https scheme")
    if not parsed.hostname:
        raise InvalidMediaError("Podcast URL must include a valid hostname")

    return cleaned


def parse_podcast_rss_enclosure(rss_xml: str) -> str:
    """Extract the first audio `<enclosure url=\"...\"/>` from a podcast RSS feed."""
    if not rss_xml or not rss_xml.strip():
        raise InvalidMediaError("Podcast RSS XML cannot be empty")
    try:
        root = ET.fromstring(rss_xml.strip())
    except ET.ParseError as exc:
        raise InvalidMediaError("Malformed podcast RSS XML") from exc

    for enclosure in root.iter("enclosure"):
        enclosure_url = (enclosure.attrib.get("url") or "").strip()
        if enclosure_url:
            return validate_podcast_url(enclosure_url)

    raise InvalidMediaError("No audio enclosure found in podcast RSS feed")


class PodcastSource(MediaSource):
    """MediaSource implementation for podcast episode URLs or RSS feeds.

    Demonstrates the Open/Closed Principle: adding podcast ingestion requires only
    this new class and registering `'podcast'` with `MediaSourceFactory`.
    """

    def __init__(
        self,
        url: str,
        downloader: DownloaderPort,
    ) -> None:
        self._url = validate_podcast_url(url)
        self._downloader = downloader

    @property
    def url(self) -> str:
        return self._url

    async def get_metadata(self) -> MediaMetadata:
        """Probe podcast episode duration, size, and format."""
        return await self._downloader.fetch_metadata(self._url)

    async def get_media(self) -> MediaFile:
        """Download the podcast episode audio stream."""
        return await self._downloader.download_audio(self._url)


class PodcastMediaIngestion(MediaIngestionTemplate):
    """Template Method specialization for podcast media sources."""

    async def fetch(self, source: MediaSource) -> MediaFile:
        return await source.get_media()
