"""POST /lessons/{id}/jobs and GET /jobs/{id}.

The use case (`SubmitMediaJob`) is already covered by C's tests. What is new
here is the HTTP surface: which status code each domain error becomes, that
`owner_id` comes from the token rather than the body, and that someone else's
job answers 404 rather than 403.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_current_user
from app.api.dependencies.jobs import (
    get_command_queue,
    get_job_repository,
    get_unit_of_work,
)
from app.api.dependencies.transcription import get_lesson_repository
from app.domain.entities.job import Job
from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.entities.user import User
from app.domain.exceptions import QueueUnavailableError
from app.domain.value_objects.email import Email
from app.domain.value_objects.job_status import JobStatus
from app.domain.value_objects.lesson_status import LessonStatus
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.domain.value_objects.password_hash import PasswordHash
from app.domain.value_objects.role import Role
from app.infrastructure.database.repositories.sqlalchemy_job_repository import (
    CorruptJobDataError,
)
from app.infrastructure.memory.in_memory_job_repository import InMemoryJobRepository
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.memory.in_memory_unit_of_work import InMemoryUnitOfWork
from app.infrastructure.messaging.fake_command_queue import FakeCommandQueue
from app.main import create_app

OWNER_ID = uuid.uuid4()
STRANGER_ID = uuid.uuid4()
ADMIN_ID = uuid.uuid4()

HASH = PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$" + "x" * 60)


class BrokenQueue(FakeCommandQueue):
    """Stands in for Redis being unreachable."""

    async def publish(self, command) -> None:
        raise QueueUnavailableError("redis is down")


class CorruptRowRepository(InMemoryJobRepository):
    """Stands in for the SQL adapter meeting a stored row that breaks a Job rule.

    `find_by_id` builds the entity from whatever the row holds, so it raises.
    `find_by_id_for_owner` filters on the owner in the query, so another user's
    row is never built and the caller just gets None.
    """

    async def find_by_id(self, entity_id: uuid.UUID) -> Job | None:
        raise CorruptJobDataError(f"Job {entity_id} is stored in an invalid state")

    async def find_by_id_for_owner(self, job_id: uuid.UUID, owner_id: uuid.UUID) -> Job | None:
        job = await InMemoryJobRepository.find_by_id(self, job_id)
        if job is None or job.owner_id != owner_id:
            return None
        raise CorruptJobDataError(f"Job {job_id} is stored in an invalid state")


def a_user(user_id: uuid.UUID, role: Role = Role.USER) -> User:
    return User(
        id=user_id,
        email=Email(f"{user_id.hex[:8]}@example.com"),
        password_hash=HASH,
        full_name="Someone",
        is_active=True,
        role=role,
    )


def a_lesson(
    owner_id: uuid.UUID = OWNER_ID,
    visibility: LessonVisibility = LessonVisibility.PRIVATE,
    status: LessonStatus = LessonStatus.DRAFT,
) -> Lesson:
    lesson = Lesson.create(
        owner_id=owner_id,
        title="Weather report",
        source_type="local_file",
        media_path="storage/media/a.wav",
        language="en",
    )
    lesson.visibility = visibility
    if status is LessonStatus.PROCESSING:
        lesson.mark_processing()
    elif status is LessonStatus.READY:
        lesson.attach_sentences(
            [Sentence(index=0, text="hello", start_seconds=0.0, end_seconds=2.0)],
            duration_seconds=2.0,
        )
    return lesson


@pytest.fixture
def lessons() -> InMemoryLessonRepository:
    return InMemoryLessonRepository()


@pytest.fixture
def jobs() -> InMemoryJobRepository:
    return InMemoryJobRepository()


def client_for(
    lessons: InMemoryLessonRepository,
    jobs: InMemoryJobRepository,
    user_id: uuid.UUID = OWNER_ID,
    role: Role = Role.USER,
    queue: FakeCommandQueue | None = None,
    raise_server_exceptions: bool = True,
) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_lesson_repository] = lambda: lessons
    app.dependency_overrides[get_job_repository] = lambda: jobs
    app.dependency_overrides[get_command_queue] = lambda: queue or FakeCommandQueue()
    app.dependency_overrides[get_unit_of_work] = lambda: InMemoryUnitOfWork()
    app.dependency_overrides[get_current_user] = lambda: a_user(user_id, role)
    return TestClient(app, raise_server_exceptions=raise_server_exceptions)


# --- submitting -----------------------------------------------------------


async def test_submitting_returns_202_and_the_job(lessons, jobs) -> None:
    lesson = await lessons.save(a_lesson())

    response = client_for(lessons, jobs).post(f"/api/v1/lessons/{lesson.id}/jobs")

    assert response.status_code == 202, "202 means accepted, not finished"
    body = response.json()
    assert body["lesson_id"] == str(lesson.id)
    assert body["status"] == JobStatus.PENDING.value
    assert body["attempt"] == 1


async def test_the_response_carries_a_version_for_sse_ordering(lessons, jobs) -> None:
    """E orders events by (version, seq); without a baseline a late event can
    overwrite a newer one."""
    lesson = await lessons.save(a_lesson())

    body = client_for(lessons, jobs).post(f"/api/v1/lessons/{lesson.id}/jobs").json()

    assert body["version"] >= 1


async def test_the_location_header_points_at_the_job(lessons, jobs) -> None:
    lesson = await lessons.save(a_lesson())

    response = client_for(lessons, jobs).post(f"/api/v1/lessons/{lesson.id}/jobs")

    assert response.headers["Location"] == f"/api/v1/jobs/{response.json()['job_id']}"


async def test_the_lesson_moves_to_processing(lessons, jobs) -> None:
    lesson = await lessons.save(a_lesson())

    client_for(lessons, jobs).post(f"/api/v1/lessons/{lesson.id}/jobs")

    assert (await lessons.find_by_id(lesson.id)).status is LessonStatus.PROCESSING


async def test_the_command_reaches_the_queue(lessons, jobs) -> None:
    lesson = await lessons.save(a_lesson())
    queue = FakeCommandQueue()

    client_for(lessons, jobs, queue=queue).post(f"/api/v1/lessons/{lesson.id}/jobs")

    assert await queue.receive(timeout_seconds=0) is not None


async def test_the_owner_comes_from_the_token_not_the_body(lessons, jobs) -> None:
    lesson = await lessons.save(a_lesson())

    client_for(lessons, jobs).post(
        f"/api/v1/lessons/{lesson.id}/jobs", json={"owner_id": str(STRANGER_ID)}
    )

    stored = (await jobs.find_by_owner(OWNER_ID))[0]
    assert stored.owner_id == OWNER_ID


# --- refusals, each before anything is written ---------------------------


async def test_a_lesson_the_caller_cannot_see_is_404(lessons, jobs) -> None:
    lesson = await lessons.save(a_lesson())

    response = client_for(lessons, jobs, STRANGER_ID).post(f"/api/v1/lessons/{lesson.id}/jobs")

    assert response.status_code == 404, "403 would confirm the id exists"
    assert response.json()["detail"]["code"] == "LESSON_NOT_FOUND"


async def test_a_public_lesson_the_caller_does_not_own_is_403(lessons, jobs) -> None:
    """Visible, so the caller already knows it exists: 403 leaks nothing."""
    lesson = await lessons.save(a_lesson(visibility=LessonVisibility.PUBLIC))

    response = client_for(lessons, jobs, STRANGER_ID).post(f"/api/v1/lessons/{lesson.id}/jobs")

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "FORBIDDEN"


async def test_a_lesson_already_processing_is_409(lessons, jobs) -> None:
    lesson = await lessons.save(a_lesson(status=LessonStatus.PROCESSING))

    response = client_for(lessons, jobs).post(f"/api/v1/lessons/{lesson.id}/jobs")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "JOB_ALREADY_RUNNING"


async def test_a_refused_submit_queues_nothing(lessons, jobs) -> None:
    lesson = await lessons.save(a_lesson(status=LessonStatus.PROCESSING))
    queue = FakeCommandQueue()

    client_for(lessons, jobs, queue=queue).post(f"/api/v1/lessons/{lesson.id}/jobs")

    assert await queue.receive(timeout_seconds=0) is None
    assert await jobs.find_by_owner(OWNER_ID) == []


async def test_a_missing_lesson_is_404(lessons, jobs) -> None:
    response = client_for(lessons, jobs).post(f"/api/v1/lessons/{uuid.uuid4()}/jobs")

    assert response.status_code == 404


async def test_a_malformed_lesson_id_is_422(lessons, jobs) -> None:
    response = client_for(lessons, jobs).post("/api/v1/lessons/not-a-uuid/jobs")

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "VALIDATION_ERROR"


async def test_an_unreachable_queue_is_503(lessons, jobs) -> None:
    """The job is recorded as failed rather than left pending forever, so the
    same call retries it."""
    lesson = await lessons.save(a_lesson())

    response = client_for(lessons, jobs, queue=BrokenQueue()).post(
        f"/api/v1/lessons/{lesson.id}/jobs"
    )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "QUEUE_UNAVAILABLE"


# --- reading a job --------------------------------------------------------


async def test_the_owner_can_read_their_job(lessons, jobs) -> None:
    lesson = await lessons.save(a_lesson())
    client = client_for(lessons, jobs)
    job_id = client.post(f"/api/v1/lessons/{lesson.id}/jobs").json()["job_id"]

    body = client.get(f"/api/v1/jobs/{job_id}").json()

    assert body["job_id"] == job_id
    assert body["status"] == JobStatus.PENDING.value
    assert body["cancel_requested"] is False


async def test_someone_elses_job_is_404(lessons, jobs) -> None:
    lesson = await lessons.save(a_lesson())
    job_id = client_for(lessons, jobs).post(f"/api/v1/lessons/{lesson.id}/jobs").json()["job_id"]

    response = client_for(lessons, jobs, STRANGER_ID).get(f"/api/v1/jobs/{job_id}")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "JOB_NOT_FOUND"


async def test_an_admin_can_read_any_job(lessons, jobs) -> None:
    lesson = await lessons.save(a_lesson())
    job_id = client_for(lessons, jobs).post(f"/api/v1/lessons/{lesson.id}/jobs").json()["job_id"]

    response = client_for(lessons, jobs, ADMIN_ID, Role.ADMIN).get(f"/api/v1/jobs/{job_id}")

    assert response.status_code == 200


async def test_a_missing_job_is_404(lessons, jobs) -> None:
    response = client_for(lessons, jobs).get(f"/api/v1/jobs/{uuid.uuid4()}")

    assert response.status_code == 404


async def test_someone_elses_corrupt_job_is_404_not_500(lessons, jobs) -> None:
    """A row that breaks a Job rule must not make the answer different from a
    missing id: a 500 there would tell the caller the id exists, which is what
    the 404 for someone else's job is there to prevent."""
    lesson = await lessons.save(a_lesson())
    job_id = client_for(lessons, jobs).post(f"/api/v1/lessons/{lesson.id}/jobs").json()["job_id"]
    corrupt = CorruptRowRepository(await jobs.find_all())

    response = client_for(lessons, corrupt, STRANGER_ID).get(f"/api/v1/jobs/{job_id}")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "JOB_NOT_FOUND"


