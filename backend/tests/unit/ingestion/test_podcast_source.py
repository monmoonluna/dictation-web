"""Unit tests for PodcastSource and Open/Closed extensibility."""
from __future__ import annotations

import asyncio

import pytest

from app.application.factory import MediaSourceFactory
from app.application.use_cases.ingest_media import IngestMediaUseCase
from app.domain.exceptions import InvalidMediaError
from app.domain.services.ingestion_template import StandardMediaIngestion
from app.infrastructure.adapters.sources.podcast_source import (
    PodcastMediaIngestion,
    PodcastSource,
    parse_podcast_rss_enclosure,
    validate_podcast_url,
)
from tests.fakes.fake_audio_processor import FakeAudioProcessor
from tests.fakes.fake_downloader import FakeDownloader


@pytest.mark.parametrize(
    "valid_url",
    [
        "https://cdn.podcast.example.com/episodes/ep01.mp3",
        "http://feeds.example.org/english-dictation.xml",
    ],
)
def test_validate_podcast_url_accepts_valid_http_urls(valid_url: str) -> None:
    assert validate_podcast_url(f"  {valid_url}  ") == valid_url


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "ftp://files.example.com/ep1.mp3",
        "https:///missing-host.mp3",
        "not-a-url",
    ],
)
def test_validate_podcast_url_rejects_invalid_urls(bad_url: str) -> None:
    with pytest.raises(InvalidMediaError):
        validate_podcast_url(bad_url)


def test_parse_podcast_rss_enclosure_extracts_audio_url() -> None:
    sample_rss = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <title>Daily English Dictation</title>
        <item>
          <title>Episode 1: Listening Practice</title>
          <enclosure url="https://cdn.example.com/audio/ep1.mp3" length="1024000" type="audio/mpeg" />
        </item>
      </channel>
    </rss>
    """
    enclosure_url = parse_podcast_rss_enclosure(sample_rss)
    assert enclosure_url == "https://cdn.example.com/audio/ep1.mp3"


@pytest.mark.parametrize(
    "bad_rss",
    [
        "",
        "<rss><broken>",
        "<rss><channel><item><title>No enclosure</title></item></channel></rss>",
    ],
)
def test_parse_podcast_rss_enclosure_rejects_invalid_feeds(bad_rss: str) -> None:
    with pytest.raises(InvalidMediaError):
        parse_podcast_rss_enclosure(bad_rss)


def test_podcast_source_fetches_metadata_and_audio() -> None:
    downloader = FakeDownloader(filename="episode1.mp3", duration_seconds=180.0)
    url = "https://cdn.example.com/audio/ep1.mp3"

    source = PodcastSource(url, downloader)
    assert source.url == url

    meta = asyncio.run(source.get_metadata())
    media = asyncio.run(source.get_media())

    assert meta.duration_seconds == 180.0
    assert media.filename == "episode1.mp3"
    assert downloader.metadata_urls == [url]
    assert downloader.download_urls == [url]


def test_podcast_source_extensibility_with_factory_and_use_case() -> None:
    """Prove Open/Closed: register 'podcast' without modifying Factory or UseCase."""
    downloader = FakeDownloader(filename="podcast_ep.mp3", duration_seconds=240.0)
    processor = FakeAudioProcessor(duration_seconds=240.0)

    factory = MediaSourceFactory()
    factory.register("podcast", lambda url: PodcastSource(url, downloader))

    pipeline = PodcastMediaIngestion(processor)
    use_case = IngestMediaUseCase(factory, StandardMediaIngestion(processor))

    direct_source = factory.create("podcast", url="https://cdn.example.com/ep2.mp3")
    ingested = asyncio.run(pipeline.ingest(direct_source))
    assert ingested.metadata.duration_seconds == 240.0

    result = asyncio.run(
        use_case.ingest_url(
            url="https://cdn.example.com/ep2.mp3",
            kind="podcast",
        )
    )
    assert result.source_kind == "podcast"
    assert result.requires_stt is True
    assert not result.is_duplicate
