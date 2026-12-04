"""JobRepository contract, exercised through the in-memory implementation.

The same behaviour must hold for the future SQLAlchemy adapter, which is why
this talks to the repository only through its port.
"""

import asyncio
import uuid
from datetime import UTC, datetime

import pytest

from app.domain.entities.job import Job
from app.domain.exceptions import InvalidJobError, InvalidJobTransitionError
from app.domain.repositories.job_repository import CLAIMED_STATUSES, JobRepository
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus
from app.infrastructure.memory.in_memory_job_repository import InMemoryJobRepository


def a_job(owner_id: uuid.UUID | None = None) -> Job:
    return Job.create(lesson_id=uuid.uuid4(), owner_id=owner_id or uuid.uuid4())


def test_the_in_memory_repository_implements_the_port() -> None:
    assert isinstance(InMemoryJobRepository(), JobRepository)


async def test_a_saved_job_can_be_found_by_id() -> None:
    repo = InMemoryJobRepository()
    job = a_job()

    await repo.save(job)

    found = await repo.find_by_id(job.id)
    assert found is not None
    assert found.id == job.id
    assert found.status is JobStatus.PENDING


async def test_an_unknown_id_returns_none() -> None:
    assert await InMemoryJobRepository().find_by_id(uuid.uuid4()) is None


async def test_changing_a_loaded_job_does_not_change_the_stored_one() -> None:
    repo = InMemoryJobRepository()
    job = a_job()
    await repo.save(job)

    loaded = await repo.find_by_id(job.id)
    assert loaded is not None
    loaded.start()  # not saved

    again = await repo.find_by_id(job.id)
    assert again is not None
    assert again.status is JobStatus.PENDING


async def test_save_is_an_insert_so_saving_the_same_job_twice_is_refused() -> None:
    # BaseRepository.save: "Insert the entity". A SQL adapter would hit the primary key,
    # so the fake refuses too; an existing job is changed with update().
    repo = InMemoryJobRepository()
    job = a_job()
    await repo.save(job)

    with pytest.raises(ValueError):
        await repo.save(job)


@pytest.mark.parametrize(
    "changes",
    [
        {"status": JobStatus.DONE},  # would skip the State rules and leave version alone
        {"version": 42},
        {"attempt": 2},
        {"max_attempts": 9},
        {"cancel_requested": True},
        {"error": "x", "error_kind": JobErrorKind.TRANSIENT},
        {"updated_at": datetime.now(UTC)},
    ],
)
async def test_update_cannot_write_the_job_state(changes: dict) -> None:
    # Job state is written only by the dedicated, entity-driven methods (claim,
    # fail_pending): they call the Job action, so the State rules and the version hold.
    repo = InMemoryJobRepository([job := a_job()])

    with pytest.raises(ValueError):
        await repo.update(job.id, changes)

    stored = await repo.find_by_id(job.id)
    assert stored == job


async def test_an_update_with_an_unknown_field_changes_nothing() -> None:
    repo = InMemoryJobRepository([job := a_job()])

    with pytest.raises(KeyError):
        await repo.update(job.id, {"bogus": "x"})

    stored = await repo.find_by_id(job.id)
    assert stored == job


async def test_jobs_are_listed_per_owner() -> None:
    repo = InMemoryJobRepository()
    owner = uuid.uuid4()
    mine = a_job(owner)
    await repo.save(mine)
    await repo.save(a_job())  # someone else's

    found = await repo.find_by_owner(owner)

    assert [job.id for job in found] == [mine.id]


async def test_a_job_is_found_by_id_for_its_own_owner() -> None:
    repo = InMemoryJobRepository()
    owner = uuid.uuid4()
    mine = a_job(owner)
    await repo.save(mine)

    assert await repo.find_by_id_for_owner(mine.id, owner) == mine


async def test_someone_elses_job_is_not_found_by_id_for_owner() -> None:
    """The owner is part of the lookup, so GET /jobs/{id} can answer 404 without
    ever reading another user's row."""
    repo = InMemoryJobRepository()
    theirs = a_job()
    await repo.save(theirs)

    assert await repo.find_by_id_for_owner(theirs.id, uuid.uuid4()) is None


async def test_a_missing_job_is_not_found_by_id_for_owner() -> None:
    assert await InMemoryJobRepository().find_by_id_for_owner(uuid.uuid4(), uuid.uuid4()) is None


async def test_deleting_a_missing_job_does_not_raise() -> None:
    await InMemoryJobRepository().delete(uuid.uuid4())


# --- claim: the atomic "I take this attempt" step ----------------------------


