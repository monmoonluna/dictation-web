"""Audit log (task 7.4): what gets written, what does not, and who may read it.

The entries are only worth having if they are complete and honest, so most of
these tests are about the cases where an entry must *not* appear: a refused
request, a request that changed nothing, a wrong password.
"""

import uuid
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import (
    get_audit_log,
    get_authenticate_user,
    get_current_user,
    get_password_hasher,
    get_user_repository,
)
from app.api.dependencies.rate_limit import (
    get_login_address_rate_limit,
    get_login_rate_limit,
)
from app.api.dependencies.transcription import get_lesson_repository
from app.domain.entities.audit_entry import LABEL_MAX_LENGTH, AuditEntry
from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.entities.user import User
from app.domain.exceptions import InvalidCredentialsError
from app.domain.ports.repository import BaseRepository
from app.domain.repositories.audit_log import AuditLog
from app.domain.value_objects.audit_action import AuditAction
from app.domain.value_objects.email import Email
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.domain.value_objects.role import Role
from app.infrastructure.memory.in_memory_audit_log import InMemoryAuditLog
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.memory.in_memory_user_repository import InMemoryUserRepository
from app.infrastructure.security.password_hasher import Argon2PasswordHasher
from app.main import create_app

HASHER = Argon2PasswordHasher()
PASSWORD = "password123"
PASSWORD_HASH = HASHER.hash(PASSWORD)


def a_user(name: str, role: Role = Role.USER) -> User:
    return User(
        id=uuid.uuid4(),
        email=Email(f"{name}@example.com"),
        password_hash=PASSWORD_HASH,
        full_name=name.title(),
        role=role,
    )


def a_lesson(owner: User, visibility: LessonVisibility) -> Lesson:
    lesson = Lesson.create(
        owner_id=owner.id,
        title="Weather report",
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


def an_entry(action: AuditAction = AuditAction.LESSON_APPROVED, minutes: int = 0) -> AuditEntry:
    return AuditEntry(
        id=uuid.uuid4(),
        occurred_at=datetime(2026, 12, 4, tzinfo=UTC) + timedelta(minutes=minutes),
        action=action,
        actor_id=uuid.uuid4(),
        actor_email="admin@example.com",
        target_type=action.value.split(".")[0],
        target_id=uuid.uuid4(),
        target_label=f"entry {minutes}",
    )


@pytest.fixture
def admin() -> User:
    return a_user("admin", Role.ADMIN)


@pytest.fixture
def audit() -> InMemoryAuditLog:
    return InMemoryAuditLog(request_id="req-1")


def client_as(
    caller: User,
    audit: InMemoryAuditLog,
    users: InMemoryUserRepository | None = None,
    lessons: InMemoryLessonRepository | None = None,
) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_user_repository] = lambda: users or InMemoryUserRepository()
    app.dependency_overrides[get_lesson_repository] = lambda: lessons or InMemoryLessonRepository()
    app.dependency_overrides[get_audit_log] = lambda: audit
    app.dependency_overrides[get_password_hasher] = lambda: HASHER
    app.dependency_overrides[get_current_user] = lambda: caller
    return TestClient(app)


# --- the entry and the port --------------------------------------------------


def test_an_entry_cannot_be_changed_once_made() -> None:
    entry = an_entry()

    with pytest.raises(FrozenInstanceError):
        entry.action = AuditAction.USER_ACCESS_CHANGED  # type: ignore[misc]


def test_the_target_type_comes_from_the_action_and_long_labels_are_cut() -> None:
    entry = AuditEntry.of(
        AuditAction.USER_ACCESS_CHANGED,
        actor_id=None,
        actor_email=None,
        target_id=None,
        target_label="x" * 1000,
    )

    assert entry.target_type == "user"
    assert entry.target_label == "x" * LABEL_MAX_LENGTH
    assert entry.occurred_at.tzinfo is not None
    assert entry.details == {}


def test_the_port_offers_no_way_to_edit_or_remove_an_entry() -> None:
    """The reason it is not a BaseRepository: that contract has both."""
    assert not issubclass(AuditLog, BaseRepository)
    assert not {"update", "delete", "save"} & set(dir(AuditLog))


