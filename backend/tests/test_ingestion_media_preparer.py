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
    CaptionUnavailableError,
    DomainError,
    InvalidMediaError,
    MediaDownloadError,
    MediaDurationExceededError,
    MediaPreparationError,
    MediaUndecodableError,
    MediaUnreadableError,
)
from app.domain.ports.caption import CaptionSegment, CaptionTrack
from app.domain.ports.media_source import MediaFile, MediaMetadata, MediaSource
from app.domain.ports.transcriber import TranscriptSegment
from app.domain.services.media_source_guard import fetched_media_path
from app.infrastructure.media.ingestion_media_preparer import IngestionMediaPreparer
from tests.fakes.fake_media_storage import FakeMediaStorage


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


FETCHED = MediaFile(buffer=b"as-downloaded", mime_type="audio/mp4", filename="remote.m4a")


@dataclass(frozen=True)
class Ingested:
    processed_audio: Processed
    # Defaulted so the many tests that only care about the processed audio stay
    # as they were; the ones about keeping the download pass it explicitly.
    media: MediaFile = FETCHED


class FakeIngestion:
    """Shaped like B's MediaIngestionTemplate.ingest(source) -> IngestedMedia."""

    def __init__(self, error: Exception | None = None, media: MediaFile | None = None) -> None:
        self.error = error
        self.media = media or FETCHED
        self.sources: list[MediaSource] = []

    async def ingest(self, source: MediaSource) -> Ingested:
        self.sources.append(source)
        if self.error is not None:
            raise self.error
        return Ingested(Processed(b"normalized-wav", "wav", 42.5), self.media)


class FakeBError(DomainError):
    """Stands in for B's InvalidMediaError / MediaTooLargeError (all DomainError)."""

    code = "INVALID_MEDIA"


OWNER_ID = uuid.uuid4()
OTHER_USER_ID = uuid.uuid4()
PUBLIC_ADDRESS = "93.184.216.34"


def lesson(
    source_type: str = "local_file",
    media_path: str | None = None,
    owner_id: uuid.UUID = OWNER_ID,
) -> Lesson:
    return Lesson.create(
        owner_id=owner_id,
        title="t",
        source_type=source_type,
        media_path=media_path or f"{owner_id}/talk.mp3",
        language="en",
    )


class FakeResolver:
    """Stands in for DNS: every host resolves to the addresses given."""

    def __init__(self, *addresses: str, error: Exception | None = None) -> None:
        self.addresses = list(addresses)
        self.error = error
        self.asked: list[str] = []

    async def __call__(self, host: str) -> list[str]:
        self.asked.append(host)
        if self.error is not None:
            raise self.error
        return self.addresses


def preparer(
    tmp_path: Path,
    ingestion: FakeIngestion | None = None,
    resolve: FakeResolver | None = None,
    storage: FakeMediaStorage | None = None,
    max_stored_bytes: int | None = None,
) -> tuple[IngestionMediaPreparer, FakeFactory]:
    factory = FakeFactory()
    adapter = IngestionMediaPreparer(
        factory,
        ingestion or FakeIngestion(),
        tmp_path,
        resolve or FakeResolver(PUBLIC_ADDRESS),
        storage=storage,
        max_stored_bytes=max_stored_bytes if storage is None else (max_stored_bytes or 1024),
    )
    return adapter, factory


async def test_a_local_file_is_read_from_the_media_root_and_normalized(tmp_path: Path) -> None:
    adapter, factory = preparer(tmp_path)
    the_lesson = lesson()

    prepared = await adapter.prepare(the_lesson)

    assert isinstance(adapter, MediaPreparer)
    assert factory.created == [("local_file", tmp_path / str(OWNER_ID) / "talk.mp3")]
    assert prepared.audio == MediaFile(b"normalized-wav", "audio/wav", f"{the_lesson.id}.wav")
    assert prepared.duration_seconds == 42.5
    assert prepared.captions is None  # local_file source does not provide captions


async def test_a_remote_source_receives_its_reference_unchanged(tmp_path: Path) -> None:
    adapter, factory = preparer(tmp_path)

    await adapter.prepare(lesson("youtube", "https://youtu.be/abc"))

    assert factory.created == [("youtube", "https://youtu.be/abc")]


