"""Job lifecycle (State pattern): the rules that must not depend on queue or DB."""

import uuid

import pytest

from app.domain.entities.job import Job
from app.domain.exceptions import InvalidJobError, InvalidJobTransitionError
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus


def a_job(max_attempts: int = 3) -> Job:
    return Job.create(lesson_id=uuid.uuid4(), owner_id=uuid.uuid4(), max_attempts=max_attempts)


# --- creation ---------------------------------------------------------------


def test_a_new_job_starts_pending_on_its_first_attempt() -> None:
    job = a_job()

    assert job.status is JobStatus.PENDING
    assert job.attempt == 1
    assert job.error is None
    assert job.cancel_requested is False


# --- happy path -------------------------------------------------------------


def test_a_job_with_no_caption_goes_through_transcribing() -> None:
    job = a_job()

    job.start()
    job.advance(JobStatus.TRANSCRIBING)
    job.advance(JobStatus.SEGMENTING)
    job.complete()

    assert job.status is JobStatus.DONE


def test_a_job_with_timed_captions_skips_transcribing() -> None:
    job = a_job()

    job.start()
    job.advance(JobStatus.SEGMENTING)
    job.complete()

    assert job.status is JobStatus.DONE


# --- invalid moves keep the job untouched -----------------------------------


def test_an_invalid_move_raises_and_leaves_the_status_alone() -> None:
    job = a_job()
    job.start()

    with pytest.raises(InvalidJobTransitionError):
        job.advance(JobStatus.DONE)  # DONE is only reachable through complete()

    assert job.status is JobStatus.DOWNLOADING


# --- failure and retry ------------------------------------------------------


@pytest.mark.parametrize(
    "running", [JobStatus.DOWNLOADING, JobStatus.TRANSCRIBING, JobStatus.SEGMENTING]
)
def test_a_running_job_can_fail_and_keeps_the_reason(running: JobStatus) -> None:
    job = a_job()
    job.start()
    if running is not JobStatus.DOWNLOADING:
        job.advance(JobStatus.TRANSCRIBING)
    if running is JobStatus.SEGMENTING:
        job.advance(JobStatus.SEGMENTING)

    job.fail("network dropped", JobErrorKind.TRANSIENT)

    assert job.status is JobStatus.FAILED
    assert job.error == "network dropped"
    assert job.error_kind is JobErrorKind.TRANSIENT


def test_a_transient_failure_can_be_retried_on_a_new_attempt() -> None:
    job = a_job()
    job.start()
    job.fail("redis timeout", JobErrorKind.TRANSIENT)

    job.retry()

    assert job.status is JobStatus.PENDING
    assert job.attempt == 2
    assert job.error is None
    assert job.error_kind is None


def test_a_permanent_failure_cannot_be_retried() -> None:
    job = a_job()
    job.start()
    job.fail("corrupt file", JobErrorKind.PERMANENT)

    with pytest.raises(InvalidJobTransitionError):
        job.retry()

    assert job.status is JobStatus.FAILED
    assert job.attempt == 1


def test_retry_stops_when_the_attempts_run_out() -> None:
    job = a_job(max_attempts=2)
    for _ in range(2):
        job.start()
        job.fail("timeout", JobErrorKind.TRANSIENT)
        if job.attempt < job.max_attempts:
            job.retry()

    with pytest.raises(InvalidJobTransitionError):
        job.retry()

    assert job.attempt == 2
    assert job.status is JobStatus.FAILED


# --- cancellation -----------------------------------------------------------


def test_a_pending_job_is_cancelled_immediately() -> None:
    job = a_job()

    job.cancel()

    assert job.status is JobStatus.CANCELLED


def test_cancelling_a_running_job_only_raises_the_flag() -> None:
    job = a_job()
    job.start()

    job.cancel()

    assert job.cancel_requested is True
    assert job.status is JobStatus.DOWNLOADING  # the worker has not noticed yet


def test_the_worker_confirms_a_requested_cancellation() -> None:
    job = a_job()
    job.start()
    job.cancel()

    job.confirm_cancel()

    assert job.status is JobStatus.CANCELLED


def test_confirm_cancel_without_a_request_is_rejected() -> None:
    job = a_job()
    job.start()

    with pytest.raises(InvalidJobTransitionError):
        job.confirm_cancel()

    assert job.status is JobStatus.DOWNLOADING


def test_a_job_cannot_complete_once_cancellation_was_requested() -> None:
    job = a_job()
    job.start()
    job.advance(JobStatus.SEGMENTING)
    job.cancel()

    with pytest.raises(InvalidJobTransitionError):
        job.complete()

    assert job.status is JobStatus.SEGMENTING  # cancellation wins over the result