async def test_the_in_memory_log_is_read_newest_first_and_filters_before_counting() -> None:
    log = InMemoryAuditLog()
    for minutes, action in enumerate(
        [AuditAction.LESSON_APPROVED, AuditAction.USER_ACCESS_CHANGED, AuditAction.LESSON_APPROVED]
    ):
        await log.record(an_entry(action, minutes))

    everything = await log.list_page(limit=2, offset=0)
    approvals = await log.list_page(limit=10, offset=0, action=AuditAction.LESSON_APPROVED)

    assert [e.target_label for e in everything.items] == ["entry 2", "entry 1"]
    assert everything.total == 3
    assert [e.target_label for e in approvals.items] == ["entry 2", "entry 0"]
    assert approvals.total == 2


# --- what is written ---------------------------------------------------------


def test_locking_an_account_is_recorded_with_who_whom_and_the_old_value(admin, audit) -> None:
    target = a_user("someone")
    users = InMemoryUserRepository([admin, target])

    response = client_as(admin, audit, users=users).patch(
        f"/api/v1/admin/users/{target.id}", json={"is_active": False}
    )

    assert response.status_code == 200
    [entry] = audit.entries
    assert entry.action is AuditAction.USER_ACCESS_CHANGED
    assert (entry.actor_id, entry.actor_email) == (admin.id, "admin@example.com")
    assert (entry.target_type, entry.target_id) == ("user", target.id)
    assert entry.target_label == "someone@example.com"
    assert entry.details == {"is_active": {"from": True, "to": False}}
    assert entry.request_id == "req-1"


def test_a_role_change_and_a_lock_in_one_request_make_one_entry(admin, audit) -> None:
    target = a_user("someone")
    users = InMemoryUserRepository([admin, target])

    client_as(admin, audit, users=users).patch(
        f"/api/v1/admin/users/{target.id}", json={"is_active": False, "role": "admin"}
    )

    [entry] = audit.entries
    assert entry.details == {
        "is_active": {"from": True, "to": False},
        "role": {"from": "user", "to": "admin"},
    }


def test_a_request_that_changes_nothing_writes_nothing(admin, audit) -> None:
    target = a_user("someone")
    users = InMemoryUserRepository([admin, target])

    response = client_as(admin, audit, users=users).patch(
        f"/api/v1/admin/users/{target.id}", json={"is_active": True, "role": "user"}
    )

    assert response.status_code == 200
    assert audit.entries == []


def test_a_refused_change_writes_nothing(admin, audit) -> None:
    users = InMemoryUserRepository([admin])

    response = client_as(admin, audit, users=users).patch(
        f"/api/v1/admin/users/{admin.id}", json={"is_active": False}
    )

    assert response.status_code == 403
    assert audit.entries == []


async def test_approving_a_lesson_is_recorded_with_its_title_and_owner(admin, audit) -> None:
    owner = a_user("owner")
    lessons = InMemoryLessonRepository()
    lesson = await lessons.save(a_lesson(owner, LessonVisibility.PENDING_REVIEW))

    response = client_as(admin, audit, lessons=lessons).post(
        f"/api/v1/admin/lessons/{lesson.id}/approve"
    )

    assert response.status_code == 200
    [entry] = audit.entries
    assert entry.action is AuditAction.LESSON_APPROVED
    assert entry.actor_id == admin.id
    assert (entry.target_type, entry.target_id, entry.target_label) == (
        "lesson",
        lesson.id,
        "Weather report",
    )
    assert entry.details == {"owner_id": str(owner.id)}


async def test_a_refused_approval_writes_nothing(admin, audit) -> None:
    lessons = InMemoryLessonRepository()
    lesson = await lessons.save(a_lesson(a_user("owner"), LessonVisibility.PRIVATE))

    response = client_as(admin, audit, lessons=lessons).post(
        f"/api/v1/admin/lessons/{lesson.id}/approve"
    )

    assert response.status_code == 400
    assert audit.entries == []


def test_a_password_change_is_recorded_without_any_password(audit) -> None:
    user = a_user("learner")
    users = InMemoryUserRepository([user])

    response = client_as(user, audit, users=users).post(
        "/api/v1/users/me/password",
        json={"current_password": PASSWORD, "new_password": "brand-new-pass"},
    )

    assert response.status_code < 300, response.text
    [entry] = audit.entries
    assert entry.action is AuditAction.USER_PASSWORD_CHANGED
    assert entry.actor_id == entry.target_id == user.id
    assert entry.details == {}
    assert "brand-new-pass" not in repr(entry)
    assert PASSWORD not in repr(entry)
    assert "argon2" not in repr(entry)