@pytest.mark.parametrize(
    "media_path", ["../../etc/passwd", "/etc/passwd", f"{OWNER_ID}/../../x.mp3"]
)
async def test_a_path_outside_the_media_root_is_refused(tmp_path: Path, media_path: str) -> None:
    adapter, factory = preparer(tmp_path)

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson(media_path=media_path))

    assert caught.value.permanent is True
    assert factory.created == []
    # The message is stored in job.error and lesson.error_message: no path in it.
    assert str(caught.value) == "The media path is not allowed"


async def test_a_legacy_media_path_must_belong_to_the_lesson_owner(tmp_path: Path) -> None:
    adapter, factory = preparer(tmp_path)
    lesson_with_another_owners_path = lesson(media_path=f"{uuid.uuid4()}/private.wav")

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson_with_another_owners_path)

    assert caught.value.permanent is True
    assert factory.created == []


async def test_a_symlink_cannot_escape_the_owner_directory(tmp_path: Path) -> None:
    adapter, factory = preparer(tmp_path)
    owner_id = uuid.uuid4()
    other_owner_id = uuid.uuid4()
    owner_directory = tmp_path / str(owner_id)
    other_owner_directory = tmp_path / str(other_owner_id)
    owner_directory.mkdir()
    other_owner_directory.mkdir()
    try:
        (owner_directory / "linked.wav").symlink_to(other_owner_directory / "private.wav")
    except OSError as error:
        pytest.skip(f"symlink creation is unavailable: {error}")
    legacy_lesson = lesson(media_path=f"{owner_id}/linked.wav", owner_id=owner_id)

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(legacy_lesson)

    assert caught.value.permanent is True
    assert factory.created == []


async def test_an_owner_directory_symlink_cannot_read_another_owners_file(
    tmp_path: Path,
) -> None:
    adapter, factory = preparer(tmp_path)
    owner_id = uuid.uuid4()
    other_owner_id = uuid.uuid4()
    other_owner_directory = tmp_path / str(other_owner_id)
    other_owner_directory.mkdir()
    (other_owner_directory / "private.wav").write_bytes(b"private media")
    try:
        (tmp_path / str(owner_id)).symlink_to(other_owner_directory, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"symlink creation is unavailable: {error}")

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson(media_path=f"{owner_id}/private.wav", owner_id=owner_id))

    assert caught.value.permanent is True
    assert factory.created == []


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


# --- issue #49: a local file belongs to its owner ----------------------------------


@pytest.mark.parametrize(
    "media_path",
    [
        pytest.param(f"{OTHER_USER_ID}/talk.mp3", id="another-user's-folder"),
        pytest.param(f"{OWNER_ID}/../{OTHER_USER_ID}/talk.mp3", id="climbing-out-of-own-folder"),
        pytest.param("talk.mp3", id="media-root-itself"),
        pytest.param(f"{OWNER_ID}", id="the-folder-not-a-file"),
        pytest.param(f"{OWNER_ID}-backup/talk.mp3", id="sibling-with-the-same-prefix"),
    ],
)
async def test_a_file_outside_the_owner_s_folder_is_refused(
    tmp_path: Path, media_path: str
) -> None:
    # Inside the media root, so the old check let it through: the file exists
    # and is readable, it just is not this user's.
    other = tmp_path / str(OTHER_USER_ID)
    other.mkdir()
    (other / "talk.mp3").write_bytes(b"ID3 someone else's audio")
    (tmp_path / "talk.mp3").write_bytes(b"ID3 nobody's audio")
    adapter, factory = preparer(tmp_path)

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson(media_path=media_path))

    assert caught.value.permanent is True
    assert factory.created == []
    assert str(caught.value) == "The media path is not allowed"


async def test_the_same_path_works_for_its_real_owner(tmp_path: Path) -> None:
    adapter, factory = preparer(tmp_path)

    await adapter.prepare(lesson(media_path=f"{OTHER_USER_ID}/talk.mp3", owner_id=OTHER_USER_ID))

    assert factory.created == [("local_file", tmp_path / str(OTHER_USER_ID) / "talk.mp3")]