async def test_claiming_a_pending_job_starts_it() -> None:
    repo = InMemoryJobRepository()
    job = a_job()
    await repo.save(job)

    claimed = await repo.claim(job.id, attempt=1)

    assert claimed is not None
    assert claimed.status is JobStatus.DOWNLOADING
    stored = await repo.find_by_id(job.id)
    assert stored is not None
    assert stored.status is JobStatus.DOWNLOADING


async def test_a_job_can_only_be_claimed_once_per_attempt() -> None:
    repo = InMemoryJobRepository()
    job = a_job()
    await repo.save(job)

    first = await repo.claim(job.id, attempt=1)
    second = await repo.claim(job.id, attempt=1)

    assert first is not None
    assert second is None


async def test_claiming_with_an_old_attempt_number_is_refused() -> None:
    repo = InMemoryJobRepository()
    job = a_job()
    job.start()
    job.fail("timeout", JobErrorKind.TRANSIENT)
    job.retry()  # now on attempt 2, pending again
    await repo.save(job)

    stale = await repo.claim(job.id, attempt=1)

    assert stale is None
    stored = await repo.find_by_id(job.id)
    assert stored is not None
    assert stored.status is JobStatus.PENDING


async def test_a_cancelled_job_cannot_be_claimed() -> None:
    repo = InMemoryJobRepository()
    job = a_job()
    job.cancel()
    await repo.save(job)

    assert await repo.claim(job.id, attempt=1) is None


async def test_claiming_an_unknown_job_returns_none() -> None:
    assert await InMemoryJobRepository().claim(uuid.uuid4(), attempt=1) is None


async def test_two_workers_racing_for_one_job_produce_a_single_winner() -> None:
    repo = InMemoryJobRepository()
    job = a_job()
    await repo.save(job)

    results = await asyncio.gather(repo.claim(job.id, 1), repo.claim(job.id, 1))

    assert sum(result is not None for result in results) == 1


async def test_a_claim_records_one_change_like_job_start() -> None:
    # Contract for every adapter: claiming is a real status change, so it bumps the
    # version by one (the SQL adapter must write `version = version + 1`).
    job = Job.create(lesson_id=uuid.uuid4(), owner_id=uuid.uuid4())
    repo = InMemoryJobRepository([job])

    claimed = await repo.claim(job.id, attempt=1)

    assert claimed is not None
    assert claimed.version == job.version + 1
    stored = await repo.find_by_id(job.id)
    assert stored is not None and stored.version == claimed.version


# --- fail_pending: the conditional "queue send failed" write ------------------


async def test_fail_pending_fails_the_stored_job_through_the_entity() -> None:
    job = Job.create(lesson_id=uuid.uuid4(), owner_id=uuid.uuid4())
    repo = InMemoryJobRepository([job])

    failed = await repo.fail_pending(
        job.id, attempt=1, reason="queue down", kind=JobErrorKind.TRANSIENT
    )

    stored = await repo.find_by_id(job.id)
    assert failed is not None and stored == failed
    assert (stored.status, stored.error_kind, stored.version) == (
        JobStatus.FAILED,
        JobErrorKind.TRANSIENT,
        2,
    )
    assert (stored.owner_id, stored.lesson_id) == (
        job.owner_id,
        job.lesson_id,
    )  # only the failure changed


async def test_fail_pending_writes_nothing_when_the_job_is_gone() -> None:
    repo = InMemoryJobRepository()

    assert await repo.fail_pending(uuid.uuid4(), 1, "queue down", JobErrorKind.TRANSIENT) is None


async def test_fail_pending_writes_nothing_when_the_job_already_moved_on() -> None:
    job = Job.create(lesson_id=uuid.uuid4(), owner_id=uuid.uuid4())
    job.cancel()  # someone else changed it first
    repo = InMemoryJobRepository([job])

    assert await repo.fail_pending(job.id, 1, "queue down", JobErrorKind.TRANSIENT) is None
    stored = await repo.find_by_id(job.id)
    assert stored == job


async def test_fail_pending_writes_nothing_for_another_attempt() -> None:
    job = Job.create(lesson_id=uuid.uuid4(), owner_id=uuid.uuid4())
    repo = InMemoryJobRepository([job])

    assert await repo.fail_pending(job.id, 2, "queue down", JobErrorKind.TRANSIENT) is None


