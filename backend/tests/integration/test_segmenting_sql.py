"""Saving the result on real PostgreSQL: one transaction for Lesson READY + Job DONE.

Captions are used, so a run opens exactly three transactions: 1 claim, 2 advance to
SEGMENTING, 3 save the result (tried again as 4 and 5 when it fails). `Hooked` lets a
test act just before, or lose the answer just after, a chosen one.

Skipped unless TEST_DATABASE_URL is set.
"""

import os
import uuid
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app.application.commands.process_media import ProcessMediaCommand
from app.application.handlers.process_media_handler import ProcessMediaHandler
from app.application.ports.media_preparer import PreparedMedia
from app.domain.entities.job import Job
from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.ports.media_source import MediaFile
from app.domain.ports.transcriber import TranscriptSegment
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus
from app.domain.value_objects.lesson_status import LessonStatus
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.database import models  # noqa: F401  (registers every model)
from app.infrastructure.database.base import Base
from app.infrastructure.database.job_transactions import (
    SqlAlchemyJobTransactions,
    WorkerLessonRepository,
)
from app.infrastructure.database.repositories.sqlalchemy_job_repository import (
    SqlAlchemyJobRepository,
)
from app.infrastructure.database.repositories.sqlalchemy_lesson_repository import (
    SqlAlchemyLessonRepository,
)
from app.infrastructure.media.fake_media_preparer import FakeMediaPreparer

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is needed"),
]
AUDIO = MediaFile(buffer=b"wav", mime_type="audio/wav", filename="a.wav")
SAVE = 3


@pytest_asyncio.fixture
async def engine():
    engine = create_async_engine(TEST_DATABASE_URL)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


class Hooked(SqlAlchemyJobTransactions):
    def __init__(self, engine: AsyncEngine) -> None:
        super().__init__(async_sessionmaker(bind=engine, expire_on_commit=False))
        self.count = 0
        self.before: str | None = None  # SQL run just before the save
        self.lose_answer = False  # the save commits, then the connection drops
        self.engine = engine

    def begin(self):  # type: ignore[no-untyped-def]
        return self._hooked()

    @asynccontextmanager
    async def _hooked(self):  # type: ignore[no-untyped-def]
        self.count += 1
        number = self.count
        if number == SAVE and self.before:
            async with self.engine.begin() as connection:
                await connection.execute(text(self.before))
        async with self._transaction() as store:
            yield store
        if number == SAVE and self.lose_answer:
            raise ConnectionError("answer to COMMIT lost")


async def submitted(engine: AsyncEngine) -> Job:
    owner = uuid.uuid4()
    lesson = Lesson.create(owner, "t", "local_file", "a.wav", "en")
    lesson.mark_processing()
    job = Job.create(lesson.id, owner)
    async with async_sessionmaker(bind=engine)() as session, session.begin():
        await session.execute(
            text(
                "INSERT INTO users (id, email, hashed_password, is_active) "
                "VALUES (:id, :e, 'x', true)"
            ),
            {"id": owner, "e": f"{owner}@example.com"},
        )
        await SqlAlchemyLessonRepository(session).save(lesson)
        await SqlAlchemyJobRepository(session).save(job)
    return job


async def run(transactions: Hooked, job: Job, *texts: str) -> Job | None:
    captions = tuple(TranscriptSegment(t, i, i + 1) for i, t in enumerate(texts))
    handler = ProcessMediaHandler(
        transactions,
        FakeMediaPreparer(PreparedMedia(AUDIO, 10.0, captions=captions)),
        FakeTranscriber(),
        write_retry_delays=(0, 0),
    )
    return await handler.handle(ProcessMediaCommand.for_job(job))


async def stored(engine: AsyncEngine, job: Job) -> tuple[Job | None, Lesson | None]:
    async with async_sessionmaker(bind=engine)() as session:
        return (
            await SqlAlchemyJobRepository(session).find_by_id(job.id),
            await SqlAlchemyLessonRepository(session).find_by_id(job.lesson_id),
        )