# --- issue #49: a URL must not lead into our own network ---------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/",
        "http://127.0.0.1:8000/admin",
        "http://localhost/",
        "http://10.0.0.5/a.mp3",
        "file:///etc/passwd",
    ],
)
async def test_an_internal_url_is_refused_without_a_lookup(tmp_path: Path, url: str) -> None:
    # A row written before the API checked URLs still reaches the worker.
    resolver = FakeResolver(PUBLIC_ADDRESS)
    adapter, factory = preparer(tmp_path, resolve=resolver)

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson("youtube", url))

    assert caught.value.permanent is True
    assert factory.created == []
    assert resolver.asked == []
    assert url not in str(caught.value)


@pytest.mark.parametrize(
    "addresses",
    [
        pytest.param(["169.254.169.254"], id="cloud-metadata"),
        pytest.param(["127.0.0.1"], id="loopback"),
        pytest.param(["10.1.2.3"], id="private"),
        pytest.param(["::1"], id="ipv6-loopback"),
        pytest.param(["::ffff:10.0.0.1"], id="ipv4-mapped"),
        pytest.param([PUBLIC_ADDRESS, "192.168.1.1"], id="one-internal-among-public"),
        pytest.param([], id="no-address"),
    ],
)
async def test_a_public_name_resolving_to_an_internal_address_is_refused(
    tmp_path: Path, addresses: list[str]
) -> None:
    resolver = FakeResolver(*addresses)
    adapter, factory = preparer(tmp_path, resolve=resolver)

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson("podcast", "https://feeds.example.com/ep1.mp3"))

    assert caught.value.permanent is True
    assert resolver.asked == ["feeds.example.com"]
    assert factory.created == []
    assert str(caught.value) == "The media URL is not allowed"


async def test_a_failed_lookup_is_transient(tmp_path: Path) -> None:
    import socket

    resolver = FakeResolver(error=socket.gaierror("temporary failure in name resolution"))
    adapter, factory = preparer(tmp_path, resolve=resolver)

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson("youtube", "https://youtu.be/abc"))

    assert caught.value.permanent is False
    assert factory.created == []


# --- captions wiring (YouTubeSource.get_captions -> PreparedMedia.captions) ---------


class StubCaptionSource(StubSource):
    def __init__(
        self,
        arg: object,
        *,
        track: CaptionTrack | None = None,
        error: Exception | None = None,
    ) -> None:
        super().__init__(arg)
        self._track = track
        self._error = error
        self.requested_languages: list[str] = []

    async def get_captions(self, *, language: str = "en") -> CaptionTrack | None:
        self.requested_languages.append(language)
        if self._error is not None:
            raise self._error
        return self._track


class CaptionFactory(FakeFactory):
    def __init__(
        self,
        *,
        track: CaptionTrack | None = None,
        error: Exception | None = None,
    ) -> None:
        super().__init__()
        self._track = track
        self._error = error
        self.last_source: StubCaptionSource | None = None

    def create(self, kind: str, *args: object, **kwargs: object) -> MediaSource:
        self.created.append((kind, args[0]))
        source = StubCaptionSource(args[0], track=self._track, error=self._error)
        self.last_source = source
        return source


async def test_captionable_source_attaches_timed_captions_alongside_normalized_audio(
    tmp_path: Path,
) -> None:
    track = CaptionTrack(
        language="en-GB",
        segments=(
            CaptionSegment(text="Hello everyone.", start_seconds=0.5, end_seconds=2.0),
            CaptionSegment(text="Welcome back.", start_seconds=2.5, end_seconds=4.0),
        ),
        is_auto_generated=False,
    )
    factory = CaptionFactory(track=track)
    adapter = IngestionMediaPreparer(
        factory, FakeIngestion(), tmp_path, FakeResolver(PUBLIC_ADDRESS)
    )
    yt_lesson = Lesson.create(
        owner_id=OWNER_ID,
        title="t",
        source_type="youtube",
        media_path="https://youtu.be/dQw4w9WgXcQ",
        language="en-GB",
    )

    prepared = await adapter.prepare(yt_lesson)

    assert prepared.audio == MediaFile(b"normalized-wav", "audio/wav", f"{yt_lesson.id}.wav")
    assert prepared.duration_seconds == 42.5
    assert prepared.has_timed_captions is True
    assert prepared.captions == (
        TranscriptSegment(text="Hello everyone.", start_seconds=0.5, end_seconds=2.0),
        TranscriptSegment(text="Welcome back.", start_seconds=2.5, end_seconds=4.0),
    )
    assert factory.last_source is not None
    assert factory.last_source.requested_languages == ["en-gb"]


