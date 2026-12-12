"""Tests for DeleteLesson cleaning up stored local_file media after DB deletion."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_audit_log, get_current_user
from app.api.dependencies.jobs import get_unit_of_work
from app.api.dependencies.transcription import get_lesson_repository
from app.application.use_cases.manage_lessons import DeleteLesson
from app.container import get_media_storage, get_settings
from app.domain.entities.lesson import Lesson
from app.domain.entities.user import User
from app.domain.services.media_source_guard import (
    fetched_media_candidates,
    fetched_media_path,
    issue_local_media_path,
)
from app.domain.value_objects.email import Email
from app.domain.value_objects.password_hash import PasswordHash
from app.domain.value_objects.role import Role
from app.domain.value_objects.source_type import SourceType
from app.infrastructure.config.settings import Settings
from app.infrastructure.memory.in_memory_audit_log import InMemoryAuditLog
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.memory.in_memory_unit_of_work import InMemoryUnitOfWork
from app.infrastructure.storage.local_media_storage import LocalMediaStorage
from app.main import create_app
from tests.fakes.fake_media_storage import FakeMediaStorage

OWNER_ID = uuid.uuid4()
ADMIN_ID = uuid.uuid4()
HASH = PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$" + "x" * 60)
VALID_MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00delete-cleanup-payload"


def _a_user(user_id: uuid.UUID, role: Role = Role.USER) -> User:
    return User(
        id=user_id,
        email=Email(f"{user_id.hex[:8]}@example.com"),
        password_hash=HASH,
        full_name="Tester",
        is_active=True,
        role=role,
    )


def _make_lesson(
    *,
    owner_id: uuid.UUID = OWNER_ID,
    source_type: SourceType = SourceType.LOCAL_FILE,
    media_path: str | None = None,
) -> Lesson:
    resolved_path = (
        media_path
        if media_path is not None
        else (
            issue_local_media_path(owner_id, "mp3")
            if source_type is SourceType.LOCAL_FILE
            else "https://www.youtube.com/watch?v=abc"
        )
    )
    return Lesson.create(
        owner_id=owner_id,
        title="Cleanup Target",
        source_type=source_type,
        media_path=resolved_path,
        language="en",
    )


class _FailingDeleteRepository(InMemoryLessonRepository):
    async def delete(self, entity_id: uuid.UUID) -> None:
        raise RuntimeError("db delete failed")


class _FailingCommitUnitOfWork(InMemoryUnitOfWork):
    async def commit(self) -> None:
        raise RuntimeError("db commit failed")


async def test_delete_lesson_removes_local_media_file_for_owner() -> None:
    repo = InMemoryLessonRepository()
    storage = FakeMediaStorage()
    uow = InMemoryUnitOfWork()
    lesson = await repo.save(_make_lesson(owner_id=OWNER_ID, source_type=SourceType.LOCAL_FILE))
    storage.files[lesson.media_path] = VALID_MP3

    await DeleteLesson(repo, storage, uow).execute(lesson.id, OWNER_ID)

    assert await repo.find_by_id(lesson.id) is None
    assert uow.commits == 1
    assert storage.deleted_paths == [lesson.media_path]
    assert storage.files == {}


async def test_delete_lesson_removes_local_media_file_for_admin() -> None:
    repo = InMemoryLessonRepository()
    storage = FakeMediaStorage()
    lesson = await repo.save(_make_lesson(owner_id=OWNER_ID, source_type=SourceType.LOCAL_FILE))
    storage.files[lesson.media_path] = VALID_MP3

    await DeleteLesson(repo, storage).execute(lesson.id, ADMIN_ID, is_admin=True)

    assert await repo.find_by_id(lesson.id) is None
    assert storage.deleted_paths == [lesson.media_path]
    assert storage.files == {}


@pytest.mark.parametrize("source_type", [SourceType.YOUTUBE, SourceType.PODCAST])
async def test_delete_lesson_never_hands_a_url_to_storage(source_type: SourceType) -> None:
    """`media_path` of a remote lesson is a URL, and a URL is not a stored file."""
    repo = InMemoryLessonRepository()
    storage = FakeMediaStorage()
    lesson = await repo.save(_make_lesson(owner_id=OWNER_ID, source_type=source_type))

    await DeleteLesson(repo, storage).execute(lesson.id, OWNER_ID)

    assert await repo.find_by_id(lesson.id) is None
    assert lesson.media_path not in storage.deleted_paths


@pytest.mark.parametrize("source_type", [SourceType.YOUTUBE, SourceType.PODCAST])
async def test_delete_lesson_removes_the_playback_copy_of_a_remote_lesson(
    source_type: SourceType,
) -> None:
    """The copy the worker kept is keyed only by the lesson row being deleted.

    Leave it behind and it is unreachable forever: no request can name it again,
    and nothing else will ever clean it up.
    """
    repo = InMemoryLessonRepository()
    storage = FakeMediaStorage()
    lesson = await repo.save(_make_lesson(owner_id=OWNER_ID, source_type=source_type))
    kept = fetched_media_path(lesson.owner_id, lesson.id, "m4a")
    storage.files[kept] = VALID_MP3

    await DeleteLesson(repo, storage).execute(lesson.id, OWNER_ID)

    assert kept in storage.deleted_paths
    assert storage.files == {}


@pytest.mark.parametrize("source_type", [SourceType.YOUTUBE, SourceType.PODCAST])
async def test_delete_lesson_tries_every_name_the_worker_could_have_written(
    source_type: SourceType,
) -> None:
    """The stored extension is nowhere in the database, so all four are tried."""
    repo = InMemoryLessonRepository()
    storage = FakeMediaStorage()
    lesson = await repo.save(_make_lesson(owner_id=OWNER_ID, source_type=source_type))

    await DeleteLesson(repo, storage).execute(lesson.id, OWNER_ID)

    assert set(storage.deleted_paths) == set(fetched_media_candidates(lesson.owner_id, lesson.id))


async def test_a_failed_unlink_does_not_fail_the_delete() -> None:
    """The row is gone and committed; a 500 here would be a lie about the result."""
    repo = InMemoryLessonRepository()
    storage = FakeMediaStorage(fail_delete_with=OSError("disk is gone"))
    lesson = await repo.save(_make_lesson(owner_id=OWNER_ID, source_type=SourceType.LOCAL_FILE))
    storage.files[lesson.media_path] = VALID_MP3

    await DeleteLesson(repo, storage).execute(lesson.id, OWNER_ID)

    assert await repo.find_by_id(lesson.id) is None


async def test_delete_lesson_does_not_delete_file_if_db_delete_fails() -> None:
    repo = _FailingDeleteRepository()
    storage = FakeMediaStorage()
    uow = InMemoryUnitOfWork()
    lesson = await repo.save(_make_lesson(owner_id=OWNER_ID, source_type=SourceType.LOCAL_FILE))
    storage.files[lesson.media_path] = VALID_MP3

    with pytest.raises(RuntimeError, match="db delete failed"):
        await DeleteLesson(repo, storage, uow).execute(lesson.id, OWNER_ID)

    assert uow.commits == 0
    assert storage.deleted_paths == []
    assert lesson.media_path in storage.files


async def test_delete_lesson_does_not_delete_file_if_uow_commit_fails() -> None:
    repo = InMemoryLessonRepository()
    storage = FakeMediaStorage()
    uow = _FailingCommitUnitOfWork()
    lesson = await repo.save(_make_lesson(owner_id=OWNER_ID, source_type=SourceType.LOCAL_FILE))
    storage.files[lesson.media_path] = VALID_MP3

    with pytest.raises(RuntimeError, match="db commit failed"):
        await DeleteLesson(repo, storage, uow).execute(lesson.id, OWNER_ID)

    assert storage.deleted_paths == []
    assert lesson.media_path in storage.files


async def test_delete_lesson_logs_warning_and_succeeds_when_storage_delete_fails(
    caplog: pytest.LogCaptureFixture,
) -> None:
    repo = InMemoryLessonRepository()
    storage = FakeMediaStorage(fail_delete_with=OSError("disk busy"))
    lesson = await repo.save(_make_lesson(owner_id=OWNER_ID, source_type=SourceType.LOCAL_FILE))

    with caplog.at_level(logging.WARNING, logger="app.application.use_cases.manage_lessons"):
        await DeleteLesson(repo, storage).execute(lesson.id, OWNER_ID)

    assert await repo.find_by_id(lesson.id) is None
    assert storage.deleted_paths == [lesson.media_path]
    assert any(lesson.media_path in record.getMessage() for record in caplog.records)


@pytest.mark.parametrize("as_admin", [False, True])
def test_delete_endpoint_removes_uploaded_file_from_disk(
    tmp_path: Path,
    as_admin: bool,
) -> None:
    repo = InMemoryLessonRepository()
    settings = Settings(
        database_url="postgresql+asyncpg://unused:unused@localhost:5432/unused",
        media_storage_path=str(tmp_path),
        max_upload_size_mb=50,
    )
    app = create_app()
    current_actor = _a_user(OWNER_ID, Role.USER)
    app.dependency_overrides[get_lesson_repository] = lambda: repo
    app.dependency_overrides[get_unit_of_work] = lambda: InMemoryUnitOfWork()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_media_storage] = lambda: LocalMediaStorage(tmp_path)
    app.dependency_overrides[get_current_user] = lambda: current_actor
    app.dependency_overrides[get_audit_log] = InMemoryAuditLog
    client = TestClient(app)

    upload_resp = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("lesson.mp3", VALID_MP3, "audio/mpeg")},
        data={"title": "To Be Deleted"},
    )
    assert upload_resp.status_code == 201
    lesson_id = upload_resp.json()["id"]
    media_file = tmp_path / upload_resp.json()["media_path"]
    assert media_file.is_file()

    if as_admin:
        current_actor = _a_user(ADMIN_ID, Role.ADMIN)

    delete_resp = client.delete(f"/api/v1/lessons/{lesson_id}")
    assert delete_resp.status_code == 204
    assert not media_file.exists()
