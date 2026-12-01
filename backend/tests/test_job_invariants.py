"""Property-style tests: random action sequences must never break a Job invariant.

`test_job_state.py` checks one action from one hand-built state. Bugs hide in
the *order* of events (cancel, then fail, then retry), so here we replay many
random sequences and check the invariants after every single step.
"""

import dataclasses
import random
import uuid

import pytest

from app.domain.entities.job import Job
from app.domain.exceptions import InvalidJobTransitionError
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus

ACTIONS = (
    "start",
    "advance_transcribing",
    "advance_segmenting",
    "complete",
    "fail_transient",
    "fail_permanent",
    "retry",
    "cancel",
    "confirm_cancel",
)

TERMINAL = {JobStatus.DONE, JobStatus.CANCELLED}


def apply(job: Job, action: str) -> None:
    if action == "start":
        job.start()
    elif action == "advance_transcribing":
        job.advance(JobStatus.TRANSCRIBING)
    elif action == "advance_segmenting":
        job.advance(JobStatus.SEGMENTING)
    elif action == "complete":
        job.complete()
    elif action == "fail_transient":
        job.fail("boom", JobErrorKind.TRANSIENT)
    elif action == "fail_permanent":
        job.fail("boom", JobErrorKind.PERMANENT)
    elif action == "retry":
        job.retry()
    elif action == "cancel":
        job.cancel()
    elif action == "confirm_cancel":
        job.confirm_cancel()


def observable(job: Job) -> tuple:
    """Everything a reader of the job can see (the progress event carries error too)."""
    return job.status, job.cancel_requested, job.attempt, job.error, job.error_kind


def snapshot(job: Job) -> tuple[tuple, int]:
    return observable(job), job.version


def as_stored(job: Job) -> dict:
    """The job as a store hands it back: ids, enums and counts as plain strings.

    `cancel_requested` and the timestamps stay typed, as a typed DB row gives them.
    """
    row = dataclasses.asdict(job)
    for name in ("id", "lesson_id", "owner_id", "attempt", "max_attempts", "version"):
        row[name] = str(row[name])
    row["status"] = job.status.value
    row["error_kind"] = job.error_kind.value if job.error_kind else None
    return row


def check_invariants(job: Job, before: tuple, history: list[str]) -> None:
    where = f"after {history}"

    # Validation must never be stricter than the transitions: every state they can
    # reach has to survive a round trip through storage unchanged.
    again = Job(**as_stored(job))
    assert again == job, where
    # `==` cannot tell "FAILED" from JobStatus.FAILED (StrEnum), so check the enums are real.
    assert again.status is job.status and again.error_kind is job.error_kind, where
    seen, version = before
    status = seen[0]

    assert 1 <= job.attempt <= job.max_attempts, where
    # A cancel request must never be overridden by success.
    assert not (job.cancel_requested and job.status is JobStatus.DONE), where
    # A failed job must not keep a dangling cancel request.
    assert not (job.status is JobStatus.FAILED and job.cancel_requested), where
    # Terminal states never change.
    if status in TERMINAL:
        assert job.status is status, where
    # Every observable change bumps `version` by exactly one, and nothing else does.
    # (A counter, not the wall clock: Windows clocks tick only every ~15 ms.)
    changed = observable(job) != seen
    assert job.version == version + (1 if changed else 0), where


@pytest.mark.parametrize("seed", range(300))
def test_random_action_sequences_keep_every_invariant(seed: int) -> None:
    rng = random.Random(seed)
    job = Job.create(lesson_id=uuid.uuid4(), owner_id=uuid.uuid4(), max_attempts=rng.randint(1, 3))
    history: list[str] = []

    for _ in range(rng.randint(3, 25)):
        action = rng.choice(ACTIONS)
        before = snapshot(job)
        history.append(action)
        try:
            apply(job, action)
        except InvalidJobTransitionError:
            # A refused action must leave every observable field and the version as they were.
            assert snapshot(job) == before, f"refused {action} changed the job: {history}"
        check_invariants(job, before, history)
