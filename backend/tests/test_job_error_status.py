"""The two job errors added in wave 2 answer with their contract status, not the 400 default.

api-contract.md: JOB_ALREADY_RUNNING is 409, QUEUE_UNAVAILABLE is 503. Without an
entry in STATUS_BY_ERROR both would silently answer 400 (and PR #24's coverage test
would fail once both PRs are in develop).
"""

from app.api.middleware.error_handlers import STATUS_BY_ERROR
from app.domain.exceptions import JobAlreadyRunningError, QueueUnavailableError


def test_a_job_already_running_is_a_conflict() -> None:
    assert STATUS_BY_ERROR.get(JobAlreadyRunningError) == 409


def test_an_unreachable_queue_is_service_unavailable() -> None:
    assert STATUS_BY_ERROR.get(QueueUnavailableError) == 503
