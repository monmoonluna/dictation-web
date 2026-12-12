"""Unit tests for UploadLesson use case: fail-fast checks, commit, and rollback."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from app.application.use_cases.manage_lessons import CreateLesson
from app.application.use_cases.upload_lesson import UploadLesson, UploadLessonCommand
from app.domain.entities.lesson import Lesson
from app.domain.exceptions import (
    InvalidLessonError,
    InvalidMediaError,
    MediaTooLargeError,
    UnsupportedMediaFormatError,
)
from app.domain.value_objects.lesson_level import LessonLevel
from app.domain.value_objects.lesson_status import LessonStatus
from app.domain.value_objects.source_type import SourceType
from app.infrastructure.media.ingestion_media_preparer import IngestionMediaPreparer
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.memory.in_memory_unit_of_work import InMemoryUnitOfWork
from app.infrastructure.storage.local_media_storage import LocalMediaStorage
from tests.fakes.fake_media_storage import FakeMediaStorage

OWNER_ID = uuid.uuid4()
VALID_MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00valid-mp3-audio-payload"
VALID_WAV = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00audio-bytes"
VALID_MP4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom-video"


async def _stream(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


async def _chunked(data: bytes, size: int) -> AsyncIterator[bytes]:
    for idx in range(0, len(data), size):
        yield data[idx : idx + size]


class _FailingSaveRepository(InMemoryLessonRepository):
    def __init__(self, error: Exception) -> None:
        super().__init__()
        self._error = error

    async def save(self, entity: Lesson) -> Lesson:
        raise self._error


class _FailingUnitOfWork(InMemoryUnitOfWork):
    def __init__(
        self,
        *,
        commit_error: Exception | None = None,
        rollback_error: Exception | None = None,
    ) -> None:
        super().__init__()
        self._commit_error = commit_error
        self._rollback_error = rollback_error

    async def commit(self) -> None:
        if self._commit_error is not None:
            raise self._commit_error
        await super().commit()

    async def rollback(self) -> None:
        await super().rollback()
        if self._rollback_error is not None:
            raise self._rollback_error


async def test_upload_lesson_persists_media_creates_draft_lesson_and_commits() -> None:
    repo = InMemoryLessonRepository()
    storage = FakeMediaStorage()
    uow = InMemoryUnitOfWork()
    use_case = UploadLesson(CreateLesson(repo), storage, uow, max_size_bytes=1024 * 1024)

    lesson = await use_case.execute(
        UploadLessonCommand(
            user_id=OWNER_ID,
            title="Morning News",
            filename="Morning_News.MP3",
            chunks=_stream(VALID_MP3[:6], VALID_MP3[6:]),
            language="en",
            level=LessonLevel.B1,
            tags=["news", "ielts"],
        )
    )

    assert lesson.owner_id == OWNER_ID
    assert lesson.title == "Morning News"
    assert lesson.source_type is SourceType.LOCAL_FILE
    assert lesson.status is LessonStatus.DRAFT
    assert lesson.level is LessonLevel.B1
    assert lesson.tags == ["news", "ielts"]
    assert lesson.media_path.startswith(f"{OWNER_ID}/")
    assert lesson.media_path.endswith(".mp3")
    assert storage.files == {lesson.media_path: VALID_MP3}
    assert uow.commits == 1
    assert uow.rollbacks == 0
    assert await repo.find_by_id(lesson.id) is not None


@pytest.mark.parametrize(
    ("filename", "payload"),
    [("clip.wav", VALID_WAV), ("video.mp4", VALID_MP4)],
)
async def test_upload_lesson_handles_magic_bytes_split_across_tiny_chunks(
    filename: str,
    payload: bytes,
) -> None:
    repo = InMemoryLessonRepository()
    storage = FakeMediaStorage()
    uow = InMemoryUnitOfWork()
    use_case = UploadLesson(CreateLesson(repo), storage, uow, max_size_bytes=1024 * 1024)

    lesson = await use_case.execute(
        UploadLessonCommand(
            user_id=OWNER_ID,
            title="Split Header",
            filename=filename,
            chunks=_chunked(payload, 2),
        )
    )

    assert storage.files[lesson.media_path] == payload
    assert uow.commits == 1


async def test_upload_lesson_rejects_blank_title_before_touching_storage() -> None:
    repo = InMemoryLessonRepository()
    storage = FakeMediaStorage()
    uow = InMemoryUnitOfWork()
    use_case = UploadLesson(CreateLesson(repo), storage, uow, max_size_bytes=1024)

    with pytest.raises(InvalidLessonError):
        await use_case.execute(
            UploadLessonCommand(
                user_id=OWNER_ID,
                title="   ",
                filename="talk.mp3",
                chunks=_stream(VALID_MP3),
            )
        )

    assert storage.saved_paths == []
    assert uow.commits == 0


@pytest.mark.parametrize(
    ("filename", "expected_error"),
    [
        ("../escape.mp3", InvalidMediaError),
        (".mp3", InvalidMediaError),
        ("notes.txt", UnsupportedMediaFormatError),
    ],
)
async def test_upload_lesson_rejects_unsafe_filename_and_bad_extension_before_storage(
    filename: str,
    expected_error: type[Exception],
) -> None:
    repo = InMemoryLessonRepository()
    storage = FakeMediaStorage()
    uow = InMemoryUnitOfWork()
    use_case = UploadLesson(CreateLesson(repo), storage, uow, max_size_bytes=1024)

    with pytest.raises(expected_error):
        await use_case.execute(
            UploadLessonCommand(
                user_id=OWNER_ID,
                title="Valid Title",
                filename=filename,
                chunks=_stream(VALID_MP3),
            )
        )

    assert storage.saved_paths == []
    assert uow.commits == 0


async def test_upload_lesson_rejects_empty_and_spoofed_magic_bytes_before_storage() -> None:
    repo = InMemoryLessonRepository()
    storage = FakeMediaStorage()
    uow = InMemoryUnitOfWork()
    use_case = UploadLesson(CreateLesson(repo), storage, uow, max_size_bytes=1024)

    with pytest.raises(InvalidMediaError, match="cannot be empty"):
        await use_case.execute(
            UploadLessonCommand(
                user_id=OWNER_ID,
                title="Empty",
                filename="empty.mp3",
                chunks=_stream(b""),
            )
        )

    with pytest.raises(UnsupportedMediaFormatError, match="declared format 'mp3'"):
        await use_case.execute(
            UploadLessonCommand(
                user_id=OWNER_ID,
                title="Spoofed",
                filename="spoofed.mp3",
                chunks=_stream(b"plain text disguised as mp3"),
            )
        )

    assert storage.saved_paths == []
    assert uow.commits == 0


async def test_upload_lesson_rejects_prefix_over_tiny_max_size_before_storage() -> None:
    repo = InMemoryLessonRepository()
    storage = FakeMediaStorage()
    uow = InMemoryUnitOfWork()
    use_case = UploadLesson(CreateLesson(repo), storage, uow, max_size_bytes=8)

    with pytest.raises(MediaTooLargeError):
        await use_case.execute(
            UploadLessonCommand(
                user_id=OWNER_ID,
                title="Too Big Prefix",
                filename="talk.mp3",
                chunks=_stream(VALID_MP3),
            )
        )

    assert storage.saved_paths == []
    assert uow.commits == 0


async def test_upload_lesson_deletes_file_and_rolls_back_when_create_lesson_fails() -> None:
    repo = _FailingSaveRepository(RuntimeError("db write failed"))
    storage = FakeMediaStorage()
    uow = InMemoryUnitOfWork()
    use_case = UploadLesson(CreateLesson(repo), storage, uow, max_size_bytes=1024)

    with pytest.raises(RuntimeError, match="db write failed"):
        await use_case.execute(
            UploadLessonCommand(
                user_id=OWNER_ID,
                title="Fails DB",
                filename="talk.mp3",
                chunks=_stream(VALID_MP3),
            )
        )

    assert storage.files == {}
    assert len(storage.saved_paths) == 1
    assert storage.deleted_paths == storage.saved_paths
    assert uow.commits == 0
    assert uow.rollbacks == 1


async def test_upload_lesson_deletes_file_and_rolls_back_when_uow_commit_fails() -> None:
    repo = InMemoryLessonRepository()
    storage = FakeMediaStorage()
    uow = _FailingUnitOfWork(commit_error=RuntimeError("commit lost connection"))
    use_case = UploadLesson(CreateLesson(repo), storage, uow, max_size_bytes=1024)

    with pytest.raises(RuntimeError, match="commit lost connection"):
        await use_case.execute(
            UploadLessonCommand(
                user_id=OWNER_ID,
                title="Fails Commit",
                filename="talk.mp3",
                chunks=_stream(VALID_MP3),
            )
        )

    assert storage.files == {}
    assert len(storage.saved_paths) == 1
    assert storage.deleted_paths == storage.saved_paths
    assert uow.rollbacks == 1


async def test_upload_lesson_preserves_original_error_when_rollback_or_delete_fails() -> None:
    repo = _FailingSaveRepository(RuntimeError("original create error"))
    storage = FakeMediaStorage(fail_delete_with=OSError("disk busy"))
    uow = _FailingUnitOfWork(rollback_error=RuntimeError("rollback error"))
    use_case = UploadLesson(CreateLesson(repo), storage, uow, max_size_bytes=1024)

    with pytest.raises(RuntimeError, match="original create error"):
        await use_case.execute(
            UploadLessonCommand(
                user_id=OWNER_ID,
                title="Rollback Failure",
                filename="talk.mp3",
                chunks=_stream(VALID_MP3),
            )
        )

    assert storage.deleted_paths == storage.saved_paths
    assert uow.rollbacks == 1


async def test_uploaded_lesson_is_accepted_by_local_storage_and_ingestion_media_preparer(
    tmp_path: Path,
) -> None:
    class _Factory:
        def __init__(self) -> None:
            self.created: list[tuple[str, object]] = []

        def create(self, kind: str, *args: object, **kwargs: object) -> object:
            self.created.append((kind, args[0]))
            return object()

    class _Audio:
        buffer = b"wav"
        format = "wav"
        duration_seconds = 1.0

    class _Ingested:
        processed_audio = _Audio()

    class _Ingestion:
        async def ingest(self, source: object) -> _Ingested:
            return _Ingested()

    repo = InMemoryLessonRepository()
    storage = LocalMediaStorage(tmp_path)
    uow = InMemoryUnitOfWork()
    use_case = UploadLesson(CreateLesson(repo), storage, uow, max_size_bytes=1024 * 1024)

    lesson = await use_case.execute(
        UploadLessonCommand(
            user_id=OWNER_ID,
            title="Worker Roundtrip",
            filename="talk.mp3",
            chunks=_stream(VALID_MP3),
        )
    )

    factory = _Factory()
    preparer = IngestionMediaPreparer(factory, _Ingestion(), tmp_path)  # type: ignore[arg-type]
    await preparer.prepare(lesson)

    expected_file = (tmp_path / lesson.media_path).resolve()
    assert expected_file.read_bytes() == VALID_MP3
    assert factory.created == [("local_file", expected_file)]
