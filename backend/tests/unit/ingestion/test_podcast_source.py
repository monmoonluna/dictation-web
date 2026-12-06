"""Unit and security tests for PodcastSource, RSS/Atom parsing, and Open/Closed extensibility."""

from __future__ import annotations

import asyncio
import math
import uuid
from pathlib import Path

import httpx
import pytest

from app.application.factory import MediaSourceFactory
from app.container import get_media_source_factory
from app.domain.entities.lesson import Lesson
from app.domain.exceptions import (
    InvalidMediaError,
    MediaPreparationError,
    MediaTooLargeError,
    UnsupportedMediaFormatError,
)
from app.domain.services.ingestion_template import StandardMediaIngestion
from app.domain.services.media_validation import validate_media_filename
from app.domain.value_objects.source_type import SourceType
from app.infrastructure.adapters._safe_http import SafeHttpFetcher
from app.infrastructure.adapters.sources.podcast_source import (
    PodcastEpisode,
    PodcastSource,
    derive_safe_media_filename,
    parse_itunes_duration,
    parse_podcast_rss_episode,
    validate_podcast_url,
)
from app.infrastructure.config.settings import Settings
from app.infrastructure.media.ingestion_media_preparer import IngestionMediaPreparer
from tests.fakes.fake_audio_processor import FakeAudioProcessor


@pytest.mark.parametrize(
    "valid_url",
    [
        "https://cdn.podcast.example.com/episodes/ep01.mp3",
        "http://feeds.example.org/english-dictation.xml",
        "https://feeds.example.org:443/podcast.rss",
    ],
)
def test_validate_podcast_url_accepts_public_http_https(valid_url: str) -> None:
    assert validate_podcast_url(f"  {valid_url}  ") == valid_url


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "not-a-url",
        "ftp://files.example.com/ep1.mp3",
        "file:///etc/passwd",
        "https:///missing-host.mp3",
        "http://localhost/feed.xml",
        "http://127.0.0.1/feed.xml",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/feed.xml",
        "http://[::1]/feed.xml",
        "http://[::ffff:127.0.0.1]/feed.xml",
        "http://user:pass@feeds.example.com/feed.xml",
        "http://feeds.example.com:8080/feed.xml",
    ],
)
def test_validate_podcast_url_rejects_ssrf_and_invalid_urls(bad_url: str) -> None:
    with pytest.raises(InvalidMediaError):
        validate_podcast_url(bad_url)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, 0.0),
        ("", 0.0),
        ("   ", 0.0),
        ("0", 0.0),
        ("90", 90.0),
        ("90.5", 90.5),
        ("05:30", 330.0),
        ("1:02:03", 3723.0),
        ("01:02:03.5", 3723.5),
    ],
)
def test_parse_itunes_duration_valid_formats(raw: str | None, expected: float) -> None:
    assert parse_itunes_duration(raw) == pytest.approx(expected)


@pytest.mark.parametrize(
    "bad_duration",
    [
        "NaN",
        "nan",
        "inf",
        "-inf",
        "Infinity",
        "-10",
        "05:75",
        "01:60:00",
        "-01:00",
        "abc",
        "1:2:3:4",
        ":30",
        "\u00b2:30",
        "0" * 5000,
        "00:" + "0" * 5000,
        "9" * 5000 + ":00",
        "9" * 400 + ":00:00",
        "1_000",
        "05:3_0",
        "05: +30",
        "05: -0.0",
        "\u0665\u0660",
        "05:\u0663\u0660",
        "05:1e1",
        "1e305",
    ],
)
def test_parse_itunes_duration_rejects_nan_inf_negative_and_malformed(bad_duration: str) -> None:
    with pytest.raises(InvalidMediaError):
        parse_itunes_duration(bad_duration)


