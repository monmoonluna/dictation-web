"""Unit tests for YouTubeSource, YtDlpAdapter, and CaptionAdapter."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app.api.middleware.error_handlers import STATUS_BY_ERROR
from app.application.factory import MediaSourceFactory
from app.container import get_downloader, get_media_source_factory
from app.domain.exceptions import (
    CaptionUnavailableError,
    InvalidMediaError,
    MediaDownloadError,
    MediaTooLargeError,
)
from app.domain.ports.caption import CaptionPort
from app.domain.ports.downloader import DownloaderPort
from app.domain.value_objects.source_type import SourceType
from app.infrastructure.adapters._ytdlp_runner import (
    is_permanent_media_error,
    is_rate_limit_error,
    is_transient_error,
)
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

    async def wait(self) -> int:
        return self.returncode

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


@pytest.mark.parametrize(
    "permanent_stderr",
    [
        b"/tmp/internal/yt: ERROR: [youtube] dQw4w9WgXcQ: Video unavailable",
        b"ERROR: [youtube] dQw4w9WgXcQ: Private video. Sign in if you've been granted access",
        b"ERROR: [youtube] dQw4w9WgXcQ: Join this channel to get access to members-only content",
        b"ERROR: [youtube] dQw4w9WgXcQ: Sign in to confirm your age",
        b"ERROR: [youtube] dQw4w9WgXcQ: The uploader has not made this video available in your country",
        b"ERROR: [youtube] dQw4w9WgXcQ: This video has been removed by the uploader",
    ],
)
async def test_ytdlp_adapter_raises_permanent_invalid_media_without_retry(
    monkeypatch: pytest.MonkeyPatch,
    permanent_stderr: bytes,
) -> None:
    assert is_permanent_media_error(permanent_stderr.decode("utf-8")) is True
    attempts = 0

    async def failing_exec(*args: str, **kwargs: object) -> _FakeProcess:
        nonlocal attempts
        attempts += 1
        return _FakeProcess(returncode=1, stderr=permanent_stderr)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", failing_exec)

    adapter = YtDlpAdapter(max_retries=2, base_backoff_seconds=0.0)
    with pytest.raises(InvalidMediaError, match="unavailable") as exc_info:
        await adapter.fetch_metadata("https://youtu.be/dQw4w9WgXcQ")
    assert attempts == 1
    assert exc_info.value.code == "INVALID_MEDIA"
    assert "/tmp/internal" not in str(exc_info.value)


@pytest.mark.parametrize(
    "server_stderr",
    [
        b"OSError: [Errno 28] No space left on device",
        b"ERROR: Postprocessing: ffprobe and ffmpeg not found",
        b"ERROR: [youtube] dQw4w9WgXcQ: deno exited with code 1",
    ],
)
async def test_ytdlp_adapter_keeps_unrecognized_server_errors_as_media_download_error(
    monkeypatch: pytest.MonkeyPatch,
    server_stderr: bytes,
) -> None:
    assert is_permanent_media_error(server_stderr.decode("utf-8")) is False
    attempts = 0

    async def failing_exec(*args: str, **kwargs: object) -> _FakeProcess:
        nonlocal attempts
        attempts += 1
        return _FakeProcess(returncode=1, stderr=server_stderr)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", failing_exec)

    adapter = YtDlpAdapter(max_retries=2, base_backoff_seconds=0.0)
    with pytest.raises(MediaDownloadError, match="Media download failed") as exc_info:
        await adapter.fetch_metadata("https://youtu.be/dQw4w9WgXcQ")
    assert attempts == 1
    assert exc_info.value.code == "MEDIA_DOWNLOAD_ERROR"


@pytest.mark.parametrize(
    "transient_stderr",
    [
        b"/tmp/internal/yt: Connection reset by peer",
        b"ERROR: HTTP Error 503: Service Unavailable",
        b"ERROR: Unable to download webpage: timed out",
    ],
)
async def test_ytdlp_adapter_retries_and_raises_transient_media_download_error(
    monkeypatch: pytest.MonkeyPatch,
    transient_stderr: bytes,
) -> None:
    attempts = 0

    async def failing_exec(*args: str, **kwargs: object) -> _FakeProcess:
        nonlocal attempts
        attempts += 1
        return _FakeProcess(returncode=1, stderr=transient_stderr)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", failing_exec)

    adapter = YtDlpAdapter(max_retries=1, base_backoff_seconds=0.0)
    with pytest.raises(MediaDownloadError, match="Media download failed") as exc_info:
        await adapter.fetch_metadata("https://youtu.be/dQw4w9WgXcQ")
    assert attempts == 2
    assert exc_info.value.code == "MEDIA_DOWNLOAD_ERROR"
    assert "/tmp/internal" not in str(exc_info.value)


async def test_ytdlp_does_not_treat_bare_429_in_video_id_as_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stderr_msg = "ERROR: [youtube] abc429defGH: Video unavailable"
    assert is_rate_limit_error(stderr_msg) is False
    assert is_transient_error(stderr_msg) is False

    attempts = 0

    async def failing_exec(*args: str, **kwargs: object) -> _FakeProcess:
        nonlocal attempts
        attempts += 1
        return _FakeProcess(returncode=1, stderr=stderr_msg.encode("utf-8"))

    monkeypatch.setattr(asyncio, "create_subprocess_exec", failing_exec)

    adapter = YtDlpAdapter(max_retries=2, base_backoff_seconds=0.0)
    with pytest.raises(InvalidMediaError):
        await adapter.fetch_metadata("https://www.youtube.com/watch?v=abc429defGH")
    assert attempts == 1


@pytest.mark.parametrize(
    "rate_limit_stderr",
    [
        "ERROR: HTTP Error 429: Too Many Requests",
        "ERROR: HTTP Error 429",
        "429 Too Many Requests",
        "Too Many Requests",
        "ERROR: [youtube] dQw4w9WgXcQ: Video unavailable. This content isn't available, try again later. The current session may have been rate-limited by YouTube",
    ],
)
def test_is_rate_limit_error_matches_real_http_429_markers(rate_limit_stderr: str) -> None:
    assert is_rate_limit_error(rate_limit_stderr) is True
    assert is_transient_error(rate_limit_stderr) is True
    assert is_permanent_media_error(rate_limit_stderr) is False


@pytest.mark.parametrize(
    ("stderr_text", "expected_match"),
    [
        (
            "ERROR: [youtube] dQw4w9WgXcQ: Video unavailable. This content isn't available, try again later.",
            "Media download failed",
        ),
        (
            "ERROR: [youtube] dQw4w9WgXcQ: Video unavailable. This content isn't available, try again later. The current session may have been rate-limited by YouTube.",
            "rate-limiting",
        ),
    ],
)
async def test_ytdlp_treats_video_unavailable_try_again_later_as_transient_not_permanent(
    monkeypatch: pytest.MonkeyPatch,
    stderr_text: str,
    expected_match: str,
) -> None:
    assert is_transient_error(stderr_text) is True
    assert is_permanent_media_error(stderr_text) is False

    attempts = 0

    async def rate_limited_exec(*args: str, **kwargs: object) -> _FakeProcess:
        nonlocal attempts
        attempts += 1
        return _FakeProcess(returncode=1, stderr=stderr_text.encode("utf-8"))

    monkeypatch.setattr(asyncio, "create_subprocess_exec", rate_limited_exec)

    adapter = YtDlpAdapter(max_retries=1, base_backoff_seconds=0.0)
    with pytest.raises(MediaDownloadError, match=expected_match) as exc_info:
        await adapter.fetch_metadata("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert attempts == 2
    assert exc_info.value.code == "MEDIA_DOWNLOAD_ERROR"


def test_youtube_source_canonicalizes_url_and_never_echoes_raw_url_in_errors() -> None:
    downloader = FakeDownloader()
    source = YouTubeSource(
        "http://youtu.be/dQw4w9WgXcQ?si=secret-token&list=PL999",
        downloader,
    )
    assert source.url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    with pytest.raises(InvalidMediaError) as host_err:
        extract_youtube_video_id("https://evil.example.com/watch?v=dQw4w9WgXcQ&token=secret")
    assert "evil.example.com" not in str(host_err.value)
    assert "secret" not in str(host_err.value)

    with pytest.raises(InvalidMediaError) as id_err:
        extract_youtube_video_id("https://www.youtube.com/watch?v=bad&token=secret")
    assert "secret" not in str(id_err.value)


@pytest.mark.parametrize(
    "payload",
    [
        {"is_live": True, "duration": None, "ext": "mp4"},
        {"live_status": "is_live", "duration": 0, "ext": "mp4"},
        {"live_status": "is_upcoming", "duration": None, "ext": "mp4"},
        {"_type": "playlist", "entries": []},
    ],
)
async def test_ytdlp_rejects_live_streams_upcoming_and_playlists(
    monkeypatch: pytest.MonkeyPatch,
    payload: dict[str, object],
) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return _FakeProcess(returncode=0, stdout=json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = YtDlpAdapter(max_retries=0, base_backoff_seconds=0.0)
    with pytest.raises(InvalidMediaError):
        await adapter.fetch_metadata("https://www.youtube.com/watch?v=dQw4w9WgXcQ")


async def test_ytdlp_fetch_metadata_probes_audio_format_and_rejects_malformed_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_cmds: list[tuple[str, ...]] = []

    async def list_json_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_cmds.append(args)
        return _FakeProcess(returncode=0, stdout=b"[]")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", list_json_exec)
    adapter = YtDlpAdapter(max_retries=0, base_backoff_seconds=0.0)
    with pytest.raises(MediaDownloadError):
        await adapter.fetch_metadata("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert "-f" in recorded_cmds[0]

    async def bad_fields_exec(*args: str, **kwargs: object) -> _FakeProcess:
        bad = json.dumps({"duration": "N/A", "filesize": "not-a-number", "ext": "m4a"})
        return _FakeProcess(returncode=0, stdout=bad.encode("utf-8"))

    monkeypatch.setattr(asyncio, "create_subprocess_exec", bad_fields_exec)
    meta = await adapter.fetch_metadata("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert meta.duration_seconds == 0.0
    assert meta.size_bytes >= 1


async def test_ytdlp_download_audio_maps_max_filesize_abort_to_media_too_large(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_cmds: list[tuple[str, ...]] = []

    async def oversized_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_cmds.append(args)
        return _FakeProcess(
            returncode=0,
            stdout=b"[download] File is larger than max-filesize (60000000 > 52428800). Aborting.",
        )

    monkeypatch.setattr(asyncio, "create_subprocess_exec", oversized_exec)
    adapter = YtDlpAdapter(max_size_bytes=50 * 1024 * 1024, max_retries=2, base_backoff_seconds=0.0)
    with pytest.raises(MediaTooLargeError):
        await adapter.download_audio("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert len(recorded_cmds) == 1
    assert "--match-filter" in recorded_cmds[0]


async def test_ytdlp_timeout_cancellation_signal_and_oserror(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hung_proc = _FakeProcess(returncode=0, hang=True)

    async def hang_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return hung_proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", hang_exec)
    adapter = YtDlpAdapter(timeout_seconds=0.05, max_retries=0, base_backoff_seconds=0.0)
    with pytest.raises(MediaDownloadError, match="timed out"):
        await adapter.fetch_metadata("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert hung_proc.killed is True

    async def perm_exec(*args: str, **kwargs: object) -> _FakeProcess:
        raise PermissionError("/usr/local/bin/yt-dlp permission denied")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", perm_exec)
    with pytest.raises(MediaDownloadError) as perm_err:
        await adapter.fetch_metadata("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert "/usr/local/bin" not in str(perm_err.value)

    async def killed_signal_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return _FakeProcess(returncode=-9, stderr=b"Killed")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", killed_signal_exec)
    with pytest.raises(MediaDownloadError):
        await adapter.fetch_metadata("https://www.youtube.com/watch?v=dQw4w9WgXcQ")


@pytest.mark.parametrize(
    "bad_lang",
    ["all", "ALL", "live_chat", ".*", "-en", "-o/tmp/pwn", "en,fr", "en;rm -rf /", "a"],
)
async def test_caption_adapter_rejects_invalid_language_selectors(
    monkeypatch: pytest.MonkeyPatch,
    bad_lang: str,
) -> None:
    async def forbidden_exec(*args: str, **kwargs: object) -> _FakeProcess:
        raise AssertionError("subprocess must not run for invalid language selector")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", forbidden_exec)
    adapter = CaptionAdapter(max_retries=0, base_backoff_seconds=0.0)
    with pytest.raises(InvalidMediaError):
        await adapter.fetch_captions(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ", language=bad_lang
        )


def test_parse_vtt_captions_skips_note_style_and_deduplicates_rolling_auto_captions() -> None:
    rolling_vtt = """WEBVTT
