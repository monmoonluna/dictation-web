"""Integration test: SqlAlchemyJobRepository against a real PostgreSQL.

The same contract the in-memory fake follows (tests/test_in_memory_job_repository.py),
checked here on real rows: enum and timezone round trips, the partial unique
index, row locks for `claim`, and what happens with a corrupt row.

Skipped unless TEST_DATABASE_URL points at a disposable database.
"""

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app.domain.entities.job import Job
from app.domain.exceptions import InvalidJobError, JobAlreadyRunningError
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus
from app.infrastructure.database import models  # noqa: F401  (registers every model)
from app.infrastructure.database.base import Base
from app.infrastructure.database.repositories.sqlalchemy_job_repository import (
    CorruptJobDataError,
    SqlAlchemyJobRepository,
)

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set"),
]


@pytest_asyncio.fixture
async def engine():
    engine = create_async_engine(TEST_DATABASE_URL)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def factory(engine: AsyncEngine):
    return async_sessionmaker(bind=engine, expire_on_commit=False)


async def a_lesson(engine: AsyncEngine) -> tuple[uuid.UUID, uuid.UUID]:
    """A user and a lesson for the foreign keys. Returns (lesson_id, owner_id)."""
    owner, lesson = uuid.uuid4(), uuid.uuid4()
    async with engine.begin() as connection:
        await connection.execute(
            # is_active explicitly: create_all (unlike the migration) gives it no default.
            text(
                "INSERT INTO users (id, email, hashed_password, is_active) "
                "VALUES (:id, :e, 'x', true)"
            ),
            {"id": owner, "e": f"{owner}@example.com"},
        )
        await connection.execute(
            text(
                "INSERT INTO lessons (id, owner_id, title, source_type, media_path, language) "
                "VALUES (:id, :o, 't', 'local_file', 'a.wav', 'en')"
            ),
            {"id": lesson, "o": owner},
        )
    return lesson, owner


async def a_stored_job(engine: AsyncEngine, factory) -> Job:  # type: ignore[no-untyped-def]
    lesson, owner = await a_lesson(engine)
    job = Job.create(lesson_id=lesson, owner_id=owner)
    async with factory() as session, session.begin():
        await SqlAlchemyJobRepository(session).save(job)
    return job


# --- save and read back -------------------------------------------------------


async def test_a_saved_job_reads_back_identical(engine: AsyncEngine, factory) -> None:  # type: ignore[no-untyped-def]
    job = await a_stored_job(engine, factory)

    async with factory() as session:
        stored = await SqlAlchemyJobRepository(session).find_by_id(job.id)

    assert stored == job
    assert stored is not None and stored.status is JobStatus.PENDING  # a real enum, not "PENDING"


async def test_a_failed_job_reads_back_with_its_error(engine: AsyncEngine, factory) -> None:  # type: ignore[no-untyped-def]
    lesson, owner = await a_lesson(engine)
    job = Job.create(lesson_id=lesson, owner_id=owner)
    job.fail("network", JobErrorKind.TRANSIENT)
    async with factory() as session, session.begin():
        await SqlAlchemyJobRepository(session).save(job)

    async with factory() as session:
        stored = await SqlAlchemyJobRepository(session).find_by_id(job.id)

    assert stored == job
    assert stored is not None and stored.error_kind is JobErrorKind.TRANSIENT


async def test_an_unknown_id_reads_as_none(factory) -> None:  # type: ignore[no-untyped-def]
    async with factory() as session:
        assert await SqlAlchemyJobRepository(session).find_by_id(uuid.uuid4()) is None


async def test_save_is_an_insert_so_saving_the_same_job_twice_is_refused(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
) -> None:
    job = await a_stored_job(engine, factory)

    async with factory() as session, session.begin():
        with pytest.raises(ValueError):
            await SqlAlchemyJobRepository(session).save(job)


async def test_a_second_running_job_for_a_lesson_is_refused_with_409(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
) -> None:
    first = await a_stored_job(engine, factory)
    second = Job.create(lesson_id=first.lesson_id, owner_id=first.owner_id)

    async with factory() as session, session.begin():
        repo = SqlAlchemyJobRepository(session)
        with pytest.raises(JobAlreadyRunningError):
            await repo.save(second)
        # A savepoint kept the transaction usable after the refusal.
        assert await repo.find_by_id(first.id) is not None