async def test_the_result_is_saved_with_job_done_and_lesson_ready(engine: AsyncEngine) -> None:
    job = await submitted(engine)

    await run(Hooked(engine), job, "One.\x00", "Two.")

    saved, lesson = await stored(engine, job)
    assert saved is not None and lesson is not None
    assert saved.status is JobStatus.DONE
    assert (lesson.status, lesson.duration_seconds) == (LessonStatus.READY, 10.0)
    assert lesson.sentences == [Sentence(0, "One.", 0, 1), Sentence(1, "Two.", 1, 2)]


@pytest.mark.parametrize(
    ("first", "second"), [(("A.", "B.", "C."), ("X.",)), (("A.",), ("X.", "Y.", "Z."))]
)
async def test_processing_again_leaves_only_the_new_sentences(
    engine: AsyncEngine, first: tuple[str, ...], second: tuple[str, ...]
) -> None:
    job = await submitted(engine)
    await run(Hooked(engine), job, *first)
    again = Job.create(job.lesson_id, job.owner_id)
    async with async_sessionmaker(bind=engine)() as session, session.begin():
        await SqlAlchemyJobRepository(session).save(again)

    await run(Hooked(engine), again, *second)

    _, lesson = await stored(engine, again)
    assert lesson is not None
    assert [(s.index, s.text) for s in lesson.sentences] == list(enumerate(second))


async def test_a_lost_commit_answer_does_not_write_twice(engine: AsyncEngine) -> None:
    job = await submitted(engine)
    transactions = Hooked(engine)
    transactions.lose_answer = True

    result = await run(transactions, job, "One.")

    saved, lesson = await stored(engine, job)
    assert result is not None and saved is not None and lesson is not None
    assert (result.status, saved.version) == (JobStatus.DONE, job.version + 3)
    assert len(lesson.sentences) == 1


async def test_a_failed_save_rolls_everything_back_and_is_retried(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, failures = WorkerLessonRepository.update, [1]

    async def once_broken(self, *args):  # type: ignore[no-untyped-def]
        if failures:
            failures.pop()
            raise ConnectionError("database restarting")
        return await real(self, *args)

    monkeypatch.setattr(WorkerLessonRepository, "update", once_broken)
    job = await submitted(engine)

    result = await run(Hooked(engine), job, "One.")

    assert result is not None
    # Had the first try's DONE survived, its version would have been counted as well.
    assert (result.status, result.version) == (JobStatus.DONE, job.version + 3)
    _, lesson = await stored(engine, job)
    assert lesson is not None and lesson.status is LessonStatus.READY


async def test_done_is_never_stored_without_a_ready_lesson(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(self, *args):  # type: ignore[no-untyped-def]
        raise ConnectionError("database down")

    monkeypatch.setattr(WorkerLessonRepository, "update", broken)
    job = await submitted(engine)

    with pytest.raises(ConnectionError):
        await run(Hooked(engine), job, "One.")

    saved, lesson = await stored(engine, job)
    assert saved is not None and lesson is not None
    assert saved.status is JobStatus.SEGMENTING
    assert (lesson.status, lesson.sentences) == (LessonStatus.PROCESSING, [])


async def test_a_cancel_before_the_save_writes_no_sentence(engine: AsyncEngine) -> None:
    job = await submitted(engine)
    transactions = Hooked(engine)
    transactions.before = "UPDATE jobs SET cancel_requested = true"

    await run(transactions, job, "One.")

    saved, lesson = await stored(engine, job)
    assert saved is not None and lesson is not None
    assert saved.status is JobStatus.CANCELLED
    assert (lesson.status, lesson.sentences) == (LessonStatus.PROCESSING, [])


async def test_a_lesson_deleted_before_the_save_ends_the_run_quietly(engine: AsyncEngine) -> None:
    job = await submitted(engine)
    transactions = Hooked(engine)
    transactions.before = "DELETE FROM lessons"

    assert await run(transactions, job, "One.") is None
    assert await stored(engine, job) == (None, None)


async def test_a_lesson_corrupted_before_the_save_fails_the_job(engine: AsyncEngine) -> None:
    job = await submitted(engine)
    transactions = Hooked(engine)
    transactions.before = "UPDATE lessons SET title = ' '"

    result = await run(transactions, job, "One.")

    assert result is not None
    assert (result.status, result.error_kind) == (JobStatus.FAILED, JobErrorKind.PERMANENT)
