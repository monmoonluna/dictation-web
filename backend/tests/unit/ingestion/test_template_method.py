"""Unit tests for MediaIngestionTemplate (Template Method pattern)."""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.api.middleware.error_handlers import STATUS_BY_ERROR
from app.container import get_audio_processor, get_media_ingestion
from app.domain.exceptions import (
    AudioProcessingError,
    InvalidMediaError,
    MediaDurationExceededError,
    MediaTooLargeError,
    MediaUnreadableError,
    UnsupportedMediaFormatError,
)
from app.domain.ports.audio_processor import AudioProcessorPort, ProcessedAudio
from app.domain.ports.media_source import MediaFile, MediaSource
from app.domain.services.ingestion_template import (
    IngestedMedia,
    MediaIngestionTemplate,
    StandardMediaIngestion,
)
from app.infrastructure.adapters.sources.local_file_source import LocalFileSource
from app.infrastructure.config.settings import Settings
from tests.fakes.fake_audio_processor import FakeAudioProcessor
from tests.fakes.fake_media_source import FakeMediaSource

TEST_MAX_SIZE_BYTES = 50 * 1024 * 1024


def test_audio_and_duration_exceptions_expose_stable_error_codes() -> None:
    assert MediaDurationExceededError.code == "MEDIA_DURATION_EXCEEDED"
    assert AudioProcessingError.code == "AUDIO_PROCESSING_ERROR"
    assert STATUS_BY_ERROR[MediaDurationExceededError] == 400
    assert STATUS_BY_ERROR[AudioProcessingError] == 502


def test_container_wires_audio_processor_and_media_ingestion() -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
        max_upload_size_mb=80,
        max_media_duration_seconds=600.0,
        ffmpeg_timeout_seconds=45.0,
    )
    processor = get_audio_processor(settings=settings)
    pipeline = get_media_ingestion(settings=settings, audio_processor=processor)

    assert isinstance(processor, AudioProcessorPort)
    assert processor._timeout_seconds == 45.0
    assert isinstance(pipeline, StandardMediaIngestion)
    assert pipeline._max_size_bytes == 80 * 1024 * 1024
    assert pipeline._max_duration_seconds == 600.0


@pytest.mark.parametrize("bad_size", [0, -100])
def test_template_rejects_non_positive_max_size(bad_size: int) -> None:
    with pytest.raises(ValueError, match="max_size_bytes must be a positive integer"):
        StandardMediaIngestion(FakeAudioProcessor(), max_size_bytes=bad_size)


@pytest.mark.parametrize("bad_duration", [0.0, -5.0, float("nan"), float("inf"), float("-inf")])
def test_template_rejects_non_positive_max_duration(bad_duration: float) -> None:
    with pytest.raises(ValueError, match="max_duration_seconds must be positive"):
        StandardMediaIngestion(
            FakeAudioProcessor(),
            max_size_bytes=TEST_MAX_SIZE_BYTES,
            max_duration_seconds=bad_duration,
        )