async def test_jobs_are_listed_per_owner_newest_first(engine: AsyncEngine, factory) -> None:  # type: ignore[no-untyped-def]
    older = await a_stored_job(engine, factory)
    lesson2 = uuid.uuid4()
    async with engine.begin() as connection:
        await connection.execute(
            text(
                "INSERT INTO lessons (id, owner_id, title, source_type, media_path, language) "
                "VALUES (:id, :o, 't2', 'local_file', 'b.wav', 'en')"
            ),
            {"id": lesson2, "o": older.owner_id},
        )
    newer = Job.create(lesson_id=lesson2, owner_id=older.owner_id)
    async with factory() as session, session.begin():
        await SqlAlchemyJobRepository(session).save(newer)
    await a_stored_job(engine, factory)  # someone else's

    async with factory() as session:
        mine = await SqlAlchemyJobRepository(session).find_by_owner(older.owner_id)

    assert [j.id for j in mine] == [newer.id, older.id]


# --- update: never the state ----------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"bogus": 1}, KeyError),
        ({"id": uuid.uuid4()}, ValueError),
        ({"status": JobStatus.DONE}, ValueError),
        ({"version": 42}, ValueError),
        ({"max_attempts": 9}, ValueError),
        (
            {"updated_at": __import__("datetime").datetime.now(__import__("datetime").UTC)},
            ValueError,
        ),
    ],
)
async def test_update_refuses_unknown_identity_and_state_fields(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
    changes: dict,
    error: type[Exception],
) -> None:
    job = await a_stored_job(engine, factory)

    async with factory() as session, session.begin():
        with pytest.raises(error):
            await SqlAlchemyJobRepository(session).update(job.id, changes)

    async with factory() as session:
        assert await SqlAlchemyJobRepository(session).find_by_id(job.id) == job


async def test_deleting_a_missing_job_does_not_raise(factory) -> None:  # type: ignore[no-untyped-def]
    async with factory() as session, session.begin():
        await SqlAlchemyJobRepository(session).delete(uuid.uuid4())


# --- claim: row lock + Job.start() --------------------------------------------


async def test_claim_starts_the_job_and_records_one_change(engine: AsyncEngine, factory) -> None:  # type: ignore[no-untyped-def]
    job = await a_stored_job(engine, factory)

    async with factory() as session, session.begin():
        claimed = await SqlAlchemyJobRepository(session).claim(job.id, attempt=1)

    async with factory() as session:
        stored = await SqlAlchemyJobRepository(session).find_by_id(job.id)
    assert claimed is not None and stored == claimed
    assert (stored.status, stored.version) == (JobStatus.DOWNLOADING, job.version + 1)


@pytest.mark.parametrize("attempt", [2, 99])
async def test_claim_with_another_attempt_is_refused(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
    attempt: int,
) -> None:
    job = await a_stored_job(engine, factory)

    async with factory() as session, session.begin():
        assert await SqlAlchemyJobRepository(session).claim(job.id, attempt) is None


async def test_claim_of_an_unknown_job_is_none(factory) -> None:  # type: ignore[no-untyped-def]
    async with factory() as session, session.begin():
        assert await SqlAlchemyJobRepository(session).claim(uuid.uuid4(), 1) is None


async def test_a_second_worker_waits_for_the_lock_and_then_loses(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
) -> None:
    # A fixed interleaving instead of a random race (a race test passed even without
    # the lock). Worker A claims and keeps its transaction open; worker B must wait on
    # the row lock, and once A commits, PostgreSQL re-checks `status = 'PENDING'` for B
    # and finds nothing. Without FOR UPDATE, B would read PENDING too and also "win".
    job = await a_stored_job(engine, factory)

    async def worker_b() -> Job | None:
        async with factory() as session, session.begin():
            return await SqlAlchemyJobRepository(session).claim(job.id, attempt=1)

    async with factory() as session_a, session_a.begin():
        first = await SqlAlchemyJobRepository(session_a).claim(job.id, attempt=1)
        b = asyncio.create_task(worker_b())
        await asyncio.sleep(0.5)
        assert not b.done()  # B is blocked on A's row lock
    second = await asyncio.wait_for(b, timeout=5)  # A has committed: B continues

    assert first is not None
    assert second is None


