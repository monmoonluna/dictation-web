"""Job lifecycle (State pattern): the rules that must not depend on queue or DB."""

import uuid
from datetime import UTC, datetime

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
    JobStatus.FAILED: {"retry", "cancel"},
    JobStatus.CANCELLED: set(),
}


# Asking again to cancel a job that is already cancelled is accepted and changes
# nothing (idempotent), so a double click or a client retry is not an error.
IDEMPOTENT = {(JobStatus.CANCELLED, "cancel"), (JobStatus.CANCELLED, "confirm_cancel")}


def snapshot(job: Job) -> tuple:
    # version too: a refused action must not look like a change to SSE readers.
    # (Not updated_at: comparing wall-clock stamps is what round 2 removed.)
    return (job.status, job.attempt, job.error, job.error_kind, job.cancel_requested, job.version)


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
    elif (status, action) in IDEMPOTENT:
        pass  # accepted and changes nothing; covered by its own tests
    elif action == "confirm_cancel" and status in {
        JobStatus.DOWNLOADING,
        JobStatus.TRANSCRIBING,
        JobStatus.SEGMENTING,
    }:
        pass  # legal only after cancel(); covered by its own tests
    else:
        with pytest.raises(InvalidJobTransitionError):
            ACTIONS[action](job)
        assert snapshot(job) == before  # a rejected move changes no tracked field


@pytest.mark.parametrize("terminal", [JobStatus.DONE, JobStatus.CANCELLED])
@pytest.mark.parametrize("action", list(ACTIONS))
def test_done_and_cancelled_are_terminal(terminal: JobStatus, action: str) -> None:
    if (terminal, action) in IDEMPOTENT:
        return  # accepted without effect; see the idempotent-cancel tests
    job = job_in(terminal)

    with pytest.raises(InvalidJobTransitionError):
        ACTIONS[action](job)

    assert job.status is terminal


def test_done_is_only_reachable_by_completing_from_segmenting() -> None:
    # Run every action (plus an explicit advance to DONE) on a real job in every status.
    attempts = {**ACTIONS, "advance_to_done": lambda job: job.advance(JobStatus.DONE)}
    reached_from: set[tuple[JobStatus, str]] = set()
    for status in JobStatus:
        for name, act in attempts.items():
            job = job_in(status)
            try:
                act(job)
            except InvalidJobTransitionError:
                continue
            if job.status is JobStatus.DONE and status is not JobStatus.DONE:
                reached_from.add((status, name))

    assert reached_from == {(JobStatus.SEGMENTING, "complete")}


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


# --- review fixes: cancellation must survive failure and retry --------------


def test_a_cancellation_request_refreshes_updated_at() -> None:
    job = a_job()
    job.start()
    job.updated_at = datetime(2000, 1, 1, tzinfo=UTC)

    job.cancel()

    assert job.updated_at > datetime(2000, 1, 1, tzinfo=UTC)


def test_asking_again_to_cancel_does_not_touch_updated_at() -> None:
    job = a_job()
    job.start()
    job.cancel()
    first = job.updated_at

    job.cancel()

    assert job.updated_at == first


def test_a_job_that_fails_after_cancellation_was_requested_ends_cancelled() -> None:
    job = a_job()
    job.start()
    job.cancel()  # requested while it was running
    job.fail("network dropped", JobErrorKind.TRANSIENT)  # then the network dropped

    assert job.status is JobStatus.CANCELLED  # the user's wish wins; it never runs again
    assert job.error == "network dropped"  # the reason is kept for the record
    assert job.attempt == 1


def test_a_permanent_failure_after_cancellation_was_requested_also_ends_cancelled() -> None:
    job = a_job()
    job.start()
    job.cancel()
    job.fail("corrupt file", JobErrorKind.PERMANENT)

    assert job.status is JobStatus.CANCELLED
    assert job.cancel_requested is True


def test_a_failed_job_that_can_still_be_retried_can_be_cancelled() -> None:
    job = a_job()
    job.start()
    job.fail("redis timeout", JobErrorKind.TRANSIENT)

    job.cancel()

    assert job.status is JobStatus.CANCELLED
    with pytest.raises(InvalidJobTransitionError):
        job.retry()  # and it can no longer be retried


def test_a_permanently_failed_job_cannot_be_cancelled() -> None:
    job = a_job()
    job.start()
    job.fail("corrupt file", JobErrorKind.PERMANENT)

    with pytest.raises(InvalidJobTransitionError):
        job.cancel()

    assert job.status is JobStatus.FAILED


def test_a_job_with_no_attempts_left_cannot_be_cancelled() -> None:
    job = a_job(max_attempts=1)
    job.start()
    job.fail("timeout", JobErrorKind.TRANSIENT)  # transient, but attempt 1 of 1

    with pytest.raises(InvalidJobTransitionError):
        job.cancel()

    assert job.status is JobStatus.FAILED


# --- cancelling twice is not an error (idempotent) --------------------------