@pytest.mark.parametrize("finish", ["done", "failed", "cancelled"])
def test_a_finished_job_cannot_be_cancelled(finish: str) -> None:
    job = a_job()
    if finish == "cancelled":
        job.cancel()
    else:
        job.start()
        if finish == "done":
            job.advance(JobStatus.SEGMENTING)
            job.complete()
        else:
            job.fail("boom", JobErrorKind.PERMANENT)
    before = job.status

    with pytest.raises(InvalidJobTransitionError):
        job.cancel()

    assert job.status is before


# --- the full status x action matrix ----------------------------------------


def job_in(status: JobStatus) -> Job:
    """Drive a fresh job into `status` using only legal public actions."""
    job = a_job()
    if status is JobStatus.CANCELLED:
        job.cancel()
        return job
    if status is JobStatus.PENDING:
        return job
    job.start()
    if status is JobStatus.FAILED:
        job.fail("boom", JobErrorKind.TRANSIENT)
    elif status is not JobStatus.DOWNLOADING:
        if status is JobStatus.TRANSCRIBING:
            job.advance(JobStatus.TRANSCRIBING)
        else:
            job.advance(JobStatus.SEGMENTING)
            if status is JobStatus.DONE:
                job.complete()
    return job


ACTIONS = {
    "start": lambda job: job.start(),
    "advance_to_transcribing": lambda job: job.advance(JobStatus.TRANSCRIBING),
    "advance_to_segmenting": lambda job: job.advance(JobStatus.SEGMENTING),
    "complete": lambda job: job.complete(),
    "fail": lambda job: job.fail("x", JobErrorKind.TRANSIENT),
    "retry": lambda job: job.retry(),
    "cancel": lambda job: job.cancel(),
    "confirm_cancel": lambda job: job.confirm_cancel(),
}

# The single source of truth. `confirm_cancel` is legal for running jobs only
# after `cancel()`, so it is exercised in its own tests above and not listed here.
LEGAL = {
    JobStatus.PENDING: {"start", "fail", "cancel"},
    JobStatus.DOWNLOADING: {"advance_to_transcribing", "advance_to_segmenting", "fail", "cancel"},
    JobStatus.TRANSCRIBING: {"advance_to_segmenting", "fail", "cancel"},
    JobStatus.SEGMENTING: {"complete", "fail", "cancel"},
    JobStatus.DONE: set(),
    JobStatus.FAILED: {"retry"},
    JobStatus.CANCELLED: set(),
}


def snapshot(job: Job) -> tuple:
    return (job.status, job.attempt, job.error, job.error_kind, job.cancel_requested)


@pytest.mark.parametrize("status", list(JobStatus))
@pytest.mark.parametrize("action", list(ACTIONS))
def test_every_status_action_pair_follows_the_transition_table(
    status: JobStatus, action: str
) -> None:
    job = job_in(status)
    before = snapshot(job)

    if action in LEGAL[status]:
        ACTIONS[action](job)
        assert snapshot(job) != before  # a legal move always changes something
    elif action == "confirm_cancel" and status in {
        JobStatus.DOWNLOADING,
        JobStatus.TRANSCRIBING,
        JobStatus.SEGMENTING,
    }:
        pass  # legal only after cancel(); covered by its own tests
    else:
        with pytest.raises(InvalidJobTransitionError):
            ACTIONS[action](job)
        assert snapshot(job) == before  # a rejected move changes nothing


@pytest.mark.parametrize("terminal", [JobStatus.DONE, JobStatus.CANCELLED])
@pytest.mark.parametrize("action", list(ACTIONS))
def test_done_and_cancelled_are_terminal(terminal: JobStatus, action: str) -> None:
    job = job_in(terminal)

    with pytest.raises(InvalidJobTransitionError):
        ACTIONS[action](job)

    assert job.status is terminal


def test_done_is_only_reachable_by_completing_from_segmenting() -> None:
    reachable_from = {
        status
        for status in JobStatus
        for action in ACTIONS
        if action == "complete" and action in LEGAL[status]
    }

    assert reachable_from == {JobStatus.SEGMENTING}


# --- a job must be valid from the moment it exists --------------------------


@pytest.mark.parametrize("max_attempts", [0, -1])
def test_a_job_needs_at_least_one_attempt(max_attempts: int) -> None:
    with pytest.raises(InvalidJobError):
        a_job(max_attempts=max_attempts)


def test_the_attempt_number_cannot_exceed_the_limit() -> None:
    with pytest.raises(InvalidJobError):
        Job(
            id=uuid.uuid4(),
            lesson_id=uuid.uuid4(),
            owner_id=uuid.uuid4(),
            attempt=4,
            max_attempts=3,
        )