def test_parse_podcast_rss_episode_extracts_rss2_and_selects_episode_index() -> None:
    sample_rss = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
      <channel>
        <title>Daily English Dictation</title>
        <item>
          <title>Cover Image Only</title>
          <enclosure url="https://cdn.example.com/cover.jpg" length="5000" type="image/jpeg" />
        </item>
        <item>
          <title>Episode 1: Listening Practice</title>
          <itunes:duration>03:15</itunes:duration>
          <enclosure url="https://cdn.example.com/audio/ep1.mp3" length="1024000" type="audio/mpeg" />
        </item>
        <item>
          <title>Episode 2: Deep Dive</title>
          <itunes:duration>420</itunes:duration>
          <enclosure url="https://cdn.example.com/audio/ep2.m4a" length="2048000" type="audio/x-m4a" />
        </item>
      </channel>
    </rss>
    """

    ep0 = parse_podcast_rss_episode(sample_rss)
    assert ep0 == PodcastEpisode(
        audio_url="https://cdn.example.com/audio/ep1.mp3",
        format="mp3",
        mime_type="audio/mpeg",
        filename="ep1.mp3",
        size_bytes=1024000,
        duration_seconds=195.0,
        title="Episode 1: Listening Practice",
    )

    ep1 = parse_podcast_rss_episode(sample_rss, episode_index=1)
    assert ep1.audio_url == "https://cdn.example.com/audio/ep2.m4a"
    assert ep1.format == "m4a"
    assert ep1.mime_type == "audio/mp4"
    assert ep1.size_bytes == 2048000
    assert ep1.duration_seconds == 420.0


def test_parse_podcast_rss_episode_supports_namespaced_atom_feed() -> None:
    atom_feed = b"""<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
      <title>Atom Podcast</title>
      <entry>
        <title>Atom Ep 1</title>
        <itunes:duration>02:00</itunes:duration>
        <link rel="alternate" href="https://feeds.example.com/ep1" type="text/html" />
        <link rel="enclosure" href="https://cdn.example.com/ep1.mp4" type="video/mp4" length="4096" />
      </entry>
    </feed>
    """
    ep = parse_podcast_rss_episode(atom_feed)
    assert ep.audio_url == "https://cdn.example.com/ep1.mp4"
    assert ep.format == "mp4"
    assert ep.mime_type == "video/mp4"
    assert ep.size_bytes == 4096
    assert ep.duration_seconds == 120.0


def test_parse_podcast_rss_episode_resolves_relative_url_and_blocks_ssrf_enclosure() -> None:
    rel_rss = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
      <enclosure url="/audio/ep1.wav" length="512" type="audio/wav" />
    </item></channel></rss>
    """
    ep = parse_podcast_rss_episode(rel_rss, base_url="https://feeds.example.com/shows/daily.xml")
    assert ep.audio_url == "https://feeds.example.com/audio/ep1.wav"
    assert ep.format == "wav"

    for evil_url in (
        "http://127.0.0.1/secret.mp3",
        "http://169.254.169.254/latest/meta-data/ep.mp3",
        "file:///etc/passwd",
        "//127.0.0.1/secret.mp3",
    ):
        evil_rss = f"""<?xml version="1.0"?>
        <rss version="2.0"><channel><item>
          <enclosure url="{evil_url}" length="512" type="audio/mpeg" />
        </item></channel></rss>
        """.encode()
        with pytest.raises(InvalidMediaError):
            parse_podcast_rss_episode(evil_rss, base_url="https://feeds.example.com/show.xml")


def test_parse_podcast_rss_episode_blocks_xxe_dtd_and_billion_laughs() -> None:
    xxe_rss = b"""<?xml version="1.0"?>
    <!DOCTYPE rss [
      <!ENTITY xxe SYSTEM "file:///etc/passwd">
    ]>
    <rss version="2.0"><channel><item>
      <title>&xxe;</title>
      <enclosure url="https://cdn.example.com/ep1.mp3" length="512" type="audio/mpeg" />
    </item></channel></rss>
    """
    with pytest.raises(InvalidMediaError):
        parse_podcast_rss_episode(xxe_rss)

    billion_laughs = b"""<?xml version="1.0"?>
    <!DOCTYPE lolz [
      <!ENTITY lol "lol">
      <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">
      <!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">
    ]>
    <rss version="2.0"><channel><item>
      <title>&lol3;</title>
      <enclosure url="https://cdn.example.com/ep1.mp3" length="512" type="audio/mpeg" />
    </item></channel></rss>
    """
    with pytest.raises(InvalidMediaError):
        parse_podcast_rss_episode(billion_laughs)


def test_parse_podcast_rss_episode_rejects_oversized_empty_malformed_and_unsupported() -> None:
    with pytest.raises(MediaTooLargeError):
        parse_podcast_rss_episode(b"<rss>" + b"a" * 200 + b"</rss>", max_rss_bytes=100)

    for bad_rss in (
        b"",
        b"   ",
        b"<rss><broken>",
        b"<rss><channel><item><title>No enclosure</title></item></channel></rss>",
    ):
        with pytest.raises(InvalidMediaError):
            parse_podcast_rss_episode(bad_rss)

    ogg_only = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
      <enclosure url="https://cdn.example.com/ep1.ogg" length="512" type="audio/ogg" />
    </item></channel></rss>
    """
    with pytest.raises(UnsupportedMediaFormatError):
        parse_podcast_rss_episode(ogg_only)

    # Zero, negative, non-numeric, Unicode digit, or >4300-digit length -> size_bytes is None
    for bad_length in ("0", "-5", "abc", "", "\u00b2", "9" * 5000):
        rss = f"""<?xml version="1.0"?>
        <rss version="2.0"><channel><item>
          <enclosure url="https://cdn.example.com/ep1.mp3" length="{bad_length}" type="audio/mpeg" />
        </item></channel></rss>
        """.encode()
        ep = parse_podcast_rss_episode(rss)
        assert ep.size_bytes is None

    # Malformed archival episode after episode_index=0 must NOT break episode_index=0
    archival_bad_rss = b"""<?xml version="1.0"?>
    <rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel>
      <item>
        <title>Latest Valid Episode</title>
        <itunes:duration>02:30</itunes:duration>
        <enclosure url="https://cdn.example.com/ep-latest.mp3" length="512" type="audio/mpeg" />
      </item>
      <item>
        <title>Old Broken Archive Episode</title>
        <itunes:duration>--:--</itunes:duration>
        <enclosure url="https://cdn.example.com/ep-old.mp3" length="512" type="audio/mpeg" />
      </item>
    </channel></rss>
    """
    latest_ep = parse_podcast_rss_episode(archival_bad_rss, episode_index=0)
    assert latest_ep.audio_url == "https://cdn.example.com/ep-latest.mp3"
    assert latest_ep.duration_seconds == 150.0

    # Out-of-range episode_index -> InvalidMediaError; negative -> ValueError
    valid_one = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
      <enclosure url="https://cdn.example.com/ep1.mp3" length="512" type="audio/mpeg" />
    </item></channel></rss>
    """
    with pytest.raises(InvalidMediaError):
        parse_podcast_rss_episode(valid_one, episode_index=1)
    with pytest.raises(ValueError):
        parse_podcast_rss_episode(valid_one, episode_index=-1)