def test_cancelling_an_already_cancelled_job_is_accepted_and_changes_nothing() -> None:
    job = a_job()
    job.cancel()  # PENDING -> CANCELLED
    before = snapshot(job)
    stamp = job.updated_at

    job.cancel()  # a double click: must not raise

    assert snapshot(job) == before
    assert job.updated_at == stamp


def test_cancelling_a_retryable_failed_job_twice_is_accepted() -> None:
    job = a_job()
    job.start()
    job.fail("redis timeout", JobErrorKind.TRANSIENT)
    job.cancel()

    job.cancel()

    assert job.status is JobStatus.CANCELLED


def test_cancelling_a_done_job_is_still_refused() -> None:
    job = job_in(JobStatus.DONE)

    with pytest.raises(InvalidJobTransitionError):
        job.cancel()


def test_confirming_the_cancellation_of_a_cancelled_job_is_accepted() -> None:
    # A redelivered message may ask the worker to confirm a job that `fail()` already
    # settled as CANCELLED. That must not be an error: the state is what was wanted.
    job = a_job()
    job.start()
    job.cancel()
    job.fail("network dropped", JobErrorKind.TRANSIENT)  # settles as CANCELLED
    before = snapshot(job)

    job.confirm_cancel()

    assert snapshot(job) == before


def test_confirming_the_cancellation_of_a_done_job_is_still_refused() -> None:
    job = job_in(JobStatus.DONE)

    with pytest.raises(InvalidJobTransitionError):
        job.confirm_cancel()


# --- version: a clock-free counter of every observable change ---------------


def test_a_new_job_starts_at_version_one() -> None:
    assert a_job().version == 1


def test_every_change_bumps_the_version_by_exactly_one() -> None:
    job = a_job()

    job.start()
    assert job.version == 2  # status change
    job.cancel()
    assert job.version == 3  # the cancel flag is set
    job.fail("x", JobErrorKind.TRANSIENT)
    assert job.version == 4  # one failure is one change, not two (error + status)


def test_a_retry_is_one_change() -> None:
    job = a_job()
    job.start()
    job.fail("x", JobErrorKind.TRANSIENT)
    before = job.version

    job.retry()

    assert job.version == before + 1


def test_a_refused_or_repeated_action_does_not_bump_the_version() -> None:
    job = a_job()
    job.cancel()  # PENDING -> CANCELLED
    before = job.version

    job.cancel()  # idempotent
    job.confirm_cancel()  # idempotent
    with pytest.raises(InvalidJobTransitionError):
        job.start()

    assert job.version == before


# --- a job rebuilt from storage must be valid too ---------------------------


def rebuilt(**fields: object) -> Job:
    return Job(id=uuid.uuid4(), lesson_id=uuid.uuid4(), owner_id=uuid.uuid4(), **fields)  # type: ignore[arg-type]


def test_a_job_rebuilt_from_plain_strings_is_coerced_to_enums() -> None:
    job = rebuilt(status="FAILED", error_kind="TRANSIENT", error="timeout")

    assert job.status is JobStatus.FAILED
    assert job.error_kind is JobErrorKind.TRANSIENT
    job.retry()  # a retryable failure must not be misread as permanent
    assert job.status is JobStatus.PENDING


@pytest.mark.parametrize("bad", [{"status": "NOPE"}, {"status": "FAILED", "error_kind": "NOPE"}])
def test_an_unknown_status_or_error_kind_is_rejected(bad: dict) -> None:
    with pytest.raises(InvalidJobError):
        rebuilt(**bad)


@pytest.mark.parametrize(
    "impossible",
    [
        {"status": JobStatus.DONE, "cancel_requested": True},
        {"status": JobStatus.PENDING, "cancel_requested": True},  # PENDING cancels at once
        {
            "status": JobStatus.FAILED,
            "error": "boom",  # complete error data, so only the cancel-flag rule can reject it
            "error_kind": JobErrorKind.TRANSIENT,
            "cancel_requested": True,
        },
        {"status": JobStatus.FAILED},  # a failure with no kind cannot be classified
    ],
)
def test_a_state_that_the_transitions_can_never_produce_is_rejected(impossible: dict) -> None:
    with pytest.raises(InvalidJobError):
        rebuilt(**impossible)


def test_numbers_and_ids_rebuilt_from_strings_are_coerced() -> None:
    job_id = uuid.uuid4()
    job = rebuilt(attempt="2", max_attempts="3", version="4")
    job2 = Job(id=str(job_id), lesson_id=str(uuid.uuid4()), owner_id=str(uuid.uuid4()))  # type: ignore[arg-type]

    assert (job.attempt, job.max_attempts, job.version) == (2, 3, 4)
    assert job2.id == job_id