@pytest.mark.parametrize("field", ["id", "lesson_id", "owner_id", "created_at"])
async def test_an_update_cannot_change_who_the_job_is(field: str) -> None:
    # Identity is fixed for life: a changed id would be stored under the old key, so
    # reading by either id would give the wrong answer. Same for the lesson, the owner
    # and the creation time, which no transition ever changes.
    from datetime import UTC, datetime

    repo = InMemoryJobRepository([job := a_job()])
    new_value = datetime(2000, 1, 1, tzinfo=UTC) if field == "created_at" else uuid.uuid4()

    with pytest.raises(ValueError):
        await repo.update(job.id, {field: new_value})

    stored = await repo.find_by_id(job.id)
    assert stored is not None and stored == job


async def test_a_second_running_job_for_a_lesson_is_refused_like_the_sql_index() -> None:
    # Same rule as the partial unique index of the jobs table, so tests on the fake
    # tell the truth about the real adapter.
    from app.domain.exceptions import JobAlreadyRunningError

    first = a_job()
    repo = InMemoryJobRepository([first])
    second = Job.create(lesson_id=first.lesson_id, owner_id=first.owner_id)

    with pytest.raises(JobAlreadyRunningError):
        await repo.save(second)


@pytest.mark.parametrize("finish", ["done", "failed", "cancelled"])
async def test_a_finished_job_does_not_block_a_new_one(finish: str) -> None:
    first = a_job()
    if finish == "cancelled":
        first.cancel()
    else:
        first.start()
        if finish == "done":
            first.advance(JobStatus.SEGMENTING)
            first.complete()
        else:
            first.fail("x", JobErrorKind.PERMANENT)
    repo = InMemoryJobRepository([first])

    await repo.save(Job.create(lesson_id=first.lesson_id, owner_id=first.owner_id))


async def test_save_refuses_a_job_that_was_changed_around_its_rules() -> None:
    # Assigning a field directly skips the Job actions (and __post_init__ ran only at
    # creation). save() validates again, so a broken job never reaches the store.
    job = a_job()
    job.status = JobStatus.FAILED  # no error kind, version still 1

    with pytest.raises(InvalidJobError):
        await InMemoryJobRepository().save(job)


# --- advance / fail_running: conditional steps of a claimed job (wave 3) --------


async def a_claimed_job(repo: InMemoryJobRepository, *, cancel: bool = False) -> Job:
    job = a_job()
    job.start()
    if cancel:
        job.cancel()  # a running job only raises the flag
    await repo.save(job)
    return job


@pytest.mark.parametrize("target", [JobStatus.TRANSCRIBING, JobStatus.SEGMENTING])
async def test_advance_moves_a_claimed_job_to_the_next_step(target: JobStatus) -> None:
    repo = InMemoryJobRepository()
    job = await a_claimed_job(repo)

    moved = await repo.advance(job.id, 1, JobStatus.DOWNLOADING, target)

    assert moved is not None
    assert (moved.status, moved.version) == (target, job.version + 1)
    assert await repo.find_by_id(job.id) == moved


async def test_advance_confirms_a_requested_cancel_instead_of_moving_on() -> None:
    repo = InMemoryJobRepository()
    job = await a_claimed_job(repo, cancel=True)

    result = await repo.advance(job.id, 1, JobStatus.DOWNLOADING, JobStatus.TRANSCRIBING)

    assert result is not None
    assert result.status is JobStatus.CANCELLED
    assert await repo.find_by_id(job.id) == result


@pytest.mark.parametrize(
    ("attempt", "current"),
    [(2, JobStatus.DOWNLOADING), (1, JobStatus.TRANSCRIBING)],
)
async def test_advance_writes_nothing_when_the_run_no_longer_matches(
    attempt: int, current: JobStatus
) -> None:
    repo = InMemoryJobRepository()
    job = await a_claimed_job(repo)

    assert await repo.advance(job.id, attempt, current, JobStatus.SEGMENTING) is None
    assert await repo.find_by_id(job.id) == job


async def test_advance_of_a_deleted_job_is_none() -> None:
    repo = InMemoryJobRepository()
    assert (
        await repo.advance(uuid.uuid4(), 1, JobStatus.DOWNLOADING, JobStatus.TRANSCRIBING) is None
    )


async def test_an_illegal_advance_raises_and_changes_nothing() -> None:
    repo = InMemoryJobRepository()
    job = await a_claimed_job(repo)

    with pytest.raises(InvalidJobTransitionError):
        await repo.advance(job.id, 1, JobStatus.DOWNLOADING, JobStatus.DONE)
    assert await repo.find_by_id(job.id) == job


async def test_fail_running_fails_the_stored_job() -> None:
    repo = InMemoryJobRepository()
    job = await a_claimed_job(repo)

    failed = await repo.fail_running(
        job.id, 1, JobStatus.DOWNLOADING, "corrupt file", JobErrorKind.PERMANENT
    )

    assert failed is not None
    assert (failed.status, failed.error_kind) == (JobStatus.FAILED, JobErrorKind.PERMANENT)
    assert await repo.find_by_id(job.id) == failed