@pytest.mark.parametrize(
    ("audio_url", "fmt", "expected_suffix"),
    [
        ("https://cdn.example.com/episodes/ep01.mp3", "mp3", "ep01.mp3"),
        ("https://cdn.example.com/download?id=42", "mp3", ".mp3"),
        ("https://cdn.example.com/episodes/", "m4a", ".m4a"),
        ("https://cdn.example.com/..%2F..%2Fetc/passwd", "mp3", ".mp3"),
        ("https://cdn.example.com/audio/ep1.unknown", "wav", ".wav"),
    ],
)
def test_derive_safe_media_filename_sanitizes_untrusted_paths(
    audio_url: str, fmt: str, expected_suffix: str
) -> None:
    filename = derive_safe_media_filename(audio_url, fmt)
    assert validate_media_filename(filename) == filename
    assert filename.endswith(expected_suffix)


VALID_MP3_BYTES = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 128
PUBLIC_IP = "93.184.216.34"


def _mock_fetcher(handler: object, **kwargs: object) -> SafeHttpFetcher:
    return SafeHttpFetcher(transport=httpx.MockTransport(handler), **kwargs)  # type: ignore[arg-type]


def test_podcast_source_constructor_validates_arguments() -> None:
    valid = "https://feeds.example.com/show.xml"
    with pytest.raises(ValueError):
        PodcastSource(valid, max_size_bytes=0)
    with pytest.raises(ValueError):
        PodcastSource(valid, max_size_bytes=1024, episode_index=-1)
    with pytest.raises(ValueError):
        PodcastSource(valid, max_size_bytes=1024, timeout_seconds=math.nan)
    with pytest.raises(ValueError):
        PodcastSource(valid, max_size_bytes=1024, timeout_seconds=math.inf)
    with pytest.raises(ValueError):
        PodcastSource(valid, max_size_bytes=1024, io_timeout_seconds=0)
    with pytest.raises(ValueError):
        PodcastSource(valid, max_size_bytes=1024, max_rss_bytes=0)
    with pytest.raises(ValueError):
        PodcastSource(valid, max_size_bytes=1024, max_redirects=-1)
    with pytest.raises(InvalidMediaError):
        PodcastSource("http://127.0.0.1/show.xml", max_size_bytes=1024)