async def test_a_successful_lesson_deletion_is_recorded(admin, audit) -> None:
    lessons = InMemoryLessonRepository()
    lesson = await lessons.save(a_lesson(admin, LessonVisibility.PRIVATE))
    client = client_as(admin, audit, lessons=lessons)

    response = client.delete(f"/api/v1/lessons/{lesson.id}")

    assert response.status_code == 204
    assert await lessons.find_by_id(lesson.id) is None
    [entry] = audit.entries
    assert entry.action is AuditAction.LESSON_DELETED
    assert (entry.actor_id, entry.actor_email) == (admin.id, "admin@example.com")
    assert (entry.target_type, entry.target_id, entry.target_label) == (
        "lesson",
        lesson.id,
        "Weather report",
    )
    assert entry.details == {"owner_id": str(admin.id)}
    assert client.delete(f"/api/v1/lessons/{lesson.id}").status_code == 404
    assert len(audit.entries) == 1


async def test_a_failed_login_is_recorded_without_credentials(audit) -> None:
    class RefusedLogin:
        async def execute(self, email: str, password: str) -> None:
            raise InvalidCredentialsError("Incorrect email or password")

    class AllowLogin:
        async def check(self, subject: str) -> None:
            return None

    app = create_app()
    app.dependency_overrides[get_audit_log] = lambda: audit
    app.dependency_overrides[get_authenticate_user] = lambda: RefusedLogin()
    app.dependency_overrides[get_login_rate_limit] = lambda: AllowLogin()
    app.dependency_overrides[get_login_address_rate_limit] = lambda: AllowLogin()
    response = TestClient(app).post(
        "/api/v1/auth/login",
        json={"email": "Learner@example.com", "password": "do-not-log-this"},
    )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "INVALID_CREDENTIALS"
    [entry] = audit.entries
    assert entry.action is AuditAction.AUTH_LOGIN_FAILED
    assert entry.actor_id is None
    assert entry.target_label == "learner@example.com"
    assert "do-not-log-this" not in repr(entry)


def test_a_wrong_current_password_writes_nothing(audit) -> None:
    user = a_user("learner")
    users = InMemoryUserRepository([user])

    response = client_as(user, audit, users=users).post(
        "/api/v1/users/me/password",
        json={"current_password": "not-the-password", "new_password": "brand-new-pass"},
    )

    assert response.status_code == 401
    assert audit.entries == []


# --- reading it --------------------------------------------------------------


async def test_an_admin_reads_the_log_newest_first(admin, audit) -> None:
    for minutes in range(3):
        await audit.record(an_entry(minutes=minutes))

    body = client_as(admin, audit).get("/api/v1/admin/audit-logs?limit=2").json()

    assert [item["target_label"] for item in body["items"]] == ["entry 2", "entry 1"]
    assert (body["total"], body["limit"], body["offset"]) == (3, 2, 0)
    assert set(body["items"][0]) == {
        "id",
        "occurred_at",
        "action",
        "actor_id",
        "actor_email",
        "target_type",
        "target_id",
        "target_label",
        "details",
        "request_id",
    }


async def test_the_log_can_be_narrowed_to_one_action(admin, audit) -> None:
    await audit.record(an_entry(AuditAction.LESSON_APPROVED, 0))
    await audit.record(an_entry(AuditAction.USER_PASSWORD_CHANGED, 1))

    body = client_as(admin, audit).get("/api/v1/admin/audit-logs?action=lesson.approved").json()

    assert [item["action"] for item in body["items"]] == ["lesson.approved"]
    assert body["total"] == 1


@pytest.mark.parametrize("query", ["action=lesson.deleted_everything", "limit=0", "limit=101"])
def test_a_bad_query_is_422(admin, audit, query: str) -> None:
    response = client_as(admin, audit).get(f"/api/v1/admin/audit-logs?{query}")

    assert response.status_code == 422


def test_a_plain_user_cannot_read_the_log(audit) -> None:
    app = create_app()
    app.dependency_overrides[get_audit_log] = lambda: audit
    app.dependency_overrides[get_current_user] = lambda: a_user("someone")

    response = TestClient(app).get("/api/v1/admin/audit-logs")

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "FORBIDDEN"


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_the_log_has_no_route_that_writes(admin, audit, method: str) -> None:
    response = client_as(admin, audit).request(method, "/api/v1/admin/audit-logs")

    assert response.status_code == 405