async def test_fail_running_with_a_cancel_request_ends_cancelled() -> None:
    repo = InMemoryJobRepository()
    job = await a_claimed_job(repo, cancel=True)

    result = await repo.fail_running(
        job.id, 1, JobStatus.DOWNLOADING, "timeout", JobErrorKind.TRANSIENT
    )

    assert result is not None and result.status is JobStatus.CANCELLED


async def test_fail_running_writes_nothing_for_another_step() -> None:
    repo = InMemoryJobRepository()
    job = await a_claimed_job(repo)

    result = await repo.fail_running(
        job.id, 1, JobStatus.TRANSCRIBING, "timeout", JobErrorKind.TRANSIENT
    )

    assert result is None
    assert await repo.find_by_id(job.id) == job


@pytest.mark.parametrize(
    "current", [JobStatus.PENDING, JobStatus.DONE, JobStatus.FAILED, JobStatus.CANCELLED]
)
async def test_fail_running_refuses_a_step_that_is_not_a_running_one(current: JobStatus) -> None:
    # The contract is "a claimed job". PENDING has its own path (fail_pending);
    # accepting it here would let a caller fail a job no worker ever took.
    repo = InMemoryJobRepository()
    job = a_job()
    await repo.save(job)

    with pytest.raises(InvalidJobError):
        await repo.fail_running(job.id, 1, current, "boom", JobErrorKind.TRANSIENT)

    assert await repo.find_by_id(job.id) == job  # status and version untouched


@pytest.mark.parametrize("current", [s for s in JobStatus if s not in CLAIMED_STATUSES])
async def test_advance_refuses_a_step_that_is_not_a_running_one(current: JobStatus) -> None:
    # Same port rule as fail_running: a caller bug, refused before the row is looked up
    # (no such job here), and the message names the method that was called.
    repo = InMemoryJobRepository()

    with pytest.raises(InvalidJobError, match="^advance needs a claimed step"):
        await repo.advance(uuid.uuid4(), 1, current, JobStatus.SEGMENTING)


async def test_fail_running_names_itself_when_it_refuses_a_step() -> None:
    repo = InMemoryJobRepository()

    with pytest.raises(InvalidJobError, match="^fail_running needs a claimed step"):
        await repo.fail_running(uuid.uuid4(), 1, JobStatus.PENDING, "boom", JobErrorKind.TRANSIENT)


async def test_a_cancel_request_wins_over_an_illegal_target() -> None:
    repo = InMemoryJobRepository()
    job = await a_claimed_job(repo, cancel=True)

    result = await repo.advance(job.id, 1, JobStatus.DOWNLOADING, JobStatus.DONE)

    assert result is not None and result.status is JobStatus.CANCELLED


# --- complete: the last step, with the cancel check under the same lock (wave 4) --


async def a_segmenting_job(repo: InMemoryJobRepository, *, cancel: bool = False) -> Job:
    job = a_job()
    job.start()
    job.advance(JobStatus.SEGMENTING)
    if cancel:
        job.cancel()
    await repo.save(job)
    return job


async def test_complete_moves_a_segmenting_job_to_done() -> None:
    repo = InMemoryJobRepository()
    job = await a_segmenting_job(repo)

    done = await repo.complete(job.id, 1)

    assert done is not None
    assert (done.status, done.version) == (JobStatus.DONE, job.version + 1)
    assert await repo.find_by_id(job.id) == done


async def test_complete_confirms_a_requested_cancel_instead() -> None:
    repo = InMemoryJobRepository()
    job = await a_segmenting_job(repo, cancel=True)

    result = await repo.complete(job.id, 1)

    assert result is not None and result.status is JobStatus.CANCELLED
    assert await repo.find_by_id(job.id) == result


async def test_complete_writes_nothing_for_another_attempt_or_step_or_job() -> None:
    repo = InMemoryJobRepository()
    segmenting = await a_segmenting_job(repo)
    downloading = await a_claimed_job(repo)

    assert await repo.complete(segmenting.id, 2) is None
    assert await repo.complete(downloading.id, 1) is None
    assert await repo.complete(uuid.uuid4(), 1) is None
    assert await repo.find_by_id(segmenting.id) == segmenting
    assert await repo.find_by_id(downloading.id) == downloading


async def test_complete_works_only_once() -> None:
    repo = InMemoryJobRepository()
    job = await a_segmenting_job(repo)

    assert await repo.complete(job.id, 1) is not None
    assert await repo.complete(job.id, 1) is None