async def test_caption_language_with_underscore_is_normalized_before_fetch(
    tmp_path: Path,
) -> None:
    track = CaptionTrack(
        language="en-US",
        segments=(CaptionSegment(text="Normalized lang.", start_seconds=0.0, end_seconds=1.5),),
    )
    factory = CaptionFactory(track=track)
    adapter = IngestionMediaPreparer(
        factory, FakeIngestion(), tmp_path, FakeResolver(PUBLIC_ADDRESS)
    )
    yt_lesson = Lesson.create(
        owner_id=OWNER_ID,
        title="t",
        source_type="youtube",
        media_path="https://youtu.be/dQw4w9WgXcQ",
        language="en_US",
    )

    prepared = await adapter.prepare(yt_lesson)

    assert prepared.has_timed_captions is True
    assert factory.last_source is not None
    assert factory.last_source.requested_languages == ["en-us"]


@pytest.mark.parametrize("raw_language", ["", "   ", "all", "live_chat", "english"])
async def test_blank_or_unsupported_caption_language_skips_caption_fetch_for_stt(
    tmp_path: Path,
    raw_language: str,
) -> None:
    factory = CaptionFactory(error=AssertionError("get_captions must not be called"))
    adapter = IngestionMediaPreparer(
        factory, FakeIngestion(), tmp_path, FakeResolver(PUBLIC_ADDRESS)
    )
    yt_lesson = Lesson.create(
        owner_id=OWNER_ID,
        title="t",
        source_type="youtube",
        media_path="https://youtu.be/dQw4w9WgXcQ",
        language=raw_language,
    )

    prepared = await adapter.prepare(yt_lesson)

    assert prepared.captions is None
    assert prepared.has_timed_captions is False

    assert factory.last_source is not None
    assert factory.last_source.requested_languages == []


@pytest.mark.parametrize(
    "track",
    [
        pytest.param(None, id="no-track"),
        pytest.param(CaptionTrack(language="en", segments=()), id="empty-segments"),
    ],
)
async def test_captionable_source_without_usable_captions_falls_back_to_none(
    tmp_path: Path,
    track: CaptionTrack | None,
) -> None:
    factory = CaptionFactory(track=track)
    adapter = IngestionMediaPreparer(
        factory, FakeIngestion(), tmp_path, FakeResolver(PUBLIC_ADDRESS)
    )

    prepared = await adapter.prepare(lesson("youtube", "https://youtu.be/dQw4w9WgXcQ"))

    assert prepared.captions is None
    assert prepared.has_timed_captions is False


