"""IngestionMediaPreparer: B's ingestion plugged in behind C's MediaPreparer port.

B's factory is merged (PR #38) but the ingestion template is not yet
(`feature/ffmpeg-adapter`), so the tests use fakes shaped like them: the adapter
depends only on that shape (structural Protocols), never on B's classes.
"""

import uuid
from dataclasses import dataclass
from pathlib import Path

import pytest

from app.application.ports.media_preparer import MediaPreparer
from app.domain.entities.lesson import Lesson
from app.domain.exceptions import (
    AudioProcessingError,
    AudioProcessorBusyError,
    DomainError,
    InvalidMediaError,
    MediaDownloadError,
    MediaDurationExceededError,
    MediaPreparationError,
    MediaUndecodableError,
    MediaUnreadableError,
)
from app.domain.ports.media_source import MediaFile, MediaMetadata, MediaSource
from app.infrastructure.media.ingestion_media_preparer import IngestionMediaPreparer


class StubSource(MediaSource):
    def __init__(self, arg: object) -> None:
        self.arg = arg

    async def get_media(self) -> MediaFile:
        raise AssertionError("the ingestion template reads the source, not the adapter")

    async def get_metadata(self) -> MediaMetadata:
        raise AssertionError("the ingestion template reads the source, not the adapter")


class FakeFactory:
    """Shaped like B's MediaSourceFactory.create(kind, *args)."""

    def __init__(self) -> None:
        self.created: list[tuple[str, object]] = []

    def create(self, kind: str, *args: object, **kwargs: object) -> MediaSource:
        self.created.append((kind, args[0]))
        return StubSource(args[0])


@dataclass(frozen=True)
class Processed:
    buffer: bytes
    format: str
    duration_seconds: float


@dataclass(frozen=True)
class Ingested:
    processed_audio: Processed


class FakeIngestion:
    """Shaped like B's MediaIngestionTemplate.ingest(source) -> IngestedMedia."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.sources: list[MediaSource] = []

    async def ingest(self, source: MediaSource) -> Ingested:
        self.sources.append(source)
        if self.error is not None:
            raise self.error
        return Ingested(Processed(b"normalized-wav", "wav", 42.5))


class FakeBError(DomainError):
    """Stands in for B's InvalidMediaError / MediaTooLargeError (all DomainError)."""

    code = "INVALID_MEDIA"


def lesson(source_type: str = "local_file", media_path: str = "u1/talk.mp3") -> Lesson:
    return Lesson.create(
        owner_id=uuid.uuid4(),
        title="t",
        source_type=source_type,
        media_path=media_path,
        language="en",
    )


def preparer(
    tmp_path: Path, ingestion: FakeIngestion | None = None
) -> tuple[IngestionMediaPreparer, FakeFactory]:
    factory = FakeFactory()
    return IngestionMediaPreparer(factory, ingestion or FakeIngestion(), tmp_path), factory


async def test_a_local_file_is_read_from_the_media_root_and_normalized(tmp_path: Path) -> None:
    adapter, factory = preparer(tmp_path)
    the_lesson = lesson(media_path="u1/talk.mp3")

    prepared = await adapter.prepare(the_lesson)

    assert isinstance(adapter, MediaPreparer)
    assert factory.created == [("local_file", tmp_path / "u1" / "talk.mp3")]
    assert prepared.audio == MediaFile(b"normalized-wav", "audio/wav", f"{the_lesson.id}.wav")
    assert prepared.duration_seconds == 42.5
    assert prepared.captions is None  # no caption source exists yet


async def test_a_remote_source_receives_its_reference_unchanged(tmp_path: Path) -> None:
    adapter, factory = preparer(tmp_path)

    await adapter.prepare(lesson("youtube", "https://youtu.be/abc"))

    assert factory.created == [("youtube", "https://youtu.be/abc")]


