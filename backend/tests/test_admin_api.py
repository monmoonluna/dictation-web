"""Admin API (task 7.1-7.3, `docs/api-contract.md` section 4.4).

Two things must not be wrong here: every route refuses a non-admin, and an
admin cannot lock themself out.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_audit_log, get_current_user, get_user_repository
from app.api.dependencies.jobs import get_job_repository
from app.api.dependencies.transcription import get_lesson_repository
from app.domain.entities.job import Job
from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.entities.user import User
from app.domain.repositories.job_repository import JobOverviewPage
from app.domain.value_objects.email import Email
from app.domain.value_objects.job_status import JobStatus
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.domain.value_objects.password_hash import PasswordHash
from app.domain.value_objects.role import Role
from app.infrastructure.memory.in_memory_audit_log import InMemoryAuditLog
from app.infrastructure.memory.in_memory_job_repository import InMemoryJobRepository
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.memory.in_memory_user_repository import InMemoryUserRepository
from app.main import create_app

HASH = PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$" + "x" * 60)
START = datetime(2026, 12, 1, tzinfo=UTC)


def a_user(name: str, role: Role = Role.USER, minutes: int = 0) -> User:
    """`minutes` spaces the accounts out, so "oldest first" has an answer."""
    return User(
        id=uuid.uuid4(),
        email=Email(f"{name}@example.com"),
        password_hash=HASH,
        full_name=name.title(),
        role=role,
        created_at=START + timedelta(minutes=minutes),
    )


def a_lesson(
    owner: User,
    title: str = "Weather report",
    visibility: LessonVisibility = LessonVisibility.PRIVATE,
) -> Lesson:
    lesson = Lesson.create(
        owner_id=owner.id,
        title=title,
        source_type="local_file",
        media_path="storage/media/a.wav",
        language="en",
    )
    lesson.attach_sentences(
        [Sentence(index=0, text="hello", start_seconds=0.0, end_seconds=2.0)],
        duration_seconds=2.0,
    )
    lesson.visibility = visibility
    return lesson


def a_job(owner: User, idle_for: timedelta = timedelta(0), finished: bool = False) -> Job:
    """A job last touched `idle_for` ago, on a lesson of its own."""
    touched = datetime.now(UTC) - idle_for
    return Job(
        id=uuid.uuid4(),
        lesson_id=uuid.uuid4(),
        owner_id=owner.id,
        status=JobStatus.DONE if finished else JobStatus.PENDING,
        created_at=touched,
        updated_at=touched,
    )


@pytest.fixture
def admin() -> User:
    return a_user("admin", Role.ADMIN, minutes=0)


@pytest.fixture
def users(admin: User) -> InMemoryUserRepository:
    return InMemoryUserRepository([admin])


@pytest.fixture
def lessons() -> InMemoryLessonRepository:
    return InMemoryLessonRepository()


@pytest.fixture
def jobs() -> InMemoryJobRepository:
    return InMemoryJobRepository()


def client_as(
    caller: User,
    users: InMemoryUserRepository | None = None,
    lessons: InMemoryLessonRepository | None = None,
    jobs: InMemoryJobRepository | None = None,
    audit: InMemoryAuditLog | None = None,
) -> TestClient:
    app = create_app()
    audit = audit or InMemoryAuditLog()
    app.dependency_overrides[get_audit_log] = lambda: audit
    app.dependency_overrides[get_user_repository] = lambda: users or InMemoryUserRepository()
    app.dependency_overrides[get_lesson_repository] = lambda: lessons or InMemoryLessonRepository()
    app.dependency_overrides[get_job_repository] = lambda: jobs or InMemoryJobRepository()
    app.dependency_overrides[get_current_user] = lambda: caller
    return TestClient(app)


# --- the gate ---------------------------------------------------------------

ROUTES = [
    ("GET", "/api/v1/admin/users"),
    ("PATCH", f"/api/v1/admin/users/{uuid.uuid4()}"),
    ("GET", "/api/v1/admin/lessons"),
    ("POST", f"/api/v1/admin/lessons/{uuid.uuid4()}/approve"),
    ("GET", "/api/v1/admin/jobs"),
    ("GET", "/api/v1/admin/audit-logs"),
]


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_a_plain_user_is_refused_on_every_route(method: str, path: str) -> None:
    client = client_as(a_user("someone"))

    response = client.request(method, path, json={"is_active": False})

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "FORBIDDEN"


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_no_token_is_401_on_every_route(method: str, path: str) -> None:
    response = TestClient(create_app()).request(method, path, json={"is_active": False})

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "INVALID_TOKEN"


# --- 7.1 users ---------------------------------------------------------------


async def test_users_are_listed_oldest_first_with_a_total(admin, users) -> None:
    await users.save(a_user("second", minutes=2))
    await users.save(a_user("first", minutes=1))

    response = client_as(admin, users).get("/api/v1/admin/users")

    assert response.status_code == 200
    body = response.json()
    assert [item["email"] for item in body["items"]] == [
        "admin@example.com",
        "first@example.com",
        "second@example.com",
    ]
    assert (body["total"], body["limit"], body["offset"]) == (3, 20, 0)


async def test_the_user_list_never_carries_a_password_hash(admin, users) -> None:
    response = client_as(admin, users).get("/api/v1/admin/users")

    assert set(response.json()["items"][0]) == {
        "id",
        "email",
        "full_name",
        "is_active",
        "role",
        "created_at",
    }


async def test_users_are_paginated_and_total_ignores_the_page(admin, users) -> None:
    await users.save(a_user("first", minutes=1))
    await users.save(a_user("second", minutes=2))

    response = client_as(admin, users).get("/api/v1/admin/users?limit=1&offset=1")

    body = response.json()
    assert [item["email"] for item in body["items"]] == ["first@example.com"]
    assert (body["total"], body["limit"], body["offset"]) == (3, 1, 1)


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1", "limit=abc"])
def test_a_bad_page_is_422(admin, users, query: str) -> None:
    response = client_as(admin, users).get(f"/api/v1/admin/users?{query}")

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "VALIDATION_ERROR"


async def test_an_admin_can_lock_an_account(admin, users) -> None:
    target = await users.save(a_user("target", minutes=1))

    response = client_as(admin, users).patch(
        f"/api/v1/admin/users/{target.id}", json={"is_active": False}
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is False
    assert (await users.find_by_id(target.id)).is_active is False


async def test_an_admin_can_unlock_an_account_again(admin, users) -> None:
    target = a_user("target", minutes=1)
    target.is_active = False
    await users.save(target)

    response = client_as(admin, users).patch(
        f"/api/v1/admin/users/{target.id}", json={"is_active": True}
    )

    assert response.json()["is_active"] is True


async def test_an_admin_can_promote_and_lock_in_one_request(admin, users) -> None:
    target = await users.save(a_user("target", minutes=1))

    response = client_as(admin, users).patch(
        f"/api/v1/admin/users/{target.id}", json={"role": "admin", "is_active": False}
    )

    body = response.json()
    assert (body["role"], body["is_active"]) == ("admin", False)


async def test_a_field_left_out_is_left_alone(admin, users) -> None:
    target = await users.save(a_user("target", Role.ADMIN, minutes=1))

    response = client_as(admin, users).patch(
        f"/api/v1/admin/users/{target.id}", json={"is_active": False}
    )

    assert response.json()["role"] == "admin"


@pytest.mark.parametrize("body", [{"is_active": False}, {"role": "user"}])
async def test_an_admin_cannot_lock_or_demote_themself(admin, users, body) -> None:
    response = client_as(admin, users).patch(f"/api/v1/admin/users/{admin.id}", json=body)

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "FORBIDDEN"
    stored = await users.find_by_id(admin.id)
    assert (stored.is_active, stored.role) == (True, Role.ADMIN)


async def test_an_admin_may_send_their_own_account_what_it_already_is(admin, users) -> None:
    """Refusing only what would lock them out, not every self-update."""
    response = client_as(admin, users).patch(
        f"/api/v1/admin/users/{admin.id}", json={"role": "admin", "is_active": True}
    )

    assert response.status_code == 200


def test_an_unknown_user_is_404(admin, users) -> None:
    response = client_as(admin, users).patch(
        f"/api/v1/admin/users/{uuid.uuid4()}", json={"is_active": False}
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "USER_NOT_FOUND"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"is_active": None, "role": None},
        {"role": "owner"},
        {"is_active": "sometimes"},
        {"email": "new@example.com"},
    ],
)
async def test_a_body_that_changes_nothing_valid_is_422(admin, users, body) -> None:
    target = await users.save(a_user("target", minutes=1))

    response = client_as(admin, users).patch(f"/api/v1/admin/users/{target.id}", json=body)

    assert response.status_code == 422


# --- 7.2 lessons -------------------------------------------------------------


async def test_the_review_queue_holds_pending_lessons_of_every_owner(admin, lessons) -> None:
    alice, bob = a_user("alice"), a_user("bob")
    await lessons.save(a_lesson(alice, "Waiting A", LessonVisibility.PENDING_REVIEW))
    await lessons.save(a_lesson(bob, "Waiting B", LessonVisibility.PENDING_REVIEW))
    await lessons.save(a_lesson(alice, "Private", LessonVisibility.PRIVATE))
    await lessons.save(a_lesson(bob, "Public", LessonVisibility.PUBLIC))

    response = client_as(admin, lessons=lessons).get(
        "/api/v1/admin/lessons?visibility=pending_review"
    )

    assert response.status_code == 200
    body = response.json()
    assert {item["title"] for item in body["items"]} == {"Waiting A", "Waiting B"}
    assert body["total"] == 2


async def test_without_a_visibility_every_lesson_is_listed(admin, lessons) -> None:
    owner = a_user("alice")
    await lessons.save(a_lesson(owner, "Private", LessonVisibility.PRIVATE))
    await lessons.save(a_lesson(owner, "Public", LessonVisibility.PUBLIC))

    response = client_as(admin, lessons=lessons).get("/api/v1/admin/lessons")

    assert response.json()["total"] == 2


def test_an_unknown_visibility_is_422(admin, lessons) -> None:
    response = client_as(admin, lessons=lessons).get("/api/v1/admin/lessons?visibility=secret")

    assert response.status_code == 422


async def test_approving_makes_a_pending_lesson_public(admin, lessons) -> None:
    lesson = await lessons.save(
        a_lesson(a_user("alice"), visibility=LessonVisibility.PENDING_REVIEW)
    )

    response = client_as(admin, lessons=lessons).post(f"/api/v1/admin/lessons/{lesson.id}/approve")

    assert response.status_code == 200
    assert response.json()["visibility"] == "public"
    assert (await lessons.find_by_id(lesson.id)).visibility is LessonVisibility.PUBLIC


@pytest.mark.parametrize("visibility", [LessonVisibility.PRIVATE, LessonVisibility.PUBLIC])
async def test_only_a_pending_lesson_can_be_approved(admin, lessons, visibility) -> None:
    """Approving must not publish a lesson its owner never offered for review."""
    lesson = await lessons.save(a_lesson(a_user("alice"), visibility=visibility))

    response = client_as(admin, lessons=lessons).post(f"/api/v1/admin/lessons/{lesson.id}/approve")

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_LESSON"
    assert (await lessons.find_by_id(lesson.id)).visibility is visibility


def test_approving_an_unknown_lesson_is_404(admin, lessons) -> None:
    response = client_as(admin, lessons=lessons).post(
        f"/api/v1/admin/lessons/{uuid.uuid4()}/approve"
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "LESSON_NOT_FOUND"


# --- 7.3 jobs ----------------------------------------------------------------


async def test_only_unfinished_jobs_are_listed_and_the_idle_one_is_stalled(admin, jobs) -> None:
    owner = a_user("alice")
    fresh = await jobs.save(a_job(owner))
    idle = await jobs.save(a_job(owner, idle_for=timedelta(hours=2)))
    await jobs.save(a_job(owner, idle_for=timedelta(hours=2), finished=True))

    response = client_as(admin, jobs=jobs).get("/api/v1/admin/jobs")

    assert response.status_code == 200
    body = response.json()
    assert [(item["job_id"], item["is_stalled"]) for item in body["items"]] == [
        (str(idle.id), True),
        (str(fresh.id), False),
    ], "least recently updated first"
    assert body["total"] == 2


async def test_stalled_only_filters_before_counting(admin, jobs) -> None:
    """`total` must count what the pages hold, or Next leads to empty pages."""
    owner = a_user("alice")
    await jobs.save(a_job(owner))
    idle = await jobs.save(a_job(owner, idle_for=timedelta(hours=2)))

    response = client_as(admin, jobs=jobs).get("/api/v1/admin/jobs?stalled=true")

    body = response.json()
    assert [item["job_id"] for item in body["items"]] == [str(idle.id)]
    assert body["total"] == 1


async def test_the_stalled_threshold_comes_from_settings(admin, jobs, monkeypatch) -> None:
    monkeypatch.setenv("JOB_STALLED_AFTER_SECONDS", "60")
    await jobs.save(a_job(a_user("alice"), idle_for=timedelta(minutes=5)))

    response = client_as(admin, jobs=jobs).get("/api/v1/admin/jobs")

    assert response.json()["items"][0]["is_stalled"] is True


async def test_a_job_row_carries_the_fields_the_monitor_reads(admin, jobs) -> None:
    await jobs.save(a_job(a_user("alice")))

    response = client_as(admin, jobs=jobs).get("/api/v1/admin/jobs")

    assert set(response.json()["items"][0]) == {
        "job_id",
        "lesson_id",
        "status",
        "attempt",
        "max_attempts",
        "version",
        "error",
        "error_kind",
        "cancel_requested",
        "created_at",
        "updated_at",
        "lesson_title",
        "owner_email",
        "is_stalled",
    }


# --- review findings on PR 56 -------------------------------------------------


class LockSpyLessons(InMemoryLessonRepository):
    """Records how the lesson was loaded."""

    def __init__(self) -> None:
        super().__init__()
        self.locked: list[uuid.UUID] = []

    async def lock(self, lesson_id: uuid.UUID) -> Lesson | None:
        self.locked.append(lesson_id)
        return await super().lock(lesson_id)


async def test_approving_loads_the_lesson_under_a_lock(admin) -> None:
    """The check and the write must be one step: without the lock an owner who
    takes the lesson back to private in between is published anyway."""
    lessons = LockSpyLessons()
    lesson = await lessons.save(
        a_lesson(a_user("alice"), visibility=LessonVisibility.PENDING_REVIEW)
    )

    client_as(admin, lessons=lessons).post(f"/api/v1/admin/lessons/{lesson.id}/approve")

    assert lessons.locked == [lesson.id]


class ActorAlreadyDemoted(InMemoryUserRepository):
    """Stands in for the second of two admins acting on each other at once: by
    the time it holds the lock, the first has demoted it."""

    def __init__(self, users: list[User], actor_id: uuid.UUID) -> None:
        super().__init__(users)
        self._actor_id = actor_id

    async def lock_active_admins(self) -> list[uuid.UUID]:
        return [i for i in await super().lock_active_admins() if i != self._actor_id]


@pytest.mark.parametrize("body", [{"role": "user"}, {"is_active": False}])
async def test_two_admins_acting_on_each_other_cannot_leave_none(admin, body) -> None:
    other = a_user("other", Role.ADMIN, minutes=1)
    users = ActorAlreadyDemoted([admin, other], actor_id=admin.id)

    response = client_as(admin, users).patch(f"/api/v1/admin/users/{other.id}", json=body)

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "FORBIDDEN"
    stored = await users.find_by_id(other.id)
    assert (stored.role, stored.is_active) == (Role.ADMIN, True)


async def test_an_admin_can_still_demote_another_admin(admin, users) -> None:
    other = await users.save(a_user("other", Role.ADMIN, minutes=1))

    response = client_as(admin, users).patch(
        f"/api/v1/admin/users/{other.id}", json={"role": "user"}
    )

    assert response.status_code == 200
    assert response.json()["role"] == "user"


class LockCountingUsers(InMemoryUserRepository):
    def __init__(self, users: list[User]) -> None:
        super().__init__(users)
        self.locks = 0

    async def lock_active_admins(self) -> list[uuid.UUID]:
        self.locks += 1
        return await super().lock_active_admins()


async def test_changes_that_remove_no_admin_take_no_lock(admin) -> None:
    """Locking every admin row for an ordinary unlock would be needless."""
    target = a_user("target", minutes=1)
    users = LockCountingUsers([admin, target])

    client_as(admin, users).patch(f"/api/v1/admin/users/{target.id}", json={"is_active": False})

    assert users.locks == 0


class OneUnreadableRow(InMemoryJobRepository):
    """Stands in for the SQL adapter meeting a corrupt row on the page."""

    BAD_ID = uuid.uuid4()

    async def find_active(self, limit, offset, updated_before=None) -> JobOverviewPage:
        page = await super().find_active(limit, offset, updated_before)
        return JobOverviewPage(
            items=page.items,
            total=page.total + 1,
            limit=page.limit,
            offset=page.offset,
            unreadable_job_ids=(self.BAD_ID,),
        )


async def test_a_corrupt_job_row_is_reported_instead_of_failing_the_monitor(admin) -> None:
    jobs = OneUnreadableRow()
    good = await jobs.save(a_job(a_user("alice")))

    response = client_as(admin, jobs=jobs).get("/api/v1/admin/jobs")

    assert response.status_code == 200
    body = response.json()
    assert [item["job_id"] for item in body["items"]] == [str(good.id)]
    assert body["unreadable_job_ids"] == [str(OneUnreadableRow.BAD_ID)]
    assert body["total"] == 2, "the corrupt row is still counted"


async def test_a_clean_page_reports_no_unreadable_jobs(admin, jobs) -> None:
    await jobs.save(a_job(a_user("alice")))

    response = client_as(admin, jobs=jobs).get("/api/v1/admin/jobs")

    assert response.json()["unreadable_job_ids"] == []
