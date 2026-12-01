"""Unit tests for YouTubeSource, YtDlpAdapter, and CaptionAdapter."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app.api.middleware.error_handlers import STATUS_BY_ERROR
from app.application.factory import MediaSourceFactory
from app.container import get_media_source_factory
from app.domain.exceptions import (
    CaptionUnavailableError,
    InvalidMediaError,
    MediaDownloadError,
)
from app.domain.ports.caption import CaptionPort
from app.domain.ports.downloader import DownloaderPort
from app.domain.value_objects.source_type import SourceType
from app.infrastructure.adapters.caption_adapter import CaptionAdapter, parse_vtt_captions
from app.infrastructure.adapters.sources.youtube_source import (
    YouTubeMediaIngestion,
    YouTubeSource,
    extract_youtube_video_id,
)
from app.infrastructure.adapters.ytdlp_adapter import YtDlpAdapter
from app.infrastructure.config.settings import Settings
from tests.fakes.fake_audio_processor import FakeAudioProcessor
from tests.fakes.fake_downloader import FakeCaptionProvider, FakeDownloader

TEST_MAX_SIZE_BYTES = 50 * 1024 * 1024


class _FakeProcess:
    def __init__(
        self,
        returncode: int,
        stdout: bytes = b"",
        stderr: bytes = b"",
        *,
        hang: bool = False,
    ) -> None:
        self.returncode = returncode
        self._stdout = stdout
        self._stderr = stderr
        self._hang = hang
        self.killed = False

    def kill(self) -> None:
        self.killed = True
        self._hang = False

    async def communicate(self) -> tuple[bytes, bytes]:
        if self._hang:
            await asyncio.sleep(10)
        return self._stdout, self._stderr


def test_youtube_exceptions_expose_error_codes_and_http_statuses() -> None:
    assert MediaDownloadError.code == "MEDIA_DOWNLOAD_ERROR"
    assert CaptionUnavailableError.code == "CAPTION_UNAVAILABLE"
    assert STATUS_BY_ERROR[MediaDownloadError] == 502
    assert STATUS_BY_ERROR[CaptionUnavailableError] == 502


@pytest.mark.parametrize(
    ("url", "expected_id"),
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://youtube.com/watch?v=dQw4w9WgXcQ&t=42s", "dQw4w9WgXcQ"),
        ("https://youtu.be/dQw4w9WgXcQ?si=123", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/shorts/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/embed/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ],
)
def test_extract_youtube_video_id_accepts_valid_urls(url: str, expected_id: str) -> None:
    assert extract_youtube_video_id(url) == expected_id


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "ftp://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://vimeo.com/123456789",
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/playlist?list=PL12345",
    ],
)
def test_extract_youtube_video_id_rejects_invalid_urls(bad_url: str) -> None:
    with pytest.raises(InvalidMediaError):
        extract_youtube_video_id(bad_url)


def test_youtube_source_fetches_media_metadata_and_captions() -> None:
    downloader = FakeDownloader(duration_seconds=95.0)
    captions = FakeCaptionProvider.with_sample_english_track()
    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    assert isinstance(downloader, DownloaderPort)
    assert isinstance(captions, CaptionPort)

    source = YouTubeSource(url, downloader, caption_port=captions)
    assert source.video_id == "dQw4w9WgXcQ"

    meta = asyncio.run(source.get_metadata())
    media = asyncio.run(source.get_media())
    track = asyncio.run(source.get_captions(language="en"))

    assert meta.duration_seconds == 95.0
    assert media.filename == "youtube_audio.mp3"
    assert track is not None
    assert len(track.segments) == 2
    assert downloader.metadata_urls == [url]
    assert downloader.download_urls == [url]
    assert captions.requests == [(url, "en")]


def test_youtube_source_works_with_factory_and_template_method() -> None:
    downloader = FakeDownloader(duration_seconds=60.0)
    processor = FakeAudioProcessor(duration_seconds=60.0)

    factory = MediaSourceFactory()
    factory.register(SourceType.YOUTUBE, lambda url: YouTubeSource(url, downloader))

    source = factory.create(SourceType.YOUTUBE, url="https://youtu.be/dQw4w9WgXcQ")
    pipeline = YouTubeMediaIngestion(processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    ingested = asyncio.run(pipeline.ingest(source))
    assert ingested.metadata.duration_seconds == 60.0
    assert ingested.processed_audio.sample_rate == 16_000
    assert len(processor.extract_calls) == 1


def test_container_wires_youtube_source_in_factory() -> None:
    settings = Settings(database_url="postgresql+asyncpg://test:test@localhost:5432/test")
    downloader = FakeDownloader()
    captions = FakeCaptionProvider()
    factory = get_media_source_factory(
        settings=settings,
        downloader=downloader,
        caption_port=captions,
    )

    assert factory.is_registered(SourceType.YOUTUBE)
    source = factory.create(SourceType.YOUTUBE, url="https://youtu.be/dQw4w9WgXcQ")
    assert isinstance(source, YouTubeSource)
    assert source.video_id == "dQw4w9WgXcQ"


def test_parse_vtt_captions_extracts_clean_timed_segments() -> None:
    sample_vtt = """WEBVTT