@pytest.mark.parametrize(
    "bad",
    [
        {"attempt": "x"},
        {"attempt": True},  # a bool is not a count
        {"attempt": 2.5},
        {"max_attempts": None},
        {"version": 0},  # the contract says version starts at 1
        {"version": -5},
        {"version": "0"},
        {"max_attempts": " 3"},  # only plain ASCII digits count as a stored number
        {"max_attempts": "+3"},
        {"max_attempts": "1_0"},
        {"max_attempts": "\u0663"},  # Arabic-Indic digit three
        {"cancel_requested": "false"},  # a non-empty string would read as True
        {"created_at": datetime(2026, 1, 1)},  # naive time: the zone is unknown
        {"updated_at": "yesterday"},
    ],
    ids=lambda bad: next(iter(bad)) + "=" + repr(next(iter(bad.values()))),
)
def test_a_badly_typed_field_is_a_domain_error_not_a_crash(bad: dict) -> None:
    with pytest.raises(InvalidJobError):
        rebuilt(**bad)


def test_a_badly_typed_id_is_a_domain_error() -> None:
    with pytest.raises(InvalidJobError):
        Job(id="nope", lesson_id=uuid.uuid4(), owner_id=uuid.uuid4())  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "status", [JobStatus.PENDING, JobStatus.DOWNLOADING, JobStatus.SEGMENTING, JobStatus.DONE]
)
def test_error_data_cannot_sit_on_a_status_that_never_carries_it(status: JobStatus) -> None:
    with pytest.raises(InvalidJobError):
        rebuilt(status=status, error="old failure", error_kind=JobErrorKind.TRANSIENT)


@pytest.mark.parametrize(
    "half",
    [{"error": "boom"}, {"error_kind": JobErrorKind.TRANSIENT}],
    ids=["no-kind", "no-reason"],
)
def test_error_and_error_kind_come_together(half: dict) -> None:
    with pytest.raises(InvalidJobError):
        rebuilt(status=JobStatus.CANCELLED, **half)


def test_a_cancelled_job_may_keep_the_failure_that_lost_to_the_cancel_request() -> None:
    job = rebuilt(status=JobStatus.CANCELLED, error="network", error_kind="TRANSIENT")

    assert job.error_kind is JobErrorKind.TRANSIENT


# --- the transitions must not produce what a rebuild would reject -----------


def test_fail_coerces_a_plain_string_kind_so_retry_still_works() -> None:
    job = a_job()
    job.start()

    job.fail("timeout", "TRANSIENT")  # type: ignore[arg-type]

    assert job.error_kind is JobErrorKind.TRANSIENT
    job.retry()
    assert job.status is JobStatus.PENDING


@pytest.mark.parametrize(
    ("reason", "kind"),
    [
        (None, JobErrorKind.TRANSIENT),
        ("", JobErrorKind.TRANSIENT),  # an empty reason explains nothing
        ("   ", JobErrorKind.TRANSIENT),
        ("x", "NOPE"),
        ("x", None),
    ],
)
def test_fail_with_a_bad_reason_or_kind_is_refused_and_changes_nothing(
    reason: object, kind: object
) -> None:
    job = a_job()
    job.start()
    before = snapshot(job)

    with pytest.raises(InvalidJobError):
        job.fail(reason, kind)  # type: ignore[arg-type]

    assert snapshot(job) == before


def test_a_row_changed_by_a_conditional_update_still_loads_after_a_retry() -> None:
    # A conditional UPDATE (e.g. "queue send failed -> FAILED") changes the status in the
    # database without going through the entity, so `version` does not move. The job
    # must still load and retry, and the retried job must load again.
    job = rebuilt(status="FAILED", error="queue send failed", error_kind="TRANSIENT", version=1)

    job.retry()

    assert (job.attempt, job.version) == (2, 2)
    assert Job(**vars(job)) == job


# --- advance() checks its input like fail() does -----------------------------


def test_advance_coerces_a_plain_string_target_to_the_enum() -> None:
    job = a_job()
    job.start()

    job.advance("SEGMENTING")  # type: ignore[arg-type]  # e.g. from a queue payload

    assert job.status is JobStatus.SEGMENTING


@pytest.mark.parametrize("target", ["NOPE", "segmenting", None, 7])
@pytest.mark.parametrize("status", [JobStatus.PENDING, JobStatus.DOWNLOADING, JobStatus.DONE])
def test_advance_with_an_unknown_target_is_a_domain_error_and_changes_nothing(
    status: JobStatus, target: object
) -> None:
    job = job_in(status)
    before = snapshot(job)

    with pytest.raises(InvalidJobError):
        job.advance(target)  # type: ignore[arg-type]

    assert snapshot(job) == before


@pytest.mark.parametrize("blank", ["", "   "])
def test_a_stored_failure_with_a_blank_reason_is_rejected(blank: str) -> None:
    # fail() never writes a blank reason, so a row holding one is corrupt.
    with pytest.raises(InvalidJobError):
        rebuilt(status=JobStatus.FAILED, error=blank, error_kind=JobErrorKind.TRANSIENT)