async def test_auto_generated_captions_are_skipped_so_worker_falls_back_to_stt(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    auto_track = CaptionTrack(
        language="en",
        segments=(
            CaptionSegment(text="rain is wet droplets", start_seconds=0.5, end_seconds=0.51),
            CaptionSegment(text="clouds in the", start_seconds=1.0, end_seconds=3.0),
        ),
        is_auto_generated=True,
    )
    factory = CaptionFactory(track=auto_track)
    adapter = IngestionMediaPreparer(
        factory, FakeIngestion(), tmp_path, FakeResolver(PUBLIC_ADDRESS)
    )

    with caplog.at_level("INFO"):
        prepared = await adapter.prepare(lesson("youtube", "https://youtu.be/dQw4w9WgXcQ"))

    assert prepared.audio.buffer == b"normalized-wav"
    assert prepared.captions is None
    assert prepared.has_timed_captions is False
    assert "auto-generated captions" in caplog.text


@pytest.mark.parametrize(
    "caption_error",
    [
        pytest.param(CaptionUnavailableError("Caption fetch timed out"), id="caption-unavailable"),
        pytest.param(ConnectionResetError("upstream reset"), id="transient-io-error"),
    ],
)
async def test_caption_fetch_failure_falls_back_to_none_for_stt(
    tmp_path: Path,
    caption_error: Exception,
    caplog: pytest.LogCaptureFixture,
) -> None:
    factory = CaptionFactory(error=caption_error)
    adapter = IngestionMediaPreparer(
        factory, FakeIngestion(), tmp_path, FakeResolver(PUBLIC_ADDRESS)
    )

    with caplog.at_level("WARNING"):
        prepared = await adapter.prepare(lesson("youtube", "https://youtu.be/dQw4w9WgXcQ"))

    assert prepared.audio.buffer == b"normalized-wav"
    assert prepared.captions is None
    assert prepared.has_timed_captions is False

    assert "falling back to STT" in caplog.text


async def test_ssrf_invalid_media_error_during_caption_fetch_is_not_swallowed(
    tmp_path: Path,
) -> None:
    factory = CaptionFactory(error=InvalidMediaError("The media URL is not allowed"))
    adapter = IngestionMediaPreparer(
        factory, FakeIngestion(), tmp_path, FakeResolver(PUBLIC_ADDRESS)
    )

    with pytest.raises(MediaPreparationError) as caught:
        await adapter.prepare(lesson("youtube", "https://youtu.be/dQw4w9WgXcQ"))

    assert caught.value.permanent is True
    assert "INVALID_MEDIA" in str(caught.value)


async def test_real_youtube_source_captions_skip_transcriber_in_process_media_handler(
    tmp_path: Path,
) -> None:
    import functools

    from app.application.commands.process_media import ProcessMediaCommand
    from app.application.factory import MediaSourceFactory
    from app.application.handlers.process_media_handler import ProcessMediaHandler
    from app.domain.entities.job import Job
    from app.domain.ports.transcriber import (
        TranscriberPort,
        TranscriptionOptions,
        TranscriptionProgressCallback,
        TranscriptionResult,
    )
    from app.domain.services.ingestion_template import StandardMediaIngestion
    from app.domain.value_objects.job_status import JobStatus
    from app.domain.value_objects.lesson_status import LessonStatus
    from app.domain.value_objects.source_type import SourceType
    from app.infrastructure.adapters.sources.youtube_source import YouTubeSource
    from app.infrastructure.memory.in_memory_job_repository import InMemoryJobRepository
    from app.infrastructure.memory.in_memory_job_transactions import InMemoryJobTransactions
    from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
    from tests.fakes.fake_audio_processor import FakeAudioProcessor
    from tests.fakes.fake_downloader import FakeCaptionProvider, FakeDownloader

    class ForbiddenTranscriber(TranscriberPort):
        @property
        def fingerprint(self) -> str:
            return "forbidden:v1"

        async def transcribe(
            self,
            media: MediaFile,
            options: TranscriptionOptions | None = None,
            on_progress: TranscriptionProgressCallback | None = None,
        ) -> TranscriptionResult:
            raise AssertionError("STT must be skipped when YouTubeSource provides timed captions")

    downloader = FakeDownloader(duration_seconds=12.5)
    caption_provider = FakeCaptionProvider.with_sample_english_track()
    audio_processor = FakeAudioProcessor(duration_seconds=12.5)

    factory = MediaSourceFactory()
    factory.register(
        SourceType.YOUTUBE,
        functools.partial(
            YouTubeSource,
            downloader=downloader,
            caption_port=caption_provider,
        ),
    )
    ingestion = StandardMediaIngestion(audio_processor, max_size_bytes=50 * 1024 * 1024)
    preparer_adapter = IngestionMediaPreparer(
        factory,
        ingestion,
        tmp_path,
        resolve=FakeResolver(PUBLIC_ADDRESS),
    )

    lessons = InMemoryLessonRepository()
    jobs = InMemoryJobRepository()
    tx = InMemoryJobTransactions(jobs, lessons)

    yt_lesson = Lesson.create(
        owner_id=OWNER_ID,
        title="YouTube with captions",
        source_type=SourceType.YOUTUBE,
        media_path="https://youtu.be/dQw4w9WgXcQ",
        language="en",
    )
    yt_lesson.mark_processing()
    await lessons.save(yt_lesson)
    job = Job.create(lesson_id=yt_lesson.id, owner_id=OWNER_ID)
    await jobs.save(job)

    handler = ProcessMediaHandler(tx, preparer_adapter, ForbiddenTranscriber())
    done_job = await handler.handle(ProcessMediaCommand(job_id=job.id, attempt=job.attempt))

    assert done_job is not None
    assert done_job.status is JobStatus.DONE
    saved_lesson = await lessons.find_by_id(yt_lesson.id)
    assert saved_lesson is not None
    assert saved_lesson.status is LessonStatus.READY
    assert [s.text for s in saved_lesson.sentences] == [
        "Hello world.",
        "Welcome to dictation.",
    ]
    assert caption_provider.requests == [("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "en")]
    assert len(audio_processor.extract_calls) == 1


async def test_youtube_captions_exceeding_audio_duration_are_clamped_and_dropped_by_pipeline(
    tmp_path: Path,
) -> None:
    import functools

    from app.application.commands.process_media import ProcessMediaCommand
    from app.application.factory import MediaSourceFactory
    from app.application.handlers.process_media_handler import ProcessMediaHandler
    from app.domain.entities.job import Job
    from app.domain.ports.transcriber import (
        TranscriberPort,
        TranscriptionOptions,
        TranscriptionProgressCallback,
        TranscriptionResult,
    )
    from app.domain.services.ingestion_template import StandardMediaIngestion
    from app.domain.value_objects.job_status import JobStatus
    from app.domain.value_objects.lesson_status import LessonStatus
    from app.domain.value_objects.source_type import SourceType
    from app.infrastructure.adapters.sources.youtube_source import YouTubeSource
    from app.infrastructure.memory.in_memory_job_repository import InMemoryJobRepository
    from app.infrastructure.memory.in_memory_job_transactions import InMemoryJobTransactions
    from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
    from tests.fakes.fake_audio_processor import FakeAudioProcessor
    from tests.fakes.fake_downloader import FakeCaptionProvider, FakeDownloader

    class ForbiddenTranscriber(TranscriberPort):
        @property
        def fingerprint(self) -> str:
            return "forbidden:v1"

        async def transcribe(
            self,
            media: MediaFile,
            options: TranscriptionOptions | None = None,
            on_progress: TranscriptionProgressCallback | None = None,
        ) -> TranscriptionResult:
            raise AssertionError("STT must be skipped when YouTubeSource provides timed captions")

    audio_duration = 10.0
    overflow_track = CaptionTrack(
        language="en",
        segments=(
            CaptionSegment(text="Inside audio bounds.", start_seconds=0.5, end_seconds=4.0),
            CaptionSegment(text="Extends past audio end.", start_seconds=8.0, end_seconds=12.5),
            CaptionSegment(text="Starts after audio ended.", start_seconds=11.0, end_seconds=13.0),
        ),
        is_auto_generated=False,
    )

    factory = MediaSourceFactory()
    factory.register(
        SourceType.YOUTUBE,
        functools.partial(
            YouTubeSource,
            downloader=FakeDownloader(duration_seconds=audio_duration),
            caption_port=FakeCaptionProvider(track=overflow_track),
        ),
    )
    ingestion = StandardMediaIngestion(
        FakeAudioProcessor(duration_seconds=audio_duration),
        max_size_bytes=50 * 1024 * 1024,
    )
    preparer_adapter = IngestionMediaPreparer(
        factory,
        ingestion,
        tmp_path,
        resolve=FakeResolver(PUBLIC_ADDRESS),
    )

    lessons = InMemoryLessonRepository()
    jobs = InMemoryJobRepository()
    tx = InMemoryJobTransactions(jobs, lessons)

    yt_lesson = Lesson.create(
        owner_id=OWNER_ID,
        title="YouTube with long captions",
        source_type=SourceType.YOUTUBE,
        media_path="https://youtu.be/dQw4w9WgXcQ",
        language="en",
    )
    yt_lesson.mark_processing()
    await lessons.save(yt_lesson)
    job = Job.create(lesson_id=yt_lesson.id, owner_id=OWNER_ID)
    await jobs.save(job)

    handler = ProcessMediaHandler(tx, preparer_adapter, ForbiddenTranscriber())
    done_job = await handler.handle(ProcessMediaCommand(job_id=job.id, attempt=job.attempt))

    assert done_job is not None
    assert done_job.status is JobStatus.DONE
    saved_lesson = await lessons.find_by_id(yt_lesson.id)
    assert saved_lesson is not None
    assert saved_lesson.status is LessonStatus.READY
    assert saved_lesson.duration_seconds == pytest.approx(audio_duration)
    assert [
        (sentence.text, sentence.start_seconds, sentence.end_seconds)
        for sentence in saved_lesson.sentences
    ] == [
        ("Inside audio bounds.", 0.5, 4.0),
        ("Extends past audio end.", 8.0, 10.0),
    ]


# --- keeping the fetched bytes so the player can play them ----------------


async def test_media_fetched_from_a_url_is_kept_for_playback(tmp_path: Path) -> None:
    """The point of the whole thing: a YouTube lesson ends up with audio to play.

    Stored under the derived name both sides compute, with the extension taken
    from the MIME type -- `audio/mp4` here, so `.m4a`.
    """
    storage = FakeMediaStorage()
    adapter, _ = preparer(tmp_path, storage=storage)
    yt = lesson(source_type="youtube", media_path="https://example.com/a-talk")

    await adapter.prepare(yt)

    expected = fetched_media_path(yt.owner_id, yt.id, "m4a")
    assert storage.files[expected] == FETCHED.buffer


async def test_the_bytes_kept_are_the_download_not_the_ffmpeg_output(tmp_path: Path) -> None:
    """The WAV is 16 kHz mono for a speech model: bigger than the source and
    worse to listen to. What gets stored is what was downloaded."""
    storage = FakeMediaStorage()
    adapter, _ = preparer(tmp_path, storage=storage)
    yt = lesson(source_type="youtube", media_path="https://example.com/a-talk")

    prepared = await adapter.prepare(yt)

    stored = storage.files[fetched_media_path(yt.owner_id, yt.id, "m4a")]
    assert stored == FETCHED.buffer
    assert stored != prepared.audio.buffer


async def test_an_upload_is_not_copied_a_second_time(tmp_path: Path) -> None:
    """A `local_file` lesson already has its file at `media_path`."""
    storage = FakeMediaStorage()
    adapter, _ = preparer(tmp_path, storage=storage)
    local = lesson()

    await adapter.prepare(local)

    assert storage.files == {}


async def test_a_storage_failure_does_not_fail_the_job(tmp_path: Path) -> None:
    """The audio was fetched, converted and is about to be transcribed.

    Throwing that away because the disk is full would turn a lesson that works
    into a failed one. The lesson just ends up with no audio to play.
    """
    storage = FakeMediaStorage()
    storage.save_stream = _raise_disk_full  # type: ignore[method-assign]
    adapter, _ = preparer(tmp_path, storage=storage)
    yt = lesson(source_type="youtube", media_path="https://example.com/a-talk")

    prepared = await adapter.prepare(yt)

    assert prepared.audio.buffer, "the job carries on with the processed audio"


async def test_an_unexpected_mime_type_is_skipped_not_guessed(tmp_path: Path) -> None:
    """Storing an unknown extension would put a file where no reader looks.

    `fetched_media_candidates` only tries the four allowlisted names, so a file
    written as `.webm` would be invisible: better to keep nothing and say so in
    the log than to fill the disk with files nothing can serve.
    """
    storage = FakeMediaStorage()
    odd = MediaFile(buffer=b"opus-bytes", mime_type="audio/webm", filename="a.webm")
    adapter, _ = preparer(tmp_path, ingestion=FakeIngestion(media=odd), storage=storage)
    yt = lesson(source_type="youtube", media_path="https://example.com/a-talk")

    await adapter.prepare(yt)

    assert storage.files == {}


async def test_without_storage_the_preparer_behaves_exactly_as_before(tmp_path: Path) -> None:
    """A worker wired without storage still processes media; it just keeps none."""
    adapter, _ = preparer(tmp_path)
    yt = lesson(source_type="youtube", media_path="https://example.com/a-talk")

    prepared = await adapter.prepare(yt)

    assert prepared.audio.buffer


async def _raise_disk_full(*_args: object, **_kwargs: object) -> int:
    raise OSError("no space left on device")