async def test_podcast_source_rss_with_length_downloads_audio_once() -> None:
    calls: list[tuple[str, str]] = []
    rss_xml = b"""<?xml version="1.0"?>
    <rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
      <channel><item>
        <title>Ep 1</title>
        <itunes:duration>03:00</itunes:duration>
        <enclosure url="https://cdn.example.com/audio/ep1.mp3" length="138" type="audio/mpeg" />
      </item></channel>
    </rss>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        if str(request.url) == "https://feeds.example.com/show.xml":
            if request.method == "HEAD":
                return httpx.Response(200, headers={"Content-Type": "application/rss+xml"})
            return httpx.Response(
                200, headers={"Content-Type": "application/rss+xml"}, content=rss_xml
            )
        if str(request.url) == "https://cdn.example.com/audio/ep1.mp3":
            return httpx.Response(
                200,
                headers={"Content-Type": "audio/mpeg", "Content-Length": str(len(VALID_MP3_BYTES))},
                content=VALID_MP3_BYTES,
            )
        return httpx.Response(404)

    source = PodcastSource(
        "https://feeds.example.com/show.xml",
        max_size_bytes=64 * 1024,
        fetcher=_mock_fetcher(handler),
    )
    meta = await source.get_metadata()
    assert meta.format == "mp3"
    assert meta.size_bytes == 138
    assert meta.duration_seconds == 180.0
    assert [c for c in calls if "cdn.example.com" in c[1]] == []

    media = await source.get_media()
    assert media.buffer == VALID_MP3_BYTES
    assert media.mime_type == "audio/mpeg"
    assert media.filename == "ep1.mp3"
    assert [c for c in calls if c == ("GET", "https://cdn.example.com/audio/ep1.mp3")] == [
        ("GET", "https://cdn.example.com/audio/ep1.mp3")
    ]
    assert [c for c in calls if c == ("GET", "https://feeds.example.com/show.xml")] == [
        ("GET", "https://feeds.example.com/show.xml")
    ]


async def test_podcast_source_rss_with_zero_length_uses_head_and_avoids_double_download() -> None:
    rss_xml = b"""<?xml version="1.0"?>
    <rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
      <channel><item>
        <itunes:duration>00:10</itunes:duration>
        <enclosure url="https://cdn.example.com/audio/ep0.mp3" length="0" type="audio/mpeg" />
      </item></channel>
    </rss>
    """

    # Subcase A: enclosure HEAD returns Content-Length
    calls_a: list[tuple[str, str]] = []

    def handler_a(request: httpx.Request) -> httpx.Response:
        calls_a.append((request.method, str(request.url)))
        if "feeds.example.com" in str(request.url):
            if request.method == "HEAD":
                return httpx.Response(200, headers={"Content-Type": "application/xml"})
            return httpx.Response(200, headers={"Content-Type": "application/xml"}, content=rss_xml)
        if request.method == "HEAD":
            return httpx.Response(
                200, headers={"Content-Type": "audio/mpeg", "Content-Length": "2048"}
            )
        return httpx.Response(200, headers={"Content-Type": "audio/mpeg"}, content=VALID_MP3_BYTES)

    source_a = PodcastSource(
        "https://feeds.example.com/show.xml",
        max_size_bytes=64 * 1024,
        fetcher=_mock_fetcher(handler_a),
    )
    meta_a = await source_a.get_metadata()
    assert meta_a.size_bytes == 2048
    assert ("GET", "https://cdn.example.com/audio/ep0.mp3") not in calls_a
    await source_a.get_media()
    assert calls_a.count(("GET", "https://cdn.example.com/audio/ep0.mp3")) == 1

    # Subcase B: enclosure HEAD returns 405 -> positive estimate <= max_size_bytes, still 1 GET
    calls_b: list[tuple[str, str]] = []

    def handler_b(request: httpx.Request) -> httpx.Response:
        calls_b.append((request.method, str(request.url)))
        if "feeds.example.com" in str(request.url):
            if request.method == "HEAD":
                return httpx.Response(405)
            return httpx.Response(
                200, headers={"Content-Type": "application/rss+xml"}, content=rss_xml
            )
        if request.method == "HEAD":
            return httpx.Response(405)
        return httpx.Response(200, headers={"Content-Type": "audio/mpeg"}, content=VALID_MP3_BYTES)

    source_b = PodcastSource(
        "https://feeds.example.com/show.xml",
        max_size_bytes=64 * 1024,
        fetcher=_mock_fetcher(handler_b),
    )
    meta_b = await source_b.get_metadata()
    assert 0 < meta_b.size_bytes <= 64 * 1024
    assert ("GET", "https://cdn.example.com/audio/ep0.mp3") not in calls_b
    await source_b.get_media()
    assert calls_b.count(("GET", "https://cdn.example.com/audio/ep0.mp3")) == 1


async def test_podcast_source_rss_rejects_oversized_enclosure_before_download() -> None:
    calls: list[tuple[str, str]] = []
    rss_xml = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
      <enclosure url="https://cdn.example.com/huge.mp3" length="999999" type="audio/mpeg" />
    </item></channel></rss>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        if request.method == "HEAD":
            return httpx.Response(200, headers={"Content-Type": "application/rss+xml"})
        return httpx.Response(200, headers={"Content-Type": "application/rss+xml"}, content=rss_xml)

    source = PodcastSource(
        "https://feeds.example.com/show.xml",
        max_size_bytes=1024,
        fetcher=_mock_fetcher(handler),
    )
    with pytest.raises(MediaTooLargeError):
        await source.get_metadata()
    assert [c for c in calls if "cdn.example.com" in c[1]] == []


async def test_podcast_source_direct_audio_head_and_405_fallback_never_double_download() -> None:
    # Subcase A: direct audio URL where HEAD works
    calls_a: list[tuple[str, str]] = []

    def handler_a(request: httpx.Request) -> httpx.Response:
        calls_a.append((request.method, str(request.url)))
        if request.method == "HEAD":
            return httpx.Response(
                200,
                headers={"Content-Type": "audio/mpeg", "Content-Length": str(len(VALID_MP3_BYTES))},
            )
        return httpx.Response(200, headers={"Content-Type": "audio/mpeg"}, content=VALID_MP3_BYTES)

    source_a = PodcastSource(
        "https://cdn.example.com/episodes/ep01.mp3",
        max_size_bytes=64 * 1024,
        fetcher=_mock_fetcher(handler_a),
    )
    meta_a = await source_a.get_metadata()
    assert meta_a.format == "mp3"
    assert meta_a.size_bytes == len(VALID_MP3_BYTES)
    assert calls_a == [("HEAD", "https://cdn.example.com/episodes/ep01.mp3")]

    media_a = await source_a.get_media()
    assert media_a.buffer == VALID_MP3_BYTES
    assert calls_a.count(("GET", "https://cdn.example.com/episodes/ep01.mp3")) == 1

    # Subcase B: direct audio URL where HEAD returns 405 -> probe_get reads only leading bytes
    class _CountingAudioStream(httpx.AsyncByteStream):
        def __init__(self, chunk_counter: list[int]) -> None:
            self._counter = chunk_counter

        async def __aiter__(self):  # type: ignore[no-untyped-def]
            self._counter[0] += 1
            yield VALID_MP3_BYTES
            for _ in range(10):
                self._counter[0] += 1
                yield b"\x00" * 1024

    chunk_counter = [0]

    def handler_b(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            return httpx.Response(405)
        return httpx.Response(
            200,
            headers={
                "Content-Type": "audio/mpeg",
                "Content-Length": str(len(VALID_MP3_BYTES) + 10 * 1024),
            },
            stream=_CountingAudioStream(chunk_counter),
        )

    source_b = PodcastSource(
        "https://cdn.example.com/episodes/ep02.mp3",
        max_size_bytes=64 * 1024,
        fetcher=_mock_fetcher(handler_b),
    )
    meta_b = await source_b.get_metadata()
    assert meta_b.format == "mp3"
    assert meta_b.size_bytes == len(VALID_MP3_BYTES) + 10 * 1024
    # Probe stopped once the 512-byte XML sniff window was filled (2 chunks, not all 11!)
    assert chunk_counter[0] == 2

    media_b = await source_b.get_media()
    assert len(media_b.buffer) == len(VALID_MP3_BYTES) + 10 * 1024
    assert chunk_counter[0] == 13


async def test_podcast_source_rejects_fake_audio_magic_bytes_and_empty_audio() -> None:
    def html_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            return httpx.Response(
                200, headers={"Content-Type": "audio/mpeg", "Content-Length": "32"}
            )
        return httpx.Response(
            200, headers={"Content-Type": "audio/mpeg"}, content=b"<html>not audio</html>"
        )

    source_html = PodcastSource(
        "https://cdn.example.com/fake.mp3",
        max_size_bytes=64 * 1024,
        fetcher=_mock_fetcher(html_handler),
    )
    await source_html.get_metadata()
    with pytest.raises(UnsupportedMediaFormatError):
        await source_html.get_media()

    def empty_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            return httpx.Response(200, headers={"Content-Type": "audio/mpeg"})
        return httpx.Response(200, headers={"Content-Type": "audio/mpeg"}, content=b"")

    source_empty = PodcastSource(
        "https://cdn.example.com/empty.mp3",
        max_size_bytes=64 * 1024,
        fetcher=_mock_fetcher(empty_handler),
    )
    await source_empty.get_metadata()
    with pytest.raises(InvalidMediaError):
        await source_empty.get_media()


async def test_podcast_source_concurrent_get_metadata_fetches_rss_once() -> None:
    rss_get_count = 0
    rss_xml = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
      <enclosure url="https://cdn.example.com/ep1.mp3" length="512" type="audio/mpeg" />
    </item></channel></rss>
    """

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal rss_get_count
        await asyncio.sleep(0.02)
        if request.method == "HEAD":
            return httpx.Response(200, headers={"Content-Type": "application/rss+xml"})
        rss_get_count += 1
        return httpx.Response(200, headers={"Content-Type": "application/rss+xml"}, content=rss_xml)

    source = PodcastSource(
        "https://feeds.example.com/show.xml",
        max_size_bytes=64 * 1024,
        fetcher=_mock_fetcher(handler),
    )
    m1, m2 = await asyncio.gather(source.get_metadata(), source.get_metadata())
    assert m1 == m2
    assert rss_get_count == 1