def test_standard_ingestion_runs_validate_fetch_and_extract() -> None:
    fake_source = FakeMediaSource(
        buffer=b"ID3\x04\x00\x00\x00\x00\x00\x00lesson-audio",
        filename="lesson.mp3",
        duration_seconds=30.0,
        media_format="mp3",
    )
    fake_processor = FakeAudioProcessor(duration_seconds=30.0)
    pipeline = StandardMediaIngestion(fake_processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    result = asyncio.run(pipeline.ingest(fake_source))

    assert isinstance(result, IngestedMedia)
    assert fake_source.get_metadata_calls == 1
    assert fake_source.get_media_calls == 1
    assert len(fake_processor.extract_calls) == 1
    assert result.content_hash == hashlib.sha256(result.media.buffer).hexdigest()
    assert result.processed_audio.sample_rate == 16_000
    assert result.processed_audio.channels == 1
    assert result.processed_audio.format == "wav"


def test_template_method_enforces_step_order_and_custom_fetch() -> None:
    events: list[str] = []

    class RecordingIngestion(MediaIngestionTemplate):
        async def validate(self, source: MediaSource):  # type: ignore[override]
            events.append("validate")
            return await super().validate(source)

        async def fetch(self, source: MediaSource) -> MediaFile:
            events.append("fetch_override")
            media = await source.get_media()
            return MediaFile(
                buffer=media.buffer + b"-custom",
                mime_type=media.mime_type,
                filename=media.filename,
            )

        async def extract_audio(self, media: MediaFile) -> ProcessedAudio:
            events.append("extract_audio")
            return await super().extract_audio(media)

    fake_source = FakeMediaSource(filename="clip.mp3", duration_seconds=10.0)
    fake_processor = FakeAudioProcessor()
    pipeline = RecordingIngestion(fake_processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    result = asyncio.run(pipeline.ingest(fake_source))

    assert events == ["validate", "fetch_override", "extract_audio"]
    assert result.media.buffer.endswith(b"-custom")


def test_template_method_rejects_unsupported_format_before_fetch() -> None:
    fake_source = FakeMediaSource(filename="notes.ogg", media_format="ogg")
    fake_processor = FakeAudioProcessor()
    pipeline = StandardMediaIngestion(fake_processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    with pytest.raises(UnsupportedMediaFormatError):
        asyncio.run(pipeline.ingest(fake_source))

    assert fake_source.get_media_calls == 0
    assert fake_processor.extract_calls == []


def test_template_method_rejects_empty_media_before_fetch() -> None:
    fake_source = FakeMediaSource(buffer=b"", filename="empty.mp3", media_format="mp3")
    fake_processor = FakeAudioProcessor()
    pipeline = StandardMediaIngestion(fake_processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    with pytest.raises(InvalidMediaError, match="cannot be empty"):
        asyncio.run(pipeline.ingest(fake_source))

    assert fake_source.get_media_calls == 0


def test_template_method_rejects_oversized_media_before_fetch() -> None:
    fake_source = FakeMediaSource(buffer=b"x" * 100, filename="big.mp3", media_format="mp3")
    fake_processor = FakeAudioProcessor()
    pipeline = StandardMediaIngestion(fake_processor, max_size_bytes=50)

    with pytest.raises(MediaTooLargeError, match="exceeds limit"):
        asyncio.run(pipeline.ingest(fake_source))

    assert fake_source.get_media_calls == 0


def test_template_method_rejects_negative_duration_before_fetch() -> None:
    fake_source = FakeMediaSource(filename="bad.mp3", media_format="mp3", duration_seconds=-1.0)
    fake_processor = FakeAudioProcessor()
    pipeline = StandardMediaIngestion(fake_processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    with pytest.raises(InvalidMediaError, match="duration cannot be negative"):
        asyncio.run(pipeline.ingest(fake_source))

    assert fake_source.get_media_calls == 0


def test_template_method_rejects_excessive_duration_before_fetch() -> None:
    fake_source = FakeMediaSource(filename="long.mp3", media_format="mp3", duration_seconds=901.0)
    fake_processor = FakeAudioProcessor()
    pipeline = StandardMediaIngestion(
        fake_processor,
        max_size_bytes=TEST_MAX_SIZE_BYTES,
        max_duration_seconds=900.0,
    )

    with pytest.raises(MediaDurationExceededError, match="exceeds limit") as exc_info:
        asyncio.run(pipeline.ingest(fake_source))

    assert exc_info.value.code == "MEDIA_DURATION_EXCEEDED"
    assert fake_source.get_media_calls == 0


@pytest.mark.parametrize("bad_duration", [float("nan"), float("inf"), float("-inf")])
def test_template_rejects_non_finite_metadata_duration_before_fetch(bad_duration: float) -> None:
    fake_source = FakeMediaSource(
        filename="bad.mp3", media_format="mp3", duration_seconds=bad_duration
    )
    fake_processor = FakeAudioProcessor()
    pipeline = StandardMediaIngestion(fake_processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    with pytest.raises(InvalidMediaError, match="finite"):
        asyncio.run(pipeline.ingest(fake_source))

    assert fake_source.get_media_calls == 0


def test_template_probes_and_updates_duration_when_metadata_duration_is_zero() -> None:
    fake_source = FakeMediaSource(filename="upload.mp3", media_format="mp3", duration_seconds=0.0)
    fake_processor = FakeAudioProcessor(duration_seconds=42.5)
    pipeline = StandardMediaIngestion(fake_processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    result = asyncio.run(pipeline.ingest(fake_source))

    assert len(fake_processor.probe_calls) == 1
    assert len(fake_processor.extract_calls) == 1
    assert result.metadata.duration_seconds == 42.5


def test_template_rejects_probed_duration_exceeding_limit_before_extract() -> None:
    fake_source = FakeMediaSource(filename="long.mp3", media_format="mp3", duration_seconds=0.0)
    fake_processor = FakeAudioProcessor(duration_seconds=901.0)
    pipeline = StandardMediaIngestion(
        fake_processor,
        max_size_bytes=TEST_MAX_SIZE_BYTES,
        max_duration_seconds=900.0,
    )

    with pytest.raises(MediaDurationExceededError, match="exceeds limit") as exc_info:
        asyncio.run(pipeline.ingest(fake_source))

    assert exc_info.value.code == "MEDIA_DURATION_EXCEEDED"
    assert len(fake_processor.probe_calls) == 1
    assert fake_processor.extract_calls == []


@pytest.mark.parametrize("bad_duration", [-1.0, float("nan"), float("inf")])
def test_template_rejects_invalid_probed_duration_before_extract(bad_duration: float) -> None:
    fake_source = FakeMediaSource(filename="bad.mp3", media_format="mp3", duration_seconds=0.0)
    fake_processor = FakeAudioProcessor(probed_duration_seconds=bad_duration, duration_seconds=10.0)
    pipeline = StandardMediaIngestion(fake_processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    with pytest.raises(InvalidMediaError):
        asyncio.run(pipeline.ingest(fake_source))

    assert fake_processor.extract_calls == []


def test_template_rejects_spoofed_duration_after_extract() -> None:
    fake_source = FakeMediaSource(filename="spoofed.mp4", media_format="mp4", duration_seconds=10.0)
    fake_processor = FakeAudioProcessor(probed_duration_seconds=10.0, duration_seconds=905.0)
    pipeline = StandardMediaIngestion(
        fake_processor,
        max_size_bytes=TEST_MAX_SIZE_BYTES,
        max_duration_seconds=900.0,
    )

    with pytest.raises(MediaDurationExceededError, match="exceeds limit") as exc_info:
        asyncio.run(pipeline.ingest(fake_source))

    assert exc_info.value.code == "MEDIA_DURATION_EXCEEDED"
    assert len(fake_processor.extract_calls) == 1


def test_template_rejects_empty_buffer_returned_by_fetch() -> None:
    class EmptyFetchIngestion(MediaIngestionTemplate):
        async def fetch(self, source: MediaSource) -> MediaFile:
            return MediaFile(buffer=b"", mime_type="audio/mpeg", filename="empty.mp3")

    fake_source = FakeMediaSource(filename="ok.mp3", media_format="mp3", duration_seconds=10.0)
    fake_processor = FakeAudioProcessor()
    pipeline = EmptyFetchIngestion(fake_processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    with pytest.raises(InvalidMediaError, match="cannot be empty"):
        asyncio.run(pipeline.ingest(fake_source))

    assert fake_processor.extract_calls == []


def test_template_rejects_oversized_buffer_returned_by_fetch() -> None:
    class OversizedFetchIngestion(MediaIngestionTemplate):
        async def fetch(self, source: MediaSource) -> MediaFile:
            return MediaFile(buffer=b"x" * 200, mime_type="audio/mpeg", filename="big.mp3")

    fake_source = FakeMediaSource(
        buffer=b"small", filename="ok.mp3", media_format="mp3", duration_seconds=10.0
    )
    fake_processor = FakeAudioProcessor()
    pipeline = OversizedFetchIngestion(fake_processor, max_size_bytes=50)

    with pytest.raises(MediaTooLargeError, match="exceeds limit"):
        asyncio.run(pipeline.ingest(fake_source))

    assert fake_processor.extract_calls == []


def test_template_rejects_zero_probed_duration_before_extract() -> None:
    fake_source = FakeMediaSource(filename="zero.mp3", media_format="mp3", duration_seconds=0.0)
    fake_processor = FakeAudioProcessor(probed_duration_seconds=0.0, duration_seconds=10.0)
    pipeline = StandardMediaIngestion(fake_processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    with pytest.raises(InvalidMediaError, match="positive"):
        asyncio.run(pipeline.ingest(fake_source))

    assert fake_processor.extract_calls == []


def test_template_rejects_zero_extracted_duration() -> None:
    fake_source = FakeMediaSource(filename="zero.mp3", media_format="mp3", duration_seconds=10.0)
    fake_processor = FakeAudioProcessor(duration_seconds=0.0)
    pipeline = StandardMediaIngestion(fake_processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    with pytest.raises(InvalidMediaError, match="positive"):
        asyncio.run(pipeline.ingest(fake_source))


def test_template_syncs_metadata_duration_and_size_after_extract() -> None:
    class SlightlyBiggerFetch(MediaIngestionTemplate):
        async def fetch(self, source: MediaSource) -> MediaFile:
            media = await source.get_media()
            return MediaFile(
                buffer=media.buffer + b"1234",
                mime_type=media.mime_type,
                filename=media.filename,
            )

    fake_source = FakeMediaSource(filename="drift.mp3", media_format="mp3", duration_seconds=10.0)
    fake_processor = FakeAudioProcessor(duration_seconds=45.0)
    pipeline = SlightlyBiggerFetch(fake_processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    result = asyncio.run(pipeline.ingest(fake_source))

    assert result.metadata.duration_seconds == 45.0
    assert result.metadata.size_bytes == len(result.media.buffer)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_upload_size_mb": 0},
        {"max_media_duration_seconds": -1.0},
        {"max_media_duration_seconds": float("nan")},
        {"ffmpeg_timeout_seconds": 0.0},
        {"ffmpeg_timeout_seconds": float("inf")},
    ],
)
def test_settings_rejects_invalid_media_limits(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql+asyncpg://test:test@localhost:5432/test",
            **kwargs,  # type: ignore[arg-type]
        )


def test_standard_ingestion_with_local_file_source_probes_and_extracts(tmp_path: Path) -> None:
    mp3_path = tmp_path / "lesson.mp3"
    payload = b"ID3\x04\x00\x00\x00\x00\x00\x00real-local-file-bytes"
    mp3_path.write_bytes(payload)

    source = LocalFileSource(mp3_path, max_size_bytes=TEST_MAX_SIZE_BYTES)
    processor = FakeAudioProcessor(duration_seconds=35.0)
    pipeline = StandardMediaIngestion(processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    result = asyncio.run(pipeline.ingest(source))

    assert len(processor.probe_calls) == 1
    assert len(processor.extract_calls) == 1
    assert result.metadata.duration_seconds == 35.0
    assert result.metadata.size_bytes == len(payload)
    assert result.content_hash == hashlib.sha256(payload).hexdigest()


def test_standard_ingestion_with_local_file_source_propagates_media_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mp3_path = tmp_path / "locked.mp3"
    mp3_path.write_bytes(b"ID3\x04\x00\x00\x00\x00\x00\x00locked")

    source = LocalFileSource(mp3_path, max_size_bytes=TEST_MAX_SIZE_BYTES)
    processor = FakeAudioProcessor(duration_seconds=10.0)
    pipeline = StandardMediaIngestion(processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    def raise_perm(*args: object, **kwargs: object) -> object:
        raise PermissionError("access denied")

    monkeypatch.setattr(Path, "open", raise_perm)

    with pytest.raises(MediaUnreadableError) as exc_info:
        asyncio.run(pipeline.ingest(source))

    assert exc_info.value.code == "MEDIA_UNREADABLE"
    assert processor.probe_calls == []
    assert processor.extract_calls == []