async def test_your_own_corrupt_job_is_still_a_server_error(lessons, jobs) -> None:
    """The owner already knows the id exists, so there is nothing to hide: a
    corrupt row of theirs is our bug and stays a 500."""
    lesson = await lessons.save(a_lesson())
    job_id = client_for(lessons, jobs).post(f"/api/v1/lessons/{lesson.id}/jobs").json()["job_id"]
    corrupt = CorruptRowRepository(await jobs.find_all())

    client = client_for(lessons, corrupt, raise_server_exceptions=False)

    assert client.get(f"/api/v1/jobs/{job_id}").status_code == 500


async def test_the_job_body_has_no_progress_field(lessons, jobs) -> None:
    """Progress lives in Redis and reaches the client over SSE; polling this
    endpoint for a percentage would read Redis on every request."""
    lesson = await lessons.save(a_lesson())
    client = client_for(lessons, jobs)
    job_id = client.post(f"/api/v1/lessons/{lesson.id}/jobs").json()["job_id"]

    assert "progress" not in client.get(f"/api/v1/jobs/{job_id}").json()


def test_both_routes_need_a_token(lessons, jobs) -> None:
    unauthenticated = TestClient(create_app())

    for method, path in [
        ("post", f"/api/v1/lessons/{uuid.uuid4()}/jobs"),
        ("get", f"/api/v1/jobs/{uuid.uuid4()}"),
    ]:
        response = unauthenticated.request(method.upper(), path)
        assert response.status_code == 401, f"{method.upper()} {path} is open"