Kind: captions
Language: en

NOTE
00:00:00.000 --> 00:00:05.000
This comment must never become a caption.

STYLE
::cue { color: white; }

00:00:01.000 --> 00:00:02.000
Hello world

00:00:02.000 --> 00:00:02.000
Zero duration cue ignored

00:00:02.000 --> 00:00:04.000
Hello world
Welcome to dictation

00:00:04.000 --> 00:00:06.000
Welcome to dictation
Practice every day

100:00:01.000 --> 100:00:03.000
Long video timestamp
"""
    track = parse_vtt_captions(rolling_vtt, language="en", is_auto_generated=True)
    assert [seg.text for seg in track.segments] == [
        "Hello world",
        "Welcome to dictation",
        "Practice every day",
        "Long video timestamp",
    ]


def test_container_get_downloader_uses_settings_when_called_directly() -> None:
    downloader = get_downloader()
    assert isinstance(downloader, YtDlpAdapter)
    assert downloader._max_size_bytes is not None
    assert downloader._max_size_bytes > 0


async def test_ytdlp_cancellation_kills_reaps_and_cleans_temp_dir(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hung_proc = _FakeProcess(returncode=0, hang=True)
    created_dirs: list[Path] = []
    started = asyncio.Event()

    async def hang_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if "-o" in args:
            created_dirs.append(Path(args[args.index("-o") + 1]).parent)
        started.set()
        return hung_proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", hang_exec)
    adapter = YtDlpAdapter(max_retries=0, base_backoff_seconds=0.0)
    task = asyncio.create_task(
        adapter.download_audio("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    )
    await asyncio.wait_for(started.wait(), timeout=2.0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert hung_proc.killed is True
    assert created_dirs and not created_dirs[0].exists()


async def test_ytdlp_enforces_semaphore_and_redacts_proxy_url_in_logs(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    active = 0
    peak_active = 0
    seen_proxy_urls: list[str] = []

    class _SlowProc:
        def __init__(self, proxy_url: str, fail: bool) -> None:
            self.returncode = 1 if fail else 0
            self._proxy_url = proxy_url
            self._fail = fail

        async def communicate(self) -> tuple[bytes, bytes]:
            nonlocal active, peak_active
            active += 1
            peak_active = max(peak_active, active)
            try:
                await asyncio.sleep(0.05)
                if self._fail:
                    return b"", f"ERROR via {self._proxy_url} timed out".encode()
                payload = json.dumps({"duration": 10.0, "filesize": 1024, "ext": "mp3"})
                return payload.encode("utf-8"), b""
            finally:
                active -= 1

        def kill(self) -> None:
            pass

        async def wait(self) -> int:
            return self.returncode

    call_idx = 0

    async def fake_exec(*args: str, **kwargs: object) -> _SlowProc:
        nonlocal call_idx
        call_idx += 1
        proxy_url = args[args.index("--proxy") + 1]
        seen_proxy_urls.append(proxy_url)
        return _SlowProc(proxy_url, fail=(call_idx == 3))

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    sem = asyncio.Semaphore(1)
    adapter = YtDlpAdapter(max_retries=0, base_backoff_seconds=0.0, semaphore=sem)
    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    await asyncio.gather(adapter.fetch_metadata(url), adapter.fetch_metadata(url))
    assert peak_active == 1

    with caplog.at_level("ERROR"), pytest.raises(MediaDownloadError):
        await adapter.fetch_metadata(url)
    assert seen_proxy_urls[-1] not in caplog.text
    assert "<redacted-proxy>" in caplog.text


async def test_built_ytdlp_cli_flags_are_accepted_by_real_ytdlp_parser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    yt_dlp_options = pytest.importorskip("yt_dlp.options")
    recorded_cmds: list[tuple[str, ...]] = []

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_cmds.append(args)
        if "--dump-single-json" in args:
            payload = json.dumps({"duration": 30.0, "filesize": 1024, "ext": "m4a"})
            return _FakeProcess(returncode=0, stdout=payload.encode("utf-8"))
        if "--extract-audio" in args:
            out_dir = Path(args[args.index("-o") + 1]).parent
            (out_dir / "audio.mp3").write_bytes(b"ID3\x04\x00\x00\x00\x00\x00\x00ok")
        return _FakeProcess(returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    ytdlp = YtDlpAdapter(max_size_bytes=50 * 1024 * 1024, max_retries=0, base_backoff_seconds=0.0)
    captions = CaptionAdapter(max_retries=0, base_backoff_seconds=0.0)

    await ytdlp.fetch_metadata(url)
    await ytdlp.download_audio(url)
    await captions.fetch_captions(url, language="en")

    # 1 metadata + 1 download + 2 caption attempts (manual then auto fallback)
    assert len(recorded_cmds) == 4
    parser = yt_dlp_options.create_parser()
    for cmd in recorded_cmds:
        opts, parsed_urls = parser.parse_args(list(cmd[1:]))
        assert parsed_urls == [url]
        assert opts.ignoreconfig is True
        assert opts.noplaylist is True
        assert opts.proxy is not None and opts.proxy.startswith("http://guard:")


@pytest.mark.parametrize(
    ("vtt_filename", "expected_lang"),
    [
        ("sub.en-GB.vtt", "en-GB"),
        ("sub.en-US.vtt", "en-US"),
        ("sub.en-orig.vtt", "en-orig"),
    ],
)
async def test_caption_adapter_matches_regional_variants_when_base_language_requested(
    monkeypatch: pytest.MonkeyPatch,
    vtt_filename: str,
    expected_lang: str,
) -> None:
    sample_vtt = "WEBVTT\n\n00:00:00.500 --> 00:00:02.000\nRegional English subtitle.\n"
    recorded_cmds: list[tuple[str, ...]] = []

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_cmds.append(args)
        if "--write-subs" in args:
            out_dir = Path(args[args.index("-o") + 1]).parent
            (out_dir / vtt_filename).write_text(sample_vtt, encoding="utf-8")
        return _FakeProcess(returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = CaptionAdapter(max_retries=0, base_backoff_seconds=0.0)
    track = await adapter.fetch_captions("https://youtu.be/dQw4w9WgXcQ", language="en")

    assert track is not None
    assert track.language == expected_lang
    assert track.is_auto_generated is False
    assert track.segments[0].text == "Regional English subtitle."
    assert len(recorded_cmds) == 1
    assert recorded_cmds[0][recorded_cmds[0].index("--sub-langs") + 1] == "en,en-[^-]+"


async def test_caption_adapter_prioritizes_exact_base_orig_and_regional_vtt_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    us_vtt = "WEBVTT\n\n00:00:00.500 --> 00:00:02.000\nUS English.\n"
    uk_vtt = "WEBVTT\n\n00:00:00.500 --> 00:00:02.000\nUK English.\n"
    orig_vtt = "WEBVTT\n\n00:00:00.500 --> 00:00:02.000\nOrig English.\n"
    base_vtt = "WEBVTT\n\n00:00:00.500 --> 00:00:02.000\nBase English.\n"
    recorded_cmds: list[tuple[str, ...]] = []

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_cmds.append(args)
        if "--write-subs" in args:
            out_dir = Path(args[args.index("-o") + 1]).parent
            (out_dir / "sub.en-GB.vtt").write_text(uk_vtt, encoding="utf-8")
            (out_dir / "sub.en-US.vtt").write_text(us_vtt, encoding="utf-8")
            (out_dir / "sub.en-orig.vtt").write_text(orig_vtt, encoding="utf-8")
            (out_dir / "sub.en.vtt").write_text(base_vtt, encoding="utf-8")
        return _FakeProcess(returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = CaptionAdapter(max_retries=0, base_backoff_seconds=0.0)
    us_track = await adapter.fetch_captions("https://youtu.be/dQw4w9WgXcQ", language="en-US")
    base_track = await adapter.fetch_captions("https://youtu.be/dQw4w9WgXcQ", language="en")

    assert us_track is not None
    assert us_track.language == "en-US"
    assert us_track.segments[0].text == "US English."
    assert recorded_cmds[0][recorded_cmds[0].index("--sub-langs") + 1] == "en-us,en,en-[^-]+"

    assert base_track is not None
    assert base_track.language == "en"
    assert base_track.segments[0].text == "Base English."

    # Rank 1: requesting en-AU (not present) prefers base `en` over `en-orig` and `en-GB`/`en-US`.
    au_track = await adapter.fetch_captions("https://youtu.be/dQw4w9WgXcQ", language="en-AU")
    assert au_track is not None
    assert au_track.language == "en"
    assert au_track.segments[0].text == "Base English."


async def test_caption_adapter_prefers_orig_over_regional_and_regional_over_translated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uk_vtt = "WEBVTT\n\n00:00:00.500 --> 00:00:02.000\nUK English.\n"
    us_vtt = "WEBVTT\n\n00:00:00.500 --> 00:00:02.000\nUS English.\n"
    orig_vtt = "WEBVTT\n\n00:00:00.500 --> 00:00:02.000\nOrig English.\n"
    translated_vtt = "WEBVTT\n\n00:00:00.500 --> 00:00:02.000\nTranslated.\n"
    files_to_write: dict[str, str] = {}

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if "--write-subs" in args:
            out_dir = Path(args[args.index("-o") + 1]).parent
            for name, content in files_to_write.items():
                (out_dir / name).write_text(content, encoding="utf-8")
        return _FakeProcess(returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    adapter = CaptionAdapter(max_retries=0, base_backoff_seconds=0.0)

    # Rank 2 (`en-orig`) beats Rank 3 (`en-GB`, `en-US`) when `sub.en.vtt` is absent.
    files_to_write = {
        "sub.en-GB.vtt": uk_vtt,
        "sub.en-US.vtt": us_vtt,
        "sub.en-orig.vtt": orig_vtt,
    }
    orig_track = await adapter.fetch_captions("https://youtu.be/dQw4w9WgXcQ", language="en")
    assert orig_track is not None
    assert orig_track.language == "en-orig"

    # Rank 3 (`en-GB`, `en-US`, alphabetical tie-break -> `en-GB`) beats Rank 4 (`en-en-GB`).
    files_to_write = {
        "sub.en-en-GB.vtt": translated_vtt,
        "sub.en-US.vtt": us_vtt,
        "sub.en-GB.vtt": uk_vtt,
    }
    regional_track = await adapter.fetch_captions("https://youtu.be/dQw4w9WgXcQ", language="en")
    assert regional_track is not None
    assert regional_track.language == "en-GB"


def test_caption_adapter_sub_langs_selector_matches_variants_and_excludes_auto_translations() -> (
    None
):
    yt_dlp_utils = pytest.importorskip("yt_dlp.utils")
    from app.infrastructure.adapters.caption_adapter import _build_sub_langs_selector

    available = ("en-GB", "en-US", "en-orig", "en-en-GB", "vi-en-GB", "ab-en-GB", "fr")
    selector_tokens = _build_sub_langs_selector("en").split(",")
    matched = yt_dlp_utils.orderedSet_from_options(
        selector_tokens,
        {"all": available},
        use_regex=True,
    )
    assert matched == ["en-GB", "en-US", "en-orig"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("en", "en"),
        ("  EN-GB  ", "en-gb"),
        ("en_US", "en-us"),
        ("pt_BR", "pt-br"),
        ("vi", "vi"),
        ("", None),
        ("   ", None),
        (None, None),
        ("all", None),
        ("ALL", None),
        ("live_chat", None),
        (".*", None),
        ("en,fr", None),
        ("en;rm -rf /", None),
    ],
)
def test_normalize_caption_language_single_source_of_truth(
    raw: str | None,
    expected: str | None,
) -> None:
    from app.domain.ports.caption import normalize_caption_language

    assert normalize_caption_language(raw) == expected
