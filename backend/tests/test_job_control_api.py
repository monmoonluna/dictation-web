"""POST /jobs/{id}/cancel, POST /jobs/{id}/retry, GET /jobs/{id}/events."""

import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_current_user
from app.api.dependencies.job_control import get_job_progress_store, get_job_transactions
from app.api.dependencies.jobs import get_command_queue, get_job_repository, get_unit_of_work
from app.api.dependencies.rate_limit import get_rate_limiter
from app.api.dependencies.transcription import get_lesson_repository
from app.domain.entities.user import User
from app.domain.value_objects.email import Email
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus
from app.domain.value_objects.password_hash import PasswordHash
from app.domain.value_objects.role import Role
from app.infrastructure.database.session import get_db
from app.infrastructure.memory.in_memory_job_progress import InMemoryJobProgressStore
from app.infrastructure.memory.in_memory_job_transactions import InMemoryJobTransactions
from app.infrastructure.rate_limit.in_memory_rate_limiter import InMemoryRateLimiter
from app.main import create_app
from tests.test_job_control import World

HASH = PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$" + "x" * 60)


class SpySession:
    closed = False

    async def close(self) -> None:
        self.closed = True


def client(world: World, user_id: uuid.UUID | None = None, role: Role = Role.USER) -> TestClient:
    app = create_app()
    session = SpySession()
    user = User(
        id=user_id or world.owner,
        email=Email("a@example.com"),
        password_hash=HASH,
        full_name="A",
        is_active=True,
        role=role,
    )
    overrides = {
        get_lesson_repository: lambda: world.lessons,
        get_job_repository: lambda: world.jobs,
        get_command_queue: lambda: world.queue,
        get_unit_of_work: lambda: world.uow,
        get_current_user: lambda: user,
        get_db: lambda: session,
        get_job_progress_store: InMemoryJobProgressStore,
        get_job_transactions: lambda: InMemoryJobTransactions(world.jobs, world.lessons),
    }
    app.dependency_overrides.update(overrides)
    test_client = TestClient(app)
    test_client.session = session  # type: ignore[attr-defined]
    return test_client


def url(world: World, action: str) -> str:
    return f"/api/v1/jobs/{world.job.id}/{action}"


def test_retry_answers_202_with_the_new_attempt() -> None:
    world = World(JobStatus.FAILED)
    response = client(world).post(url(world, "retry"))
    assert response.status_code == 202
    assert (response.json()["status"], response.json()["attempt"]) == ("PENDING", 2)
    assert response.headers["Location"] == f"/api/v1/jobs/{world.job.id}"


def test_cancel_answers_202_twice() -> None:
    world = World(JobStatus.PENDING)
    api = client(world)
    for _ in range(2):
        response = api.post(url(world, "cancel"))
        assert (response.status_code, response.json()["status"]) == (202, "CANCELLED")


@pytest.mark.parametrize(
    ("action", "status", "code"),
    [
        ("retry", JobStatus.DOWNLOADING, "JOB_ALREADY_RUNNING"),
        ("retry", JobStatus.DONE, "INVALID_JOB_TRANSITION"),
        ("cancel", JobStatus.DONE, "INVALID_JOB_TRANSITION"),
    ],
)
def test_a_refused_action_is_a_409(action: str, status: JobStatus, code: str) -> None:
    world = World(status)
    response = client(world).post(url(world, action))
    assert (response.status_code, response.json()["detail"]["code"]) == (409, code)


def test_retry_with_the_queue_down_is_a_503() -> None:
    world = World(JobStatus.FAILED)
    world.queue.go_down()
    response = client(world).post(url(world, "retry"))
    assert (response.status_code, response.json()["detail"]["code"]) == (503, "QUEUE_UNAVAILABLE")


@pytest.mark.parametrize(
    ("method", "action"), [("POST", "retry"), ("POST", "cancel"), ("GET", "events")]
)
def test_someone_elses_job_is_a_404(method: str, action: str) -> None:
    world = World(JobStatus.FAILED)
    response = client(world, uuid.uuid4()).request(method, url(world, action))
    assert (response.status_code, response.json()["detail"]["code"]) == (404, "JOB_NOT_FOUND")