@pytest.mark.parametrize("media_path", ["../../etc/passwd", "/etc/passwd", "u1/../../x.mp3"])
async def test_a_path_outside_the_media_root_is_refused(tmp_path: Path, media_path: str) -> None:
    adapter, factory = preparer(tmp_path)

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson(media_path=media_path))

    assert caught.value.permanent is True
    assert factory.created == []
    # The message is stored in job.error and lesson.error_message: no path in it.
    assert str(caught.value) == "The media path is not allowed"


async def test_b_s_validation_errors_become_permanent(tmp_path: Path) -> None:
    adapter, _ = preparer(tmp_path, FakeIngestion(FakeBError("file too large")))

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson())

    assert caught.value.permanent is True


async def test_an_io_error_is_transient(tmp_path: Path) -> None:
    adapter, _ = preparer(tmp_path, FakeIngestion(ConnectionResetError("network dropped")))

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson())

    assert caught.value.permanent is False


async def test_b_s_unreadable_media_is_transient(tmp_path: Path) -> None:
    # PR #38: B wraps a storage OSError in a DomainError. It is still a server
    # problem that may pass, not bad media.
    error = MediaUnreadableError("Unable to read media file: 'talk.mp3'")
    adapter, _ = preparer(tmp_path, FakeIngestion(error))

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson())

    assert caught.value.permanent is False
    assert str(caught.value) == "The media could not be read"


@pytest.mark.parametrize(
    "error",
    [
        AudioProcessingError("Audio processing timed out at /tmp/ffmpeg-123"),
        AudioProcessorBusyError("Audio processor is busy"),
        MediaDownloadError("Remote media source is rate-limiting requests"),
    ],
)
async def test_b_s_audio_processing_and_busy_errors_are_transient(
    tmp_path: Path, error: DomainError
) -> None:
    # FFmpeg timeout/signal/temp-disk failure (502), concurrency queue busy (503),
    # and remote download failures/rate limits (502) are transient conditions
    # that should be retried.
    adapter, _ = preparer(tmp_path, FakeIngestion(error))

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson())

    assert caught.value.permanent is False
    assert "/tmp" not in str(caught.value)


@pytest.mark.parametrize(
    "error",
    [
        InvalidMediaError("The media URL is not allowed"),
        MediaUndecodableError("Media file could not be decoded"),
        MediaDurationExceededError("Media duration (950.0s) exceeds limit (900.0s)"),
    ],
)
async def test_b_s_undecodable_and_duration_errors_remain_permanent(
    tmp_path: Path, error: DomainError
) -> None:
    adapter, _ = preparer(tmp_path, FakeIngestion(error))

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson())

    assert caught.value.permanent is True
    assert error.code in str(caught.value)


async def test_an_impossible_duration_from_ingestion_is_permanent(tmp_path: Path) -> None:
    class NegativeDuration(FakeIngestion):
        async def ingest(self, source: MediaSource) -> Ingested:
            return Ingested(Processed(b"wav", "wav", -1.0))

    adapter, _ = preparer(tmp_path, NegativeDuration())

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson())

    assert caught.value.permanent is True


# --- no infrastructure detail reaches the user (review: error messages) -------------


async def test_an_io_error_gets_a_fixed_public_message(tmp_path: Path, caplog) -> None:  # type: ignore[no-untyped-def]
    secret = "[Errno 13] Permission denied: '/srv/media/u1/talk.mp3'"
    adapter, _ = preparer(tmp_path, FakeIngestion(PermissionError(secret)))

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson())

    assert "/srv/media" not in str(caught.value)
    assert "/srv/media" in caplog.text


async def test_b_s_error_shows_its_public_code_not_its_message(tmp_path: Path, caplog) -> None:  # type: ignore[no-untyped-def]
    # B's MediaNotFoundError message carries the absolute server path.
    adapter, _ = preparer(
        tmp_path, FakeIngestion(FakeBError("Media file not found: /srv/media/u1/talk.mp3"))
    )

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson())

    assert "/srv/media" not in str(caught.value)
    assert "INVALID_MEDIA" in str(caught.value)  # FakeBError.code
    assert "/srv/media" in caplog.text