# --- fail_pending: row lock + Job.fail() ---------------------------------------


async def test_fail_pending_fails_the_stored_job(engine: AsyncEngine, factory) -> None:  # type: ignore[no-untyped-def]
    job = await a_stored_job(engine, factory)

    async with factory() as session, session.begin():
        failed = await SqlAlchemyJobRepository(session).fail_pending(
            job.id, 1, "queue down", JobErrorKind.TRANSIENT
        )

    async with factory() as session:
        stored = await SqlAlchemyJobRepository(session).find_by_id(job.id)
    assert failed is not None and stored == failed
    assert (stored.status, stored.version, stored.owner_id) == (
        JobStatus.FAILED,
        2,
        job.owner_id,
    )


async def test_fail_pending_on_a_claimed_job_writes_nothing(engine: AsyncEngine, factory) -> None:  # type: ignore[no-untyped-def]
    job = await a_stored_job(engine, factory)
    async with factory() as session, session.begin():
        await SqlAlchemyJobRepository(session).claim(job.id, 1)

    async with factory() as session, session.begin():
        result = await SqlAlchemyJobRepository(session).fail_pending(
            job.id, 1, "queue down", JobErrorKind.TRANSIENT
        )

    assert result is None


async def test_fail_pending_on_a_deleted_job_is_none(factory) -> None:  # type: ignore[no-untyped-def]
    async with factory() as session, session.begin():
        result = await SqlAlchemyJobRepository(session).fail_pending(
            uuid.uuid4(), 1, "queue down", JobErrorKind.TRANSIENT
        )
    assert result is None


# --- advance / fail_running: checkpoints of a claimed job (wave 3) -----------------


async def a_claimed_job(engine: AsyncEngine, factory, *, cancel: bool = False) -> Job:  # type: ignore[no-untyped-def]
    job = await a_stored_job(engine, factory)
    async with factory() as session, session.begin():
        claimed = await SqlAlchemyJobRepository(session).claim(job.id, 1)
    assert claimed is not None
    if cancel:
        # No repository action requests a cancel yet (wave 5): set the flag on the row.
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "UPDATE jobs SET cancel_requested = true, version = version + 1 WHERE id = :id"
                ),
                {"id": job.id},
            )
        async with factory() as session:
            claimed = await SqlAlchemyJobRepository(session).find_by_id(job.id)
    return claimed  # type: ignore[return-value]


async def test_advance_moves_the_job_and_records_one_change(engine: AsyncEngine, factory) -> None:  # type: ignore[no-untyped-def]
    job = await a_claimed_job(engine, factory)

    async with factory() as session, session.begin():
        moved = await SqlAlchemyJobRepository(session).advance(
            job.id, 1, JobStatus.DOWNLOADING, JobStatus.TRANSCRIBING
        )

    async with factory() as session:
        stored = await SqlAlchemyJobRepository(session).find_by_id(job.id)
    assert moved is not None and stored == moved
    assert (stored.status, stored.version) == (JobStatus.TRANSCRIBING, job.version + 1)


async def test_advance_confirms_a_requested_cancel(engine: AsyncEngine, factory) -> None:  # type: ignore[no-untyped-def]
    job = await a_claimed_job(engine, factory, cancel=True)

    async with factory() as session, session.begin():
        result = await SqlAlchemyJobRepository(session).advance(
            job.id, 1, JobStatus.DOWNLOADING, JobStatus.TRANSCRIBING
        )

    assert result is not None and result.status is JobStatus.CANCELLED


async def test_advance_from_a_step_the_job_already_left_writes_nothing(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
) -> None:
    job = await a_claimed_job(engine, factory)

    async with factory() as session, session.begin():
        result = await SqlAlchemyJobRepository(session).advance(
            job.id, 1, JobStatus.TRANSCRIBING, JobStatus.SEGMENTING
        )

    async with factory() as session:
        stored = await SqlAlchemyJobRepository(session).find_by_id(job.id)
    assert result is None and stored == job


