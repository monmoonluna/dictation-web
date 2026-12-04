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
    MediaTooLargeError,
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
        ("https://youtube.com/watch?v=dQw4w9WgXcQ&list=PL12345&t=42s", "dQw4w9WgXcQ"),
        ("https://youtu.be/dQw4w9WgXcQ?si=123", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/shorts/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/embed/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/live/dQw4w9WgXcQ?si=xyz", "dQw4w9WgXcQ"),
    ],
)
def test_extract_youtube_video_id_accepts_valid_urls(url: str, expected_id: str) -> None:
    assert extract_youtube_video_id(url) == expected_id


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "-o/tmp/pwn",
        "file:///etc/passwd",
        "ftp://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "http://127.0.0.1/watch?v=dQw4w9WgXcQ",
        "http://169.254.169.254/latest/meta-data/",
        "https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ",
        "https://vimeo.com/123456789",
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/playlist?list=PL12345",
    ],
)
def test_extract_youtube_video_id_rejects_invalid_and_ssrf_urls(bad_url: str) -> None:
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
    assert ingested.duration_seconds == 60.0
    assert ingested.source_format == "mp3"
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


def test_parse_vtt_captions_decodes_html_entities_and_deduplicates_lines() -> None:
    sample_vtt = """WEBVTT
Kind: captions
Language: en

00:00:01.000 --> 00:00:03.250
<c>Rock &amp; Roll</c> — it&#39;s &quot;great&quot;!

00:00:03.250 --> 00:00:04.000
Rock &amp; Roll — it&#39;s &quot;great&quot;!

00:00:04.500 --> 00:00:06.000
Welcome to the dictation practice.
"""
    track = parse_vtt_captions(sample_vtt, language="en")

    assert track.language == "en"
    assert len(track.segments) == 2
    assert track.segments[0].text == 'Rock & Roll — it\'s "great"!'
    assert track.segments[0].start_seconds == pytest.approx(1.0)
    assert track.segments[0].end_seconds == pytest.approx(3.25)
    assert track.segments[1].text == "Welcome to the dictation practice."


