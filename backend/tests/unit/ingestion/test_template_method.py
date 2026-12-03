"""Unit tests for MediaIngestionTemplate (Template Method pattern)."""

from __future__ import annotations

import ast
import asyncio
import hashlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.api.middleware.error_handlers import STATUS_BY_ERROR
from app.container import _FFMPEG_SEMAPHORES, get_audio_processor, get_media_ingestion
from app.domain.exceptions import (
    AudioProcessingError,
    AudioProcessorBusyError,
    InvalidMediaError,
    MediaDurationExceededError,
    MediaTooLargeError,
    MediaUndecodableError,
    MediaUnreadableError,
    UnsupportedMediaFormatError,
)
from app.domain.ports.audio_processor import AudioProcessorPort, ProcessedAudio
from app.domain.ports.media_source import ALLOWED_MEDIA_FORMATS, MediaFile, MediaSource
from app.domain.services.ingestion_template import (
    DEFAULT_ALLOWED_FORMATS,
    DEFAULT_MAX_DURATION_SECONDS,
    IngestedMedia,
    MediaIngestionTemplate,
    StandardMediaIngestion,
)
from app.infrastructure.adapters.ffmpeg_adapter import (
    DEFAULT_FFMPEG_MAX_CONCURRENCY,
    DEFAULT_FFMPEG_QUEUE_TIMEOUT_SECONDS,
    DEFAULT_FFMPEG_TIMEOUT_SECONDS,
    FFmpegAdapter,
    LoopSemaphoreRegistry,
)
from app.infrastructure.adapters.sources.local_file_source import (
    ALLOWED_MIME_TYPES,
    LocalFileSource,
)
from app.infrastructure.config.settings import Settings
from tests.fakes.fake_audio_processor import FakeAudioProcessor
from tests.fakes.fake_media_source import FakeMediaSource

TEST_MAX_SIZE_BYTES = 50 * 1024 * 1024


def test_audio_and_duration_exceptions_expose_stable_error_codes() -> None:
    assert issubclass(MediaUndecodableError, InvalidMediaError)
    assert MediaDurationExceededError.code == "MEDIA_DURATION_EXCEEDED"
    assert MediaUndecodableError.code == "MEDIA_UNDECODABLE"
    assert AudioProcessingError.code == "AUDIO_PROCESSING_ERROR"
    assert AudioProcessorBusyError.code == "AUDIO_PROCESSOR_BUSY"
    assert STATUS_BY_ERROR[MediaDurationExceededError] == 400
    assert STATUS_BY_ERROR[MediaUndecodableError] == 422
    assert STATUS_BY_ERROR[AudioProcessingError] == 502
    assert STATUS_BY_ERROR[AudioProcessorBusyError] == 503


def test_container_wires_audio_processor_and_media_ingestion() -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
        max_upload_size_mb=80,
        max_media_duration_seconds=600.0,
        ffmpeg_timeout_seconds=45.0,
        ffmpeg_queue_timeout_seconds=15.0,
        ffmpeg_max_concurrency=3,
    )
    processor = get_audio_processor(settings=settings)
    processor_two = get_audio_processor(settings=settings)
    pipeline = get_media_ingestion(settings=settings, audio_processor=processor)

    assert isinstance(processor, AudioProcessorPort)
    assert processor._timeout_seconds == 45.0
    assert processor._queue_timeout_seconds == 15.0

    async def resolve_same_loop() -> tuple[asyncio.Semaphore, asyncio.Semaphore]:
        return processor._get_semaphore(), processor_two._get_semaphore()

    sem_a, sem_b = asyncio.run(resolve_same_loop())
    sem_other_loop, _ = asyncio.run(resolve_same_loop())
    assert sem_a is sem_b
    assert sem_a is not sem_other_loop

    assert isinstance(pipeline, StandardMediaIngestion)
    assert pipeline._max_size_bytes == 80 * 1024 * 1024
    assert pipeline._max_duration_seconds == 600.0