async def test_a_cancel_waits_for_the_advance_lock_and_is_seen_next_step(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
) -> None:
    # Fixed interleaving: the worker holds the row lock while advancing; a writer that
    # raises the cancel flag must wait, so the flag cannot be lost by the advance.
    job = await a_claimed_job(engine, factory)

    async def raise_cancel_flag() -> None:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "UPDATE jobs SET cancel_requested = true, version = version + 1 WHERE id = :id"
                ),
                {"id": job.id},
            )

    async with factory() as session, session.begin():
        await SqlAlchemyJobRepository(session).advance(
            job.id, 1, JobStatus.DOWNLOADING, JobStatus.TRANSCRIBING
        )
        writer = asyncio.create_task(raise_cancel_flag())
        await asyncio.sleep(0.5)
        assert not writer.done()  # blocked on the worker's row lock
    await asyncio.wait_for(writer, timeout=5)

    async with factory() as session, session.begin():
        result = await SqlAlchemyJobRepository(session).advance(
            job.id, 1, JobStatus.TRANSCRIBING, JobStatus.SEGMENTING
        )
    assert result is not None and result.status is JobStatus.CANCELLED
    assert result.version == job.version + 3  # advance, flag, confirm_cancel


async def test_fail_running_fails_the_stored_job(engine: AsyncEngine, factory) -> None:  # type: ignore[no-untyped-def]
    job = await a_claimed_job(engine, factory)

    async with factory() as session, session.begin():
        failed = await SqlAlchemyJobRepository(session).fail_running(
            job.id, 1, JobStatus.DOWNLOADING, "corrupt file", JobErrorKind.PERMANENT
        )

    async with factory() as session:
        stored = await SqlAlchemyJobRepository(session).find_by_id(job.id)
    assert failed is not None and stored == failed
    assert (stored.status, stored.error_kind) == (JobStatus.FAILED, JobErrorKind.PERMANENT)


async def test_fail_running_with_another_attempt_writes_nothing(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
) -> None:
    job = await a_claimed_job(engine, factory)

    async with factory() as session, session.begin():
        result = await SqlAlchemyJobRepository(session).fail_running(
            job.id, 2, JobStatus.DOWNLOADING, "timeout", JobErrorKind.TRANSIENT
        )
    assert result is None


async def test_fail_running_refuses_a_pending_job(engine: AsyncEngine, factory) -> None:  # type: ignore[no-untyped-def]
    job = await a_stored_job(engine, factory)

    async with factory() as session, session.begin():
        with pytest.raises(InvalidJobError):
            await SqlAlchemyJobRepository(session).fail_running(
                job.id, 1, JobStatus.PENDING, "boom", JobErrorKind.TRANSIENT
            )

    async with factory() as session:
        stored = await SqlAlchemyJobRepository(session).find_by_id(job.id)
    assert stored == job


# --- a corrupt row is a server error, not a business error ----------------------


async def test_a_corrupt_row_raises_a_server_side_error(engine: AsyncEngine, factory) -> None:  # type: ignore[no-untyped-def]
    job = await a_stored_job(engine, factory)
    async with engine.begin() as connection:
        await connection.execute(
            text("UPDATE jobs SET status = 'PENDING', cancel_requested = true WHERE id = :id"),
            {"id": job.id},
        )

    async with factory() as session:
        with pytest.raises(CorruptJobDataError):
            await SqlAlchemyJobRepository(session).find_by_id(job.id)


async def test_a_corrupt_row_of_another_owner_is_simply_not_found(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
) -> None:
    """find_by_id_for_owner filters on the owner in the query, so the entity is
    never built: GET /jobs/{id} answers 404 instead of leaking that the id exists."""
    job = await a_stored_job(engine, factory)
    async with engine.begin() as connection:
        await connection.execute(text("UPDATE jobs SET status = '' WHERE id = :id"), {"id": job.id})

    async with factory() as session:
        repo = SqlAlchemyJobRepository(session)
        assert await repo.find_by_id_for_owner(job.id, uuid.uuid4()) is None