def test_caption_adapter_prefers_manual_over_auto_captions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sample_vtt = "WEBVTT\n\n00:00:00.500 --> 00:00:02.000\nManual captions.\n"
    recorded_cmds: list[tuple[str, ...]] = []

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_cmds.append(args)
        if "--write-subs" in args:
            out_idx = args.index("-o") + 1
            out_dir = Path(args[out_idx]).parent
            (out_dir / "sub.en.vtt").write_text(sample_vtt, encoding="utf-8")
        return _FakeProcess(returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = CaptionAdapter(base_backoff_seconds=0.0)
    track = asyncio.run(adapter.fetch_captions("https://youtu.be/dQw4w9WgXcQ", language="en"))

    assert track is not None
    assert track.is_auto_generated is False
    assert track.segments[0].text == "Manual captions."
    assert len(recorded_cmds) == 1
    assert "--" in recorded_cmds[0]


def test_caption_adapter_falls_back_to_auto_captions_and_marks_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    auto_vtt = "WEBVTT\n\n00:00:00.500 --> 00:00:02.000\nAuto captions.\n"

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if "--write-auto-subs" in args:
            out_idx = args.index("-o") + 1
            out_dir = Path(args[out_idx]).parent
            (out_dir / "sub.en.vtt").write_text(auto_vtt, encoding="utf-8")
        return _FakeProcess(returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = CaptionAdapter(base_backoff_seconds=0.0)
    track = asyncio.run(adapter.fetch_captions("https://youtu.be/dQw4w9WgXcQ", language="en"))

    assert track is not None
    assert track.is_auto_generated is True
    assert track.segments[0].text == "Auto captions."


def test_caption_adapter_returns_none_when_no_subtitles_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return _FakeProcess(returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = CaptionAdapter(base_backoff_seconds=0.0)
    track = asyncio.run(adapter.fetch_captions("https://youtu.be/dQw4w9WgXcQ"))
    assert track is None


def test_caption_adapter_raises_sanitized_error_when_binary_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def missing_exec(*args: str, **kwargs: object) -> _FakeProcess:
        raise FileNotFoundError("yt-dlp missing")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", missing_exec)

    adapter = CaptionAdapter(ytdlp_bin="missing-ytdlp", base_backoff_seconds=0.0)
    with pytest.raises(CaptionUnavailableError, match="unavailable") as exc_info:
        asyncio.run(adapter.fetch_captions("https://youtu.be/dQw4w9WgXcQ"))
    assert exc_info.value.code == "CAPTION_UNAVAILABLE"
    assert "missing-ytdlp" not in str(exc_info.value)


def test_ytdlp_adapter_fetch_metadata_and_download_audio_enforces_max_size(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_cmds: list[tuple[str, ...]] = []

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_cmds.append(args)
        if "--dump-single-json" in args:
            payload = json.dumps({"duration": 84.5, "filesize": 1_200_000, "ext": "m4a"})
            return _FakeProcess(returncode=0, stdout=payload.encode("utf-8"))
        out_idx = args.index("-o") + 1
        out_dir = Path(args[out_idx]).parent
        (out_dir / "audio.mp3").write_bytes(b"ID3\x04\x00\x00\x00\x00\x00\x00downloaded")
        return _FakeProcess(returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = YtDlpAdapter(max_size_bytes=1024, base_backoff_seconds=0.0)
    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    meta = asyncio.run(adapter.fetch_metadata(url))
    media = asyncio.run(adapter.download_audio(url))

    assert meta.duration_seconds == pytest.approx(84.5)
    assert meta.size_bytes == 1_200_000
    assert meta.format == "m4a"
    assert media.filename == "audio.mp3"
    assert media.mime_type == "audio/mpeg"
    assert media.buffer.startswith(b"ID3")
    assert "--" in recorded_cmds[0]
    assert "--max-filesize" in recorded_cmds[1]


def test_ytdlp_adapter_rejects_downloaded_file_exceeding_max_size(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        out_idx = args.index("-o") + 1
        out_dir = Path(args[out_idx]).parent
        (out_dir / "audio.mp3").write_bytes(b"ID3" + b"x" * 100)
        return _FakeProcess(returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = YtDlpAdapter(max_size_bytes=20, base_backoff_seconds=0.0)
    with pytest.raises(MediaTooLargeError, match="exceeds limit") as exc_info:
        asyncio.run(adapter.download_audio("https://youtu.be/dQw4w9WgXcQ"))
    assert exc_info.value.code == "MEDIA_TOO_LARGE"


def test_ytdlp_adapter_retries_http_429_and_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = 0

    async def flaky_exec(*args: str, **kwargs: object) -> _FakeProcess:
        nonlocal attempts
        attempts += 1
        if attempts < 2:
            return _FakeProcess(returncode=1, stderr=b"ERROR: HTTP Error 429: Too Many Requests")
        payload = json.dumps({"duration": 40.0, "filesize": 500_000, "ext": "mp3"})
        return _FakeProcess(returncode=0, stdout=payload.encode("utf-8"))

    monkeypatch.setattr(asyncio, "create_subprocess_exec", flaky_exec)

    adapter = YtDlpAdapter(max_retries=2, base_backoff_seconds=0.0)
    meta = asyncio.run(adapter.fetch_metadata("https://youtu.be/dQw4w9WgXcQ"))
    assert attempts == 2
    assert meta.duration_seconds == pytest.approx(40.0)


def test_ytdlp_adapter_raises_rate_limit_message_after_exhausting_429_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0

    async def always_429(*args: str, **kwargs: object) -> _FakeProcess:
        nonlocal attempts
        attempts += 1
        return _FakeProcess(returncode=1, stderr=b"HTTP Error 429: Too Many Requests")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", always_429)

    adapter = YtDlpAdapter(max_retries=2, base_backoff_seconds=0.0)
    with pytest.raises(MediaDownloadError, match="rate-limiting") as exc_info:
        asyncio.run(adapter.fetch_metadata("https://youtu.be/dQw4w9WgXcQ"))
    assert attempts == 3
    assert exc_info.value.code == "MEDIA_DOWNLOAD_ERROR"


def test_ytdlp_adapter_raises_sanitized_error_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    async def failing_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return _FakeProcess(returncode=1, stderr=b"/tmp/internal/yt: Video unavailable")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", failing_exec)

    adapter = YtDlpAdapter(max_retries=0, base_backoff_seconds=0.0)
    with pytest.raises(MediaDownloadError, match="Media download failed") as exc_info:
        asyncio.run(adapter.fetch_metadata("https://youtu.be/dQw4w9WgXcQ"))
    assert exc_info.value.code == "MEDIA_DOWNLOAD_ERROR"
    assert "/tmp/internal" not in str(exc_info.value)