def test_container_prunes_closed_contended_event_loops() -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
        ffmpeg_max_concurrency=1,
    )
    processor = get_audio_processor(settings=settings)

    async def contend_and_finish() -> asyncio.AbstractEventLoop:
        sem = processor._get_semaphore()
        await sem.acquire()
        waiter = asyncio.create_task(sem.acquire())
        await asyncio.sleep(0)
        sem.release()
        await waiter
        sem.release()
        return asyncio.get_running_loop()

    closed_loop = asyncio.run(contend_and_finish())
    assert closed_loop.is_closed()

    async def trigger_prune() -> asyncio.AbstractEventLoop:
        processor._get_semaphore()
        return asyncio.get_running_loop()

    live_loop = asyncio.run(trigger_prune())
    assert closed_loop not in _FFMPEG_SEMAPHORES
    assert live_loop in _FFMPEG_SEMAPHORES


def test_loop_semaphore_registry_supports_non_weakref_loops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _SlotsOnlyLoop:
        """Mimics uvloop.Loop, which does not support weak references."""

        __slots__ = ("_closed",)

        def __init__(self) -> None:
            self._closed = False

        def is_closed(self) -> bool:
            return self._closed

    registry = LoopSemaphoreRegistry()
    loop_a = _SlotsOnlyLoop()
    loop_b = _SlotsOnlyLoop()

    monkeypatch.setattr(asyncio, "get_running_loop", lambda: loop_a)
    sem_a1 = registry.get(2)
    sem_a2 = registry.get(2)
    assert sem_a1 is sem_a2
    assert loop_a in registry

    loop_a._closed = True
    monkeypatch.setattr(asyncio, "get_running_loop", lambda: loop_b)
    sem_b = registry.get(2)
    assert sem_b is not sem_a1
    assert loop_a not in registry
    assert loop_b in registry


def _find_internal_app_imports(source: str) -> list[str]:
    tree = ast.parse(source)
    app_imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            app_imports.extend(
                alias.name
                for alias in node.names
                if alias.name.startswith("app.") or alias.name == "app"
            )
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                app_imports.append(f"{'.' * node.level}{node.module or ''}")
            elif node.module and (node.module.startswith("app.") or node.module == "app"):
                app_imports.append(node.module)
    return app_imports


def test_settings_module_is_a_leaf_without_app_imports() -> None:
    settings_path = (
        Path(__file__).resolve().parents[3] / "app" / "infrastructure" / "config" / "settings.py"
    )
    assert _find_internal_app_imports(settings_path.read_text(encoding="utf-8")) == []
    # Verify the AST guard also catches relative imports (node.level > 0)
    assert _find_internal_app_imports("from ..adapters import ffmpeg_adapter\n") == ["..adapters"]
    assert _find_internal_app_imports("from . import constants\n") == ["."]


def test_container_semaphore_does_not_evict_within_same_event_loop() -> None:
    async def check_no_eviction() -> None:
        settings_list = [
            Settings(
                database_url="postgresql+asyncpg://test:test@localhost:5432/test",
                ffmpeg_max_concurrency=n,
            )
            for n in range(1, 7)
        ]
        first = get_audio_processor(settings=settings_list[0])._get_semaphore()
        for s in settings_list[1:]:
            get_audio_processor(settings=s)._get_semaphore()
        again = get_audio_processor(settings=settings_list[0])._get_semaphore()
        assert first is again

    asyncio.run(check_no_eviction())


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