async def test_find_by_id_for_owner_returns_the_owners_job(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
) -> None:
    job = await a_stored_job(engine, factory)

    async with factory() as session:
        assert (
            await SqlAlchemyJobRepository(session).find_by_id_for_owner(job.id, job.owner_id) == job
        )


@pytest.mark.parametrize(
    "corruption",
    [
        "error_kind = ''",  # empty string is not NULL: must not be read as "no error"
        "status = ''",
        "status = 'FAILED'",  # FAILED with no error kind
    ],
)
async def test_any_corrupt_value_is_a_server_side_error(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
    corruption: str,
) -> None:
    job = await a_stored_job(engine, factory)
    async with engine.begin() as connection:
        await connection.execute(
            text(f"UPDATE jobs SET {corruption} WHERE id = :id"), {"id": job.id}
        )

    async with factory() as session:
        with pytest.raises(CorruptJobDataError):
            await SqlAlchemyJobRepository(session).find_by_id(job.id)


async def test_save_refuses_a_job_that_was_changed_around_its_rules_before_writing(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
) -> None:
    from app.domain.exceptions import InvalidJobError

    lesson, owner = await a_lesson(engine)
    job = Job.create(lesson_id=lesson, owner_id=owner)
    job.status = JobStatus.FAILED  # no error kind

    async with factory() as session, session.begin():
        with pytest.raises(InvalidJobError):
            await SqlAlchemyJobRepository(session).save(job)

    async with engine.connect() as connection:
        assert await connection.scalar(text("SELECT count(*) FROM jobs")) == 0  # nothing written


async def test_advance_refuses_a_pending_step_before_touching_the_database() -> None:
    # No session at all: any query would fail with AttributeError instead.
    repo = SqlAlchemyJobRepository(None)  # type: ignore[arg-type]

    with pytest.raises(InvalidJobError, match="^advance needs a claimed step"):
        await repo.advance(uuid.uuid4(), 1, JobStatus.PENDING, JobStatus.DOWNLOADING)


async def test_a_cancel_request_wins_over_an_illegal_target(engine: AsyncEngine, factory) -> None:  # type: ignore[no-untyped-def]
    job = await a_claimed_job(engine, factory, cancel=True)

    async with factory() as session, session.begin():
        result = await SqlAlchemyJobRepository(session).advance(
            job.id, 1, JobStatus.DOWNLOADING, JobStatus.DONE
        )

    assert result is not None and result.status is JobStatus.CANCELLED


# --- complete (wave 4) ------------------------------------------------------------


async def a_segmenting_job(engine: AsyncEngine, factory, *, cancel: bool = False) -> Job:  # type: ignore[no-untyped-def]
    job = await a_claimed_job(engine, factory)
    async with factory() as session, session.begin():
        moved = await SqlAlchemyJobRepository(session).advance(
            job.id, 1, JobStatus.DOWNLOADING, JobStatus.SEGMENTING
        )
    assert moved is not None
    if cancel:
        async with engine.begin() as connection:
            await connection.execute(
                text("UPDATE jobs SET cancel_requested = true WHERE id = :id"), {"id": job.id}
            )
    return moved


@pytest.mark.parametrize(
    ("cancel", "status"), [(False, JobStatus.DONE), (True, JobStatus.CANCELLED)]
)
async def test_complete_ends_the_job_done_or_confirms_its_cancel(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
    cancel: bool,
    status: JobStatus,
) -> None:
    job = await a_segmenting_job(engine, factory, cancel=cancel)

    async with factory() as session, session.begin():
        result = await SqlAlchemyJobRepository(session).complete(job.id, 1)

    async with factory() as session:
        stored = await SqlAlchemyJobRepository(session).find_by_id(job.id)
    assert result is not None and stored == result
    assert (stored.status, stored.version) == (status, job.version + 1)


async def test_complete_of_another_attempt_writes_nothing(engine: AsyncEngine, factory) -> None:  # type: ignore[no-untyped-def]
    job = await a_segmenting_job(engine, factory)

    async with factory() as session, session.begin():
        assert await SqlAlchemyJobRepository(session).complete(job.id, 2) is None

    async with factory() as session:
        assert await SqlAlchemyJobRepository(session).find_by_id(job.id) == job