@pytest.mark.parametrize(
    ("method", "action"), [("POST", "retry"), ("POST", "cancel"), ("GET", "events")]
)
def test_a_token_is_required(method: str, action: str) -> None:
    world = World(JobStatus.FAILED)
    api = client(world)
    del api.app.dependency_overrides[get_current_user]  # type: ignore[attr-defined]
    assert api.request(method, url(world, action)).status_code == 401


def test_the_stream_sends_a_snapshot_in_the_shape_of_the_contract() -> None:
    world = World(JobStatus.FAILED, JobErrorKind.PERMANENT)
    api = client(world)
    response = api.get(url(world, "events"))
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    lines = response.text.strip().split("\n")
    assert lines[0] == "id: 1"
    data = json.loads(lines[1].removeprefix("data: "))
    assert data["updated_at"].endswith(("Z", "+00:00"))
    del data["updated_at"]
    assert data == {
        "job_id": str(world.job.id),
        "lesson_id": str(world.lesson.id),
        "status": "FAILED",
        "progress": 0,
        "message": None,
        "error": "network",
        "error_kind": "PERMANENT",
        "seq": 1,
        "version": 2,
    }


def test_the_request_session_is_given_back_before_streaming() -> None:
    # FastAPI closes `yield` dependencies after the response; a stream would otherwise
    # hold one pooled connection for minutes.
    world = World(JobStatus.CANCELLED)
    api = client(world)
    api.get(url(world, "events"))
    assert api.session.closed  # type: ignore[attr-defined]


def test_an_admin_may_watch_but_not_control_someone_elses_job() -> None:
    world = World(JobStatus.CANCELLED)
    api = client(world, uuid.uuid4(), Role.ADMIN)
    assert api.get(url(world, "events")).status_code == 200
    assert api.post(url(world, "cancel")).status_code == 404


def test_the_contract_describes_the_events_of_the_stream() -> None:
    spec = create_app().openapi()
    operation = spec["paths"]["/api/v1/jobs/{job_id}/events"]["get"]
    content = operation["responses"]["200"]["content"]
    assert list(content) == ["text/event-stream"]
    schema = content["text/event-stream"]["schema"]
    assert schema["properties"]["seq"]["type"] == "integer"
    assert set(schema["required"]) == set(schema["properties"])
    assert schema["properties"]["status"]["$ref"] == "#/components/schemas/JobStatus"
    assert {"JobStatus", "JobErrorKind"} <= set(spec["components"]["schemas"])
    for code in ("401", "403", "404", "422"):  # errors stay JSON
        assert list(operation["responses"][code]["content"]) == ["application/json"]


# --- rate limits (review of PR #67) ----------------------------------------------


def _limited(world: World, monkeypatch: pytest.MonkeyPatch, name: str) -> TestClient:
    monkeypatch.setenv(name, "2")
    api = client(world)
    limiter = InMemoryRateLimiter()
    api.app.dependency_overrides[get_rate_limiter] = lambda: limiter  # type: ignore[attr-defined]
    return api


def test_retries_are_counted_with_job_submissions(monkeypatch: pytest.MonkeyPatch) -> None:
    world = World(JobStatus.FAILED)
    api = _limited(world, monkeypatch, "RATE_LIMIT_JOB_SUBMISSIONS")
    api.post(f"/api/v1/lessons/{uuid.uuid4()}/jobs")
    api.post(f"/api/v1/lessons/{uuid.uuid4()}/jobs")

    response = api.post(url(world, "retry"))

    assert response.status_code == 429
    assert "Retry-After" in response.headers
    assert world.queue.published == []


def test_opening_streams_is_limited_per_user(monkeypatch: pytest.MonkeyPatch) -> None:
    world = World(JobStatus.DONE)
    api = _limited(world, monkeypatch, "RATE_LIMIT_JOB_STREAMS")

    statuses = [api.get(url(world, "events")).status_code for _ in range(3)]

    assert statuses == [200, 200, 429]
    # A separate count: following jobs must not use up the right to submit them.
    assert api.post(url(world, "cancel")).status_code == 409