async def test_podcast_source_real_ssrf_proxy_blocks_enclosure_dns_rebinding_and_redirect() -> None:
    rss_rebind = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
      <enclosure url="http://rebind-audio.example.com/ep.mp3" length="138" type="audio/mpeg" />
    </item></channel></rss>
    """
    rss_redirect = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
      <enclosure url="http://feeds.example.com/redir-to-metadata.mp3" length="138" type="audio/mpeg" />
    </item></channel></rss>
    """

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw = await reader.readuntil(b"\r\n\r\n")
            method, path, _ = raw.decode("iso-8859-1").split("\r\n")[0].split(" ", 2)
            if path == "/rebind.xml":
                body = b"" if method == "HEAD" else rss_rebind
                resp = (
                    f"HTTP/1.1 200 OK\r\nContent-Type: application/rss+xml\r\nContent-Length: {len(rss_rebind)}\r\nConnection: close\r\n\r\n"
                ).encode("ascii") + body
            elif path == "/redirect.xml":
                body = b"" if method == "HEAD" else rss_redirect
                resp = (
                    f"HTTP/1.1 200 OK\r\nContent-Type: application/rss+xml\r\nContent-Length: {len(rss_redirect)}\r\nConnection: close\r\n\r\n"
                ).encode("ascii") + body
            elif path == "/redir-to-metadata.mp3":
                resp = b"HTTP/1.1 302 Found\r\nLocation: http://169.254.169.254/latest/meta-data/\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            else:
                resp = b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            writer.write(resp)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = int(server.sockets[0].getsockname()[1])
    try:

        async def fake_resolve(host: str, _port: int) -> list[str]:
            if host == "rebind-audio.example.com":
                return ["127.0.0.1"]
            return [PUBLIC_IP]

        async def fake_dial(
            _ip: str, _port: int
        ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
            return await asyncio.open_connection("127.0.0.1", port)

        fetcher = SafeHttpFetcher(
            timeout_seconds=5.0,
            io_timeout_seconds=5.0,
            resolve=fake_resolve,
            dial=fake_dial,
        )

        # Case 1: public RSS points to enclosure hostname resolving to 127.0.0.1
        src_rebind = PodcastSource(
            "http://feeds.example.com/rebind.xml",
            max_size_bytes=64 * 1024,
            fetcher=fetcher,
        )
        await src_rebind.get_metadata()
        with pytest.raises(InvalidMediaError, match="The media URL is not allowed"):
            await src_rebind.get_media()

        # Case 2: public RSS points to enclosure URL that 302-redirects to 169.254.169.254
        src_redir = PodcastSource(
            "http://feeds.example.com/redirect.xml",
            max_size_bytes=64 * 1024,
            fetcher=fetcher,
        )
        await src_redir.get_metadata()
        with pytest.raises(InvalidMediaError, match="The media URL is not allowed"):
            await src_redir.get_media()
    finally:
        server.close()
        await server.wait_closed()


async def test_podcast_source_works_end_to_end_with_ingestion_media_preparer(
    tmp_path: Path,
) -> None:
    """Prove Open/Closed: SourceType.PODCAST runs through Factory, Template, and Preparer."""
    audio_gets = 0
    rss_xml = b"""<?xml version="1.0"?>
    <rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
      <channel><item>
        <title>Daily English</title>
        <itunes:duration>01:00</itunes:duration>
        <enclosure url="https://cdn.example.com/ep1.mp3" length="0" type="audio/mpeg" />
      </item></channel>
    </rss>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal audio_gets
        if "feeds.example.com" in str(request.url):
            if request.method == "HEAD":
                return httpx.Response(200, headers={"Content-Type": "application/rss+xml"})
            return httpx.Response(
                200, headers={"Content-Type": "application/rss+xml"}, content=rss_xml
            )
        if request.method == "HEAD":
            return httpx.Response(
                200,
                headers={"Content-Type": "audio/mpeg", "Content-Length": str(len(VALID_MP3_BYTES))},
            )
        audio_gets += 1
        return httpx.Response(200, headers={"Content-Type": "audio/mpeg"}, content=VALID_MP3_BYTES)

    factory = MediaSourceFactory()
    factory.register(
        SourceType.PODCAST,
        lambda url: PodcastSource(url, max_size_bytes=64 * 1024, fetcher=_mock_fetcher(handler)),
    )
    processor = FakeAudioProcessor(duration_seconds=60.0)
    template = StandardMediaIngestion(processor, max_size_bytes=64 * 1024)

    async def public_resolve(_host: str) -> list[str]:
        return [PUBLIC_IP]

    preparer = IngestionMediaPreparer(factory, template, tmp_path, resolve=public_resolve)
    lesson = Lesson.create(
        owner_id=uuid.uuid4(),
        title="Podcast Lesson",
        source_type=SourceType.PODCAST,
        media_path="https://feeds.example.com/show.xml",
        language="en",
    )

    prepared = await preparer.prepare(lesson)
    assert prepared.duration_seconds == 60.0
    assert prepared.audio.mime_type == "audio/wav"
    assert audio_gets == 1
    assert len(processor.extract_calls) == 1

    # Confirm the real composition root also registers SourceType.PODCAST
    settings = Settings(
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
        max_upload_size_mb=1,
    )
    real_factory = get_media_source_factory(settings)
    assert real_factory.is_registered(SourceType.PODCAST)


async def test_podcast_source_errors_map_correctly_in_ingestion_media_preparer(
    tmp_path: Path,
) -> None:
    async def public_resolve(_host: str) -> list[str]:
        return [PUBLIC_IP]

    def make_preparer(handler: object) -> IngestionMediaPreparer:
        factory = MediaSourceFactory()
        factory.register(
            SourceType.PODCAST,
            lambda url: PodcastSource(url, max_size_bytes=1024, fetcher=_mock_fetcher(handler)),
        )
        template = StandardMediaIngestion(FakeAudioProcessor(), max_size_bytes=1024)
        return IngestionMediaPreparer(factory, template, tmp_path, resolve=public_resolve)

    lesson = Lesson.create(
        owner_id=uuid.uuid4(),
        title="Podcast Lesson",
        source_type=SourceType.PODCAST,
        media_path="https://feeds.example.com/show.xml",
        language="en",
    )

    # Transient upstream 503 -> permanent=False
    transient_preparer = make_preparer(lambda _req: httpx.Response(503))
    with pytest.raises(MediaPreparationError) as caught_transient:
        await transient_preparer.prepare(lesson)
    assert caught_transient.value.permanent is False

    # Permanent XXE feed -> permanent=True, URL not leaked
    xxe_payload = (
        b'<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY x SYSTEM "file:///etc/passwd">]><rss/>'
    )

    def xxe_handler(req: httpx.Request) -> httpx.Response:
        if req.method == "HEAD":
            return httpx.Response(200, headers={"Content-Type": "application/rss+xml"})
        return httpx.Response(
            200, headers={"Content-Type": "application/rss+xml"}, content=xxe_payload
        )

    permanent_preparer = make_preparer(xxe_handler)
    with pytest.raises(MediaPreparationError) as caught_permanent:
        await permanent_preparer.prepare(lesson)
    assert caught_permanent.value.permanent is True
    assert "INVALID_MEDIA" in str(caught_permanent.value)
    assert "feeds.example.com" not in str(caught_permanent.value)


async def test_podcast_source_handles_huge_duration_overflow_leading_whitespace_xml_and_total_timeout() -> (
    None
):
    from app.domain.exceptions import MediaDownloadError

    # 1. Huge finite duration (25-digit seconds) with length="0" + HEAD 405 must NOT overflow
    huge_dur_rss = b"""<?xml version="1.0"?>
    <rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel><item>
      <itunes:duration>9999999999999999999999999</itunes:duration>
      <enclosure url="https://cdn.example.com/ep.mp3" length="0" type="audio/mpeg" />
    </item></channel></rss>
    """

    def huge_dur_handler(req: httpx.Request) -> httpx.Response:
        if "feeds.example.com" in str(req.url):
            if req.method == "HEAD":
                return httpx.Response(405)
            return httpx.Response(
                200, headers={"Content-Type": "application/rss+xml"}, content=huge_dur_rss
            )
        return httpx.Response(405)

    src_huge = PodcastSource(
        "https://feeds.example.com/huge-dur.xml",
        max_size_bytes=64 * 1024,
        fetcher=_mock_fetcher(huge_dur_handler),
    )
    meta_huge = await src_huge.get_metadata()
    assert meta_huge.size_bytes == 64 * 1024

    # 2. RSS served with HEAD 405 + text/plain + >20 bytes leading whitespace & XML comment
    padded_rss = (
        b"\xef\xbb\xbf"
        + b"   \n\t   \n   "
        + b"<!-- generated by wordpress podcast plugin -->\n"
        + b'<rss version="2.0"><channel><item>'
        + b'<enclosure url="https://cdn.example.com/ep.mp3" length="512" type="audio/mpeg" />'
        + b"</item></channel></rss>"
    )

    def padded_handler(req: httpx.Request) -> httpx.Response:
        if req.method == "HEAD":
            return httpx.Response(405)
        return httpx.Response(200, headers={"Content-Type": "text/plain"}, content=padded_rss)

    src_padded = PodcastSource(
        "https://feeds.example.com/padded",
        max_size_bytes=64 * 1024,
        fetcher=_mock_fetcher(padded_handler),
    )
    meta_padded = await src_padded.get_metadata()
    assert meta_padded.format == "mp3"
    assert meta_padded.size_bytes == 512

    # 3. Total wall-clock timeout across sequential calls inside get_metadata()
    #    Each of the 3 calls sleeps 0.12s (< 0.25s individually), total 0.36s > timeout_seconds=0.25s
    zero_len_rss = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
      <enclosure url="https://cdn.example.com/ep.mp3" length="0" type="audio/mpeg" />
    </item></channel></rss>
    """

    async def slow_multi_step_handler(req: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.12)
        if "feeds.example.com" in str(req.url):
            if req.method == "HEAD":
                return httpx.Response(200, headers={"Content-Type": "application/rss+xml"})
            return httpx.Response(
                200, headers={"Content-Type": "application/rss+xml"}, content=zero_len_rss
            )
        return httpx.Response(200, headers={"Content-Type": "audio/mpeg", "Content-Length": "512"})

    src_slow = PodcastSource(
        "https://feeds.example.com/slow.xml",
        max_size_bytes=64 * 1024,
        timeout_seconds=0.25,
        io_timeout_seconds=1.0,
        fetcher=_mock_fetcher(
            slow_multi_step_handler, timeout_seconds=0.25, io_timeout_seconds=1.0
        ),
    )
    with pytest.raises(MediaDownloadError):
        await src_slow.get_metadata()


async def test_podcast_source_rejects_206_partial_content_on_audio_and_feed() -> None:
    from app.domain.exceptions import MediaDownloadError

    rss_xml = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
      <enclosure url="https://cdn.example.com/ep1.mp3" length="138" type="audio/mpeg" />
    </item></channel></rss>
    """

    def partial_audio_handler(req: httpx.Request) -> httpx.Response:
        if "feeds.example.com" in str(req.url):
            if req.method == "HEAD":
                return httpx.Response(200, headers={"Content-Type": "application/rss+xml"})
            return httpx.Response(
                200, headers={"Content-Type": "application/rss+xml"}, content=rss_xml
            )
        return httpx.Response(
            206,
            headers={"Content-Type": "audio/mpeg", "Content-Range": "bytes 0-15/138"},
            content=VALID_MP3_BYTES[:16],
        )

    source = PodcastSource(
        "https://feeds.example.com/show.xml",
        max_size_bytes=64 * 1024,
        fetcher=_mock_fetcher(partial_audio_handler),
    )
    await source.get_metadata()
    with pytest.raises(MediaDownloadError, match="HTTP 206"):
        await source.get_media()

    def partial_direct_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            206,
            headers={"Content-Type": "audio/mpeg", "Content-Range": "bytes 0-15/138"},
            content=VALID_MP3_BYTES[:16],
        )

    direct_source = PodcastSource(
        "https://cdn.example.com/ep1.mp3",
        max_size_bytes=64 * 1024,
        fetcher=_mock_fetcher(partial_direct_handler),
    )
    with pytest.raises(MediaDownloadError, match="HTTP 206"):
        await direct_source.get_metadata()


@pytest.mark.parametrize(
    "hostile_xml",
    [
        b'<?xml version="1.0" encoding="nonexistent-enc-xyz"?><rss/>',
        b'<?xml version="1.0" encoding="base64"?><rss/>',
        b'<?xml version="1.0" encoding="shift_jis"?><rss>\xff\xff</rss>',
        b'<?xml version="1.0" encoding="punycode"?><rss/>',
        "\ud800<rss/>",
    ],
)
def test_parse_podcast_rss_episode_maps_hostile_xml_encodings_to_invalid_media(
    hostile_xml: bytes | str,
) -> None:
    """C2: unknown/non-text/multi-byte XML encodings and lone surrogates raise InvalidMediaError."""
    with pytest.raises(InvalidMediaError):
        parse_podcast_rss_episode(hostile_xml)


async def test_podcast_source_direct_audio_head_405_succeeds_when_chunk_exceeds_max_rss_bytes() -> (
    None
):
    """I4: direct MP3 larger than max_rss_bytes still succeeds when HEAD returns 405."""
    audio_bytes = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 4096

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "HEAD":
            return httpx.Response(405)
        return httpx.Response(
            200,
            headers={"Content-Type": "audio/mpeg", "Content-Length": str(len(audio_bytes))},
            content=audio_bytes,
        )

    source = PodcastSource(
        "https://cdn.example.com/ep-big.mp3",
        max_size_bytes=64 * 1024,
        max_rss_bytes=1024,
        fetcher=_mock_fetcher(handler),
    )
    meta = await source.get_metadata()
    assert meta.format == "mp3"
    assert meta.size_bytes == len(audio_bytes)
    media = await source.get_media()
    assert media.buffer == audio_bytes


async def test_podcast_source_head_200_text_html_falls_through_to_probe_get_and_fails_closed_on_real_html() -> (
    None
):
    """HEAD 200 with text/html falls through to probe_get to sniff real bytes; real HTML fails closed."""
    rss_xml = b"""<?xml version="1.0"?>
    <rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel><item>
      <itunes:duration>00:30</itunes:duration>
      <enclosure url="https://cdn.example.com/ep1.mp3" length="138" type="audio/mpeg" />
    </item></channel></rss>
    """

    def mislabeled_rss_handler(req: httpx.Request) -> httpx.Response:
        if "feeds.example.com" in str(req.url):
            if req.method == "HEAD":
                return httpx.Response(200, headers={"Content-Type": "text/html; charset=utf-8"})
            return httpx.Response(
                200, headers={"Content-Type": "text/html; charset=utf-8"}, content=rss_xml
            )
        return httpx.Response(200, headers={"Content-Type": "audio/mpeg"}, content=VALID_MP3_BYTES)

    source_rss = PodcastSource(
        "https://feeds.example.com/show",
        max_size_bytes=64 * 1024,
        fetcher=_mock_fetcher(mislabeled_rss_handler),
    )
    meta = await source_rss.get_metadata()
    assert meta.format == "mp3"
    assert meta.size_bytes == 138
    assert meta.duration_seconds == 30.0
    media = await source_rss.get_media()
    assert media.buffer == VALID_MP3_BYTES

    for html_body in (
        b"<html><body>Not a podcast</body></html>",
        b"<!DOCTYPE html><html><body>Landing page</body></html>",
    ):

        def real_html_handler(req: httpx.Request, body: bytes = html_body) -> httpx.Response:
            if req.method == "HEAD":
                return httpx.Response(200, headers={"Content-Type": "text/html"})
            return httpx.Response(200, headers={"Content-Type": "text/html"}, content=body)

        source_html = PodcastSource(
            "https://feeds.example.com/page",
            max_size_bytes=64 * 1024,
            fetcher=_mock_fetcher(real_html_handler),
        )
        with pytest.raises(UnsupportedMediaFormatError):
            await source_html.get_metadata()


async def test_podcast_source_enclosure_head_download_error_falls_back_to_duration_estimate() -> (
    None
):
    """Transient MediaDownloadError on enclosure HEAD falls back to duration estimate; permanent errors propagate."""
    rss_xml = b"""<?xml version="1.0"?>
    <rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel><item>
      <itunes:duration>00:10</itunes:duration>
      <enclosure url="https://cdn.example.com/ep0.mp3" length="0" type="audio/mpeg" />
    </item></channel></rss>
    """

    # Subcase A: enclosure HEAD returns 503 (MediaDownloadError) -> fallback to duration estimate
    def head_503_handler(req: httpx.Request) -> httpx.Response:
        if "feeds.example.com" in str(req.url):
            if req.method == "HEAD":
                return httpx.Response(200, headers={"Content-Type": "application/rss+xml"})
            return httpx.Response(
                200, headers={"Content-Type": "application/rss+xml"}, content=rss_xml
            )
        if req.method == "HEAD":
            return httpx.Response(503)
        return httpx.Response(200, headers={"Content-Type": "audio/mpeg"}, content=VALID_MP3_BYTES)

    source_503 = PodcastSource(
        "https://feeds.example.com/show.xml",
        max_size_bytes=512 * 1024,
        fetcher=_mock_fetcher(head_503_handler),
    )
    meta = await source_503.get_metadata()
    assert meta.size_bytes == 10 * 16_000
    assert meta.duration_seconds == 10.0
    media = await source_503.get_media()
    assert media.buffer == VALID_MP3_BYTES

    # Subcase B: enclosure HEAD returns 404 (InvalidMediaError) -> must propagate
    def head_404_handler(req: httpx.Request) -> httpx.Response:
        if "feeds.example.com" in str(req.url):
            if req.method == "HEAD":
                return httpx.Response(200, headers={"Content-Type": "application/rss+xml"})
            return httpx.Response(
                200, headers={"Content-Type": "application/rss+xml"}, content=rss_xml
            )
        return httpx.Response(404)

    source_404 = PodcastSource(
        "https://feeds.example.com/show.xml",
        max_size_bytes=512 * 1024,
        fetcher=_mock_fetcher(head_404_handler),
    )
    with pytest.raises(InvalidMediaError):
        await source_404.get_metadata()

    # Subcase C: enclosure HEAD returns 200 with Content-Length > max_size_bytes -> MediaTooLargeError
    def head_too_large_handler(req: httpx.Request) -> httpx.Response:
        if "feeds.example.com" in str(req.url):
            if req.method == "HEAD":
                return httpx.Response(200, headers={"Content-Type": "application/rss+xml"})
            return httpx.Response(
                200, headers={"Content-Type": "application/rss+xml"}, content=rss_xml
            )
        return httpx.Response(
            200, headers={"Content-Type": "audio/mpeg", "Content-Length": "999999"}
        )

    source_large = PodcastSource(
        "https://feeds.example.com/show.xml",
        max_size_bytes=1024,
        fetcher=_mock_fetcher(head_too_large_handler),
    )
    with pytest.raises(MediaTooLargeError):
        await source_large.get_metadata()