async def test_a_second_complete_waits_for_the_lock_and_then_loses(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
) -> None:
    job = await a_segmenting_job(engine, factory)

    async def second() -> Job | None:
        async with factory() as session, session.begin():
            return await SqlAlchemyJobRepository(session).complete(job.id, 1)

    async with factory() as session, session.begin():
        assert await SqlAlchemyJobRepository(session).complete(job.id, 1) is not None
        other = asyncio.create_task(second())
        await asyncio.sleep(0.5)
        assert not other.done()
    assert await asyncio.wait_for(other, timeout=5) is None


# --- find_active (GET /admin/jobs) ---------------------------------------------


async def a_job_touched(engine: AsyncEngine, factory, ago: timedelta, status: JobStatus) -> Job:  # type: ignore[no-untyped-def]
    """A stored job on a lesson of its own, last updated `ago` before now."""
    lesson, owner = await a_lesson(engine)
    touched = datetime.now(UTC) - ago
    job = Job(
        id=uuid.uuid4(),
        lesson_id=lesson,
        owner_id=owner,
        status=status,
        created_at=touched,
        updated_at=touched,
    )
    async with factory() as session, session.begin():
        await SqlAlchemyJobRepository(session).save(job)
    return job


async def test_find_active_skips_finished_jobs_and_puts_the_oldest_update_first(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
) -> None:
    fresh = await a_job_touched(engine, factory, timedelta(0), JobStatus.PENDING)
    idle = await a_job_touched(engine, factory, timedelta(hours=2), JobStatus.TRANSCRIBING)
    await a_job_touched(engine, factory, timedelta(hours=3), JobStatus.DONE)

    async with factory() as session:
        page = await SqlAlchemyJobRepository(session).find_active(limit=20, offset=0)

    assert [item.job.id for item in page.items] == [idle.id, fresh.id]
    assert page.total == 2


async def test_find_active_carries_the_lesson_title_and_the_owner_email(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
) -> None:
    job = await a_job_touched(engine, factory, timedelta(0), JobStatus.PENDING)

    async with factory() as session:
        page = await SqlAlchemyJobRepository(session).find_active(limit=20, offset=0)

    assert page.items[0].lesson_title == "t"
    assert page.items[0].owner_email == f"{job.owner_id}@example.com"


async def test_find_active_filters_by_age_before_it_counts_and_pages(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
) -> None:
    await a_job_touched(engine, factory, timedelta(0), JobStatus.PENDING)
    oldest = await a_job_touched(engine, factory, timedelta(hours=3), JobStatus.DOWNLOADING)
    older = await a_job_touched(engine, factory, timedelta(hours=2), JobStatus.SEGMENTING)
    cutoff = datetime.now(UTC) - timedelta(hours=1)

    async with factory() as session:
        repository = SqlAlchemyJobRepository(session)
        first = await repository.find_active(limit=1, offset=0, updated_before=cutoff)
        second = await repository.find_active(limit=1, offset=1, updated_before=cutoff)

    assert [item.job.id for item in first.items] == [oldest.id]
    assert [item.job.id for item in second.items] == [older.id]
    assert first.total == second.total == 2


async def test_find_active_reports_a_corrupt_row_and_still_returns_the_rest(
    engine: AsyncEngine,
    factory,  # type: ignore[no-untyped-def]
) -> None:
    """One bad row must not turn the admin monitor into a 500."""
    good = await a_job_touched(engine, factory, timedelta(0), JobStatus.PENDING)
    bad = await a_job_touched(engine, factory, timedelta(hours=1), JobStatus.PENDING)
    async with engine.begin() as connection:
        # PENDING with a cancel request is a combination Job refuses to load.
        await connection.execute(
            text("UPDATE jobs SET cancel_requested = true WHERE id = :id"), {"id": bad.id}
        )

    async with factory() as session:
        page = await SqlAlchemyJobRepository(session).find_active(limit=20, offset=0)

    assert [item.job.id for item in page.items] == [good.id]
    assert page.unreadable_job_ids == (bad.id,)
    assert page.total == 2