Kind: captions
Language: en

00:00:01.000 --> 00:00:03.250
<c>Hello</c> everyone!

00:00:03.500 --> 00:00:06.000
Welcome to the dictation practice.
"""
    track = parse_vtt_captions(sample_vtt, language="en")

    assert track.language == "en"
    assert len(track.segments) == 2
    assert track.segments[0].text == "Hello everyone!"
    assert track.segments[0].start_seconds == pytest.approx(1.0)
    assert track.segments[0].end_seconds == pytest.approx(3.25)
    assert track.segments[1].text == "Welcome to the dictation practice."


def test_caption_adapter_fetches_and_parses_vtt(monkeypatch: pytest.MonkeyPatch) -> None:
    sample_vtt = "WEBVTT\n\n00:00:00.500 --> 00:00:02.000\nTesting captions.\n"

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        out_idx = args.index("-o") + 1
        out_dir = Path(args[out_idx]).parent
        (out_dir / "sub.en.vtt").write_text(sample_vtt, encoding="utf-8")
        return _FakeProcess(returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = CaptionAdapter()
    track = asyncio.run(adapter.fetch_captions("https://youtu.be/dQw4w9WgXcQ", language="en"))

    assert track is not None
    assert len(track.segments) == 1
    assert track.segments[0].text == "Testing captions."


def test_caption_adapter_returns_none_when_no_subtitles_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return _FakeProcess(returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = CaptionAdapter()
    track = asyncio.run(adapter.fetch_captions("https://youtu.be/dQw4w9WgXcQ"))
    assert track is None


def test_caption_adapter_raises_sanitized_error_when_binary_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def missing_exec(*args: str, **kwargs: object) -> _FakeProcess:
        raise FileNotFoundError("yt-dlp missing")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", missing_exec)

    adapter = CaptionAdapter(ytdlp_bin="missing-ytdlp")
    with pytest.raises(CaptionUnavailableError, match="unavailable") as exc_info:
        asyncio.run(adapter.fetch_captions("https://youtu.be/dQw4w9WgXcQ"))
    assert exc_info.value.code == "CAPTION_UNAVAILABLE"
    assert "missing-ytdlp" not in str(exc_info.value)


def test_ytdlp_adapter_fetch_metadata_and_download_audio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if "--dump-single-json" in args:
            payload = json.dumps({"duration": 84.5, "filesize": 1_200_000, "ext": "m4a"})
            return _FakeProcess(returncode=0, stdout=payload.encode("utf-8"))
        out_idx = args.index("-o") + 1
        out_dir = Path(args[out_idx]).parent
        (out_dir / "audio.mp3").write_bytes(b"ID3\x04\x00\x00\x00\x00\x00\x00downloaded")
        return _FakeProcess(returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = YtDlpAdapter()
    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    meta = asyncio.run(adapter.fetch_metadata(url))
    media = asyncio.run(adapter.download_audio(url))

    assert meta.duration_seconds == pytest.approx(84.5)
    assert meta.size_bytes == 1_200_000
    assert meta.format == "m4a"
    assert media.filename == "audio.mp3"
    assert media.mime_type == "audio/mpeg"
    assert media.buffer.startswith(b"ID3")


def test_ytdlp_adapter_raises_sanitized_error_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    async def failing_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return _FakeProcess(returncode=1, stderr=b"/tmp/internal/yt: Video unavailable")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", failing_exec)

    adapter = YtDlpAdapter()
    with pytest.raises(MediaDownloadError, match="Media download failed") as exc_info:
        asyncio.run(adapter.fetch_metadata("https://youtu.be/dQw4w9WgXcQ"))
    assert exc_info.value.code == "MEDIA_DOWNLOAD_ERROR"
    assert "/tmp/internal" not in str(exc_info.value)