def test_template_ingests_zero_source_duration_in_single_extract_pass() -> None:
    fake_source = FakeMediaSource(filename="upload.mp3", media_format="mp3", duration_seconds=0.0)
    fake_processor = FakeAudioProcessor(duration_seconds=42.5)
    pipeline = StandardMediaIngestion(fake_processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    result = asyncio.run(pipeline.ingest(fake_source))

    assert fake_processor.probe_calls == []
    assert len(fake_processor.extract_calls) == 1
    assert not hasattr(result, "metadata")
    assert result.source_format == "mp3"
    assert result.source_size_bytes == len(result.media.buffer)
    assert result.processed_audio.duration_seconds == 42.5
    assert result.duration_seconds == 42.5


def test_template_rejects_excessive_duration_when_metadata_is_zero_in_single_pass() -> None:
    fake_source = FakeMediaSource(filename="long.mp3", media_format="mp3", duration_seconds=0.0)
    fake_processor = FakeAudioProcessor(duration_seconds=3600.0)
    pipeline = StandardMediaIngestion(
        fake_processor,
        max_size_bytes=TEST_MAX_SIZE_BYTES,
        max_duration_seconds=900.0,
    )

    with pytest.raises(MediaDurationExceededError, match="exceeds limit") as exc_info:
        asyncio.run(pipeline.ingest(fake_source))

    assert exc_info.value.code == "MEDIA_DURATION_EXCEEDED"
    assert fake_processor.probe_calls == []
    assert len(fake_processor.extract_calls) == 1


@pytest.mark.parametrize("bad_duration", [0.0, -1.0, float("nan"), float("inf")])
def test_template_rejects_invalid_extracted_duration(bad_duration: float) -> None:
    fake_source = FakeMediaSource(filename="bad.mp3", media_format="mp3", duration_seconds=0.0)
    fake_processor = FakeAudioProcessor(duration_seconds=bad_duration)
    pipeline = StandardMediaIngestion(fake_processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    with pytest.raises(InvalidMediaError):
        asyncio.run(pipeline.ingest(fake_source))

    assert fake_processor.probe_calls == []
    assert len(fake_processor.extract_calls) == 1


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


def test_template_rejects_zero_extracted_duration() -> None:
    fake_source = FakeMediaSource(filename="zero.mp3", media_format="mp3", duration_seconds=10.0)
    fake_processor = FakeAudioProcessor(duration_seconds=0.0)
    pipeline = StandardMediaIngestion(fake_processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    with pytest.raises(InvalidMediaError, match="positive"):
        asyncio.run(pipeline.ingest(fake_source))

    assert fake_processor.probe_calls == []


def test_template_exposes_explicit_source_fields_and_processed_duration() -> None:
    class SlightlyBiggerFetch(MediaIngestionTemplate):
        async def fetch(self, source: MediaSource) -> MediaFile:
            media = await source.get_media()
            return MediaFile(
                buffer=media.buffer + b"1234",
                mime_type=media.mime_type,
                filename=media.filename,
            )

    fake_source = FakeMediaSource(filename="drift.mp3", media_format="MP3", duration_seconds=10.0)
    fake_processor = FakeAudioProcessor(duration_seconds=45.0)
    pipeline = SlightlyBiggerFetch(fake_processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    result = asyncio.run(pipeline.ingest(fake_source))

    assert not hasattr(result, "metadata")
    assert result.source_format == "mp3"
    assert result.source_size_bytes == len(result.media.buffer)
    assert result.processed_audio.duration_seconds == 45.0
    assert result.duration_seconds == 45.0


def test_allowed_formats_and_default_duration_share_single_source_of_truth() -> None:
    assert DEFAULT_ALLOWED_FORMATS is ALLOWED_MEDIA_FORMATS
    assert frozenset(ALLOWED_MIME_TYPES) == DEFAULT_ALLOWED_FORMATS
    assert Settings.model_fields["max_media_duration_seconds"].default == (
        DEFAULT_MAX_DURATION_SECONDS
    )
    assert Settings.model_fields["ffmpeg_timeout_seconds"].default == DEFAULT_FFMPEG_TIMEOUT_SECONDS
    assert Settings.model_fields["ffmpeg_queue_timeout_seconds"].default == (
        DEFAULT_FFMPEG_QUEUE_TIMEOUT_SECONDS
    )
    assert Settings.model_fields["ffmpeg_max_concurrency"].default == DEFAULT_FFMPEG_MAX_CONCURRENCY


def test_template_normalizes_custom_allowed_formats() -> None:
    fake_source = FakeMediaSource(filename="song.mp3", media_format="mp3", duration_seconds=12.0)
    fake_processor = FakeAudioProcessor(duration_seconds=12.0)
    pipeline = StandardMediaIngestion(
        fake_processor,
        max_size_bytes=TEST_MAX_SIZE_BYTES,
        allowed_formats=frozenset({" MP3 ", "WAV"}),
    )

    result = asyncio.run(pipeline.ingest(fake_source))
    assert result.duration_seconds == 12.0


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_upload_size_mb": 0},
        {"max_media_duration_seconds": -1.0},
        {"max_media_duration_seconds": float("nan")},
        {"max_media_duration_seconds": 3601.0},
        {"ffmpeg_timeout_seconds": 0.0},
        {"ffmpeg_timeout_seconds": float("inf")},
        {"ffmpeg_queue_timeout_seconds": 0.0},
        {"ffmpeg_queue_timeout_seconds": float("nan")},
        {"ffmpeg_max_concurrency": 0},
    ],
)
def test_settings_rejects_invalid_media_limits(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql+asyncpg://test:test@localhost:5432/test",
            **kwargs,  # type: ignore[arg-type]
        )


def test_standard_ingestion_with_local_file_source_single_pass_and_fields(
    tmp_path: Path,
) -> None:
    mp3_path = tmp_path / "lesson.mp3"
    payload = b"ID3\x04\x00\x00\x00\x00\x00\x00real-local-file-bytes"
    mp3_path.write_bytes(payload)

    source = LocalFileSource(mp3_path, max_size_bytes=TEST_MAX_SIZE_BYTES)
    processor = FakeAudioProcessor(duration_seconds=35.0)
    pipeline = StandardMediaIngestion(processor, max_size_bytes=TEST_MAX_SIZE_BYTES)

    result = asyncio.run(pipeline.ingest(source))

    assert processor.probe_calls == []
    assert len(processor.extract_calls) == 1
    assert not hasattr(result, "metadata")
    assert result.source_format == "mp3"
    assert result.source_size_bytes == len(payload)
    assert result.processed_audio.duration_seconds == 35.0
    assert result.duration_seconds == 35.0
    assert result.content_hash == hashlib.sha256(payload).hexdigest()


def test_standard_ingestion_with_ffmpeg_adapter_acquires_semaphore_once_and_fail_fasts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _CountingSemaphore(asyncio.Semaphore):
        def __init__(self, value: int = 1) -> None:
            super().__init__(value)
            self.acquire_count = 0

        async def acquire(self) -> bool:
            self.acquire_count += 1
            return await super().acquire()

    class _StubProc:
        def __init__(self, returncode: int, stdout: bytes = b"") -> None:
            self.returncode = returncode
            self._stdout = stdout

        async def communicate(self) -> tuple[bytes, bytes]:
            return self._stdout, b""

    mp3_path = tmp_path / "long.mp3"
    mp3_path.write_bytes(b"ID3\x04\x00\x00\x00\x00\x00\x00long-audio")

    recorded_bins: list[str] = []

    async def fake_exec(*args: str, **kwargs: object) -> _StubProc:
        recorded_bins.append(args[0])
        return _StubProc(returncode=0, stdout=b"950.0\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    async def run() -> _CountingSemaphore:
        sem = _CountingSemaphore(1)
        source = LocalFileSource(mp3_path, max_size_bytes=TEST_MAX_SIZE_BYTES)
        adapter = FFmpegAdapter(semaphore=sem)
        pipeline = StandardMediaIngestion(
            adapter,
            max_size_bytes=TEST_MAX_SIZE_BYTES,
            max_duration_seconds=900.0,
        )
        with pytest.raises(MediaDurationExceededError):
            await pipeline.ingest(source)
        return sem

    sem = asyncio.run(run())
    assert sem.acquire_count == 1
    assert recorded_bins == ["ffprobe"]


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
