"""Lesson library API (task 6.1-6.4).

The ownership tests matter most. The rule is that a lesson the caller may not
see returns **404, not 403**: a 403 would confirm the id exists.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_audit_log, get_current_user
from app.api.dependencies.jobs import get_unit_of_work
from app.api.dependencies.transcription import get_lesson_repository
from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.entities.user import User
from app.domain.repositories.lesson_repository import LessonQuery
from app.domain.value_objects.audit_action import AuditAction
from app.domain.value_objects.email import Email
from app.domain.value_objects.lesson_level import LessonLevel
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.domain.value_objects.password_hash import PasswordHash
from app.domain.value_objects.role import Role
from app.infrastructure.memory.in_memory_audit_log import InMemoryAuditLog
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.memory.in_memory_unit_of_work import InMemoryUnitOfWork
from app.main import create_app

OWNER_ID = uuid.uuid4()
STRANGER_ID = uuid.uuid4()
ADMIN_ID = uuid.uuid4()

HASH = PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$" + "x" * 60)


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
    title: str = "Weather report",
    visibility: LessonVisibility = LessonVisibility.PRIVATE,
    level: LessonLevel | None = None,
    tags: list[str] | None = None,
    ready: bool = False,
) -> Lesson:
    lesson = Lesson.create(
        owner_id=owner_id,
        title=title,
        source_type="local_file",
        media_path="storage/media/a.wav",
        language="en",
    )
    lesson.visibility = visibility
    lesson.level = level
    lesson.tags = tags or []
    if ready:
        lesson.attach_sentences(
            [Sentence(index=0, text="hello", start_seconds=0.0, end_seconds=2.0)],
            duration_seconds=2.0,
        )
        lesson.visibility = visibility
    return lesson


@pytest.fixture
def repository() -> InMemoryLessonRepository:
    return InMemoryLessonRepository()


def client_for(
    repository: InMemoryLessonRepository,
    user_id: uuid.UUID = OWNER_ID,
    role: Role = Role.USER,
) -> TestClient:
    app = create_app()
    audit = InMemoryAuditLog()
    app.dependency_overrides[get_lesson_repository] = lambda: repository
    app.dependency_overrides[get_unit_of_work] = InMemoryUnitOfWork
    app.dependency_overrides[get_current_user] = lambda: a_user(user_id, role)
    app.dependency_overrides[get_audit_log] = lambda: audit
    app.state.audit_log = audit
    return TestClient(app)


# --- 6.4 ownership: the part that must not be wrong ------------------------


async def test_a_strangers_private_lesson_is_404_not_403(repository) -> None:
    lesson = await repository.save(a_lesson())

    response = client_for(repository, STRANGER_ID).get(f"/api/v1/lessons/{lesson.id}")

    assert response.status_code == 404, "403 would confirm the id exists"
    assert response.json()["detail"]["code"] == "LESSON_NOT_FOUND"


async def test_a_strangers_public_lesson_is_readable(repository) -> None:
    lesson = await repository.save(a_lesson(visibility=LessonVisibility.PUBLIC, ready=True))

    response = client_for(repository, STRANGER_ID).get(f"/api/v1/lessons/{lesson.id}")

    assert response.status_code == 200


async def test_a_pending_review_lesson_is_not_readable_by_a_stranger(repository) -> None:
    """Waiting for review is not the same as approved."""
    lesson = await repository.save(a_lesson(visibility=LessonVisibility.PENDING_REVIEW, ready=True))

    response = client_for(repository, STRANGER_ID).get(f"/api/v1/lessons/{lesson.id}")

    assert response.status_code == 404


async def test_only_the_owner_can_rename(repository) -> None:
    lesson = await repository.save(a_lesson(visibility=LessonVisibility.PUBLIC, ready=True))

    response = client_for(repository, STRANGER_ID).patch(
        f"/api/v1/lessons/{lesson.id}", json={"title": "Hijacked"}
    )

    assert response.status_code == 403
    assert (await repository.find_by_id(lesson.id)).title == "Weather report"


async def test_only_the_owner_can_delete(repository) -> None:
    lesson = await repository.save(a_lesson(visibility=LessonVisibility.PUBLIC, ready=True))

    response = client_for(repository, STRANGER_ID).delete(f"/api/v1/lessons/{lesson.id}")

    assert response.status_code == 403
    assert await repository.find_by_id(lesson.id) is not None


async def test_successful_lesson_delete_is_audited_once(repository) -> None:
    lesson = await repository.save(a_lesson())
    client = client_for(repository)

    response = client.delete(f"/api/v1/lessons/{lesson.id}")

    assert response.status_code == 204
    [entry] = client.app.state.audit_log.entries
    assert entry.action is AuditAction.LESSON_DELETED
    assert entry.target_id == lesson.id
    assert entry.target_label == lesson.title


async def test_an_admin_can_read_any_lesson(repository) -> None:
    lesson = await repository.save(a_lesson())

    response = client_for(repository, ADMIN_ID, Role.ADMIN).get(f"/api/v1/lessons/{lesson.id}")

    assert response.status_code == 200


async def test_the_owner_id_in_the_body_is_ignored(repository) -> None:
    """`owner_id` comes from the token. Week 4 had exactly this bug."""
    response = client_for(repository).post(
        "/api/v1/lessons",
        json={
            "title": "Mine",
            "source_type": "youtube",
            "media_path": "https://youtu.be/abc",
            "owner_id": str(STRANGER_ID),
        },
    )

    assert response.status_code == 201
    assert response.json()["owner_id"] == str(OWNER_ID)


# --- issue #49: where the media may come from -------------------------------


@pytest.mark.parametrize(
    "url",
    [
        pytest.param("http://169.254.169.254/", id="cloud-metadata"),
        pytest.param("http://169.254.169.254/latest/meta-data/", id="cloud-metadata-path"),
        pytest.param("http://127.0.0.1:8000/api/v1/health", id="loopback"),
        pytest.param("http://localhost/", id="localhost"),
        pytest.param("http://LOCALHOST./", id="localhost-case-and-dot"),
        pytest.param("http://10.0.0.5/a.mp3", id="private-10"),
        pytest.param("http://172.16.0.1/a.mp3", id="private-172"),
        pytest.param("http://192.168.1.1/a.mp3", id="private-192"),
        pytest.param("http://100.64.0.1/a.mp3", id="cgnat"),
        pytest.param("http://0.0.0.0/", id="unspecified"),
        pytest.param("http://[::1]/", id="ipv6-loopback"),
        pytest.param("http://[fd00::1]/", id="ipv6-unique-local"),
        pytest.param("http://[fe80::1]/", id="ipv6-link-local"),
        pytest.param("http://[::ffff:169.254.169.254]/", id="ipv4-mapped"),
        pytest.param("http://[64:ff9b::a9fe:a9fe]/", id="nat64"),
        pytest.param("http://2130706433/", id="decimal-ip"),
        pytest.param("http://0x7f000001/", id="hex-ip"),
        pytest.param("http://127.1/", id="short-ip"),
        pytest.param("http://redis:6379/", id="compose-service-name"),
        pytest.param("http://db.internal/", id="internal-suffix"),
        pytest.param("http://printer.local/", id="mdns"),
        pytest.param("http://youtube.com@169.254.169.254/", id="userinfo"),
        pytest.param("file:///etc/passwd", id="file-scheme"),
        pytest.param("gopher://example.com/", id="gopher-scheme"),
        pytest.param("ftp://example.com/a.mp3", id="ftp-scheme"),
        pytest.param("//example.com/a.mp3", id="no-scheme"),
        pytest.param("youtu.be/abc", id="not-a-url"),
        pytest.param("http://", id="no-host"),
        pytest.param("http://example.com:99999/", id="bad-port"),
        pytest.param("http://exa mple.com/", id="space"),
        pytest.param("http://example.com\\@127.0.0.1/", id="backslash"),
        pytest.param("", id="empty"),
    ],
)
@pytest.mark.parametrize("source_type", ["youtube", "podcast"])
async def test_an_internal_or_malformed_url_is_refused(
    repository, source_type: str, url: str
) -> None:
    response = client_for(repository).post(
        "/api/v1/lessons",
        json={"title": "Probe", "source_type": source_type, "media_path": url},
    )

    assert response.status_code == 422, response.text
    assert (await repository.search(LessonQuery(owner_id=OWNER_ID))).total == 0


@pytest.mark.parametrize(
    "url",
    [
        "https://youtu.be/dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10s",
        "http://feeds.example.com:8080/podcast/ep1.mp3",
        "https://8.8.8.8/a.mp3",
        "https://[2606:4700:4700::1111]/a.mp3",
    ],
)
async def test_a_public_url_is_accepted(repository, url: str) -> None:
    response = client_for(repository).post(
        "/api/v1/lessons",
        json={"title": "Talk", "source_type": "youtube", "media_path": url},
    )

    assert response.status_code == 201, response.text
    assert response.json()["media_path"] == url


@pytest.mark.parametrize(
    "media_path",
    [
        pytest.param("a.wav", id="bare-name"),
        pytest.param(f"{STRANGER_ID}/talk.mp3", id="another-user's-file"),
        pytest.param(f"{OWNER_ID}/talk.mp3", id="even-the-caller's-own-folder"),
        pytest.param("../../etc/passwd", id="traversal"),
    ],
)
async def test_a_client_cannot_name_a_local_file(repository, media_path: str) -> None:
    """The server issues `media_path` on upload; the body may not carry one."""
    response = client_for(repository).post(
        "/api/v1/lessons",
        json={"title": "Mine now", "source_type": "local_file", "media_path": media_path},
    )

    assert response.status_code == 422, response.text
    messages = " ".join(item["message"] for item in response.json()["detail"]["fields"])
    assert "POST /lessons/upload" in messages
    assert (await repository.search(LessonQuery(owner_id=OWNER_ID))).total == 0


def test_every_route_needs_a_token() -> None:
    app = create_app()
    unauthenticated = TestClient(app)

    for method, path in [
        ("get", "/api/v1/lessons"),
        ("get", "/api/v1/lessons/public"),
        ("post", "/api/v1/lessons"),
        ("get", f"/api/v1/lessons/{uuid.uuid4()}"),
        ("delete", f"/api/v1/lessons/{uuid.uuid4()}"),
    ]:
        response = unauthenticated.request(method.upper(), path, json={})
        assert response.status_code == 401, f"{method.upper()} {path} is open"


# --- 6.3 paging, search, filters ------------------------------------------


async def test_the_listing_only_shows_the_callers_lessons(repository) -> None:
    await repository.save(a_lesson(OWNER_ID, "Mine"))
    await repository.save(a_lesson(STRANGER_ID, "Theirs"))

    body = client_for(repository).get("/api/v1/lessons").json()

    assert body["total"] == 1
    assert body["items"][0]["title"] == "Mine"


async def test_the_listing_includes_the_callers_private_lessons(repository) -> None:
    await repository.save(a_lesson(OWNER_ID, "Private one"))

    assert client_for(repository).get("/api/v1/lessons").json()["total"] == 1


async def test_public_listing_hides_pending_review(repository) -> None:
    await repository.save(a_lesson(STRANGER_ID, "Approved", LessonVisibility.PUBLIC, ready=True))
    await repository.save(
        a_lesson(STRANGER_ID, "Waiting", LessonVisibility.PENDING_REVIEW, ready=True)
    )

    body = client_for(repository).get("/api/v1/lessons/public").json()

    assert body["total"] == 1
    assert body["items"][0]["title"] == "Approved"


async def test_paging_reports_the_total_before_the_window(repository) -> None:
    for index in range(5):
        await repository.save(a_lesson(OWNER_ID, f"Lesson {index}"))

    body = client_for(repository).get("/api/v1/lessons?limit=2&offset=1").json()

    assert body["total"] == 5, "total must count every match, not the page"
    assert len(body["items"]) == 2
    assert body["limit"] == 2
    assert body["offset"] == 1


async def test_a_huge_limit_is_rejected(repository) -> None:
    """Without a cap, `?limit=100000` is a one-line denial of service."""
    response = client_for(repository).get("/api/v1/lessons?limit=100000")

    assert response.status_code == 422


async def test_search_matches_the_title_case_insensitively(repository) -> None:
    await repository.save(a_lesson(OWNER_ID, "Weather report"))
    await repository.save(a_lesson(OWNER_ID, "Sports news"))

    body = client_for(repository).get("/api/v1/lessons?q=WEATHER").json()

    assert body["total"] == 1


async def test_filter_by_level(repository) -> None:
    await repository.save(a_lesson(OWNER_ID, "Easy one", level=LessonLevel.A1))
    await repository.save(a_lesson(OWNER_ID, "Hard one", level=LessonLevel.C1))

    body = client_for(repository).get("/api/v1/lessons?level=C1").json()

    assert body["total"] == 1
    assert body["items"][0]["title"] == "Hard one"


async def test_several_tags_narrow_the_result(repository) -> None:
    await repository.save(a_lesson(OWNER_ID, "Both", tags=["news", "bbc"]))
    await repository.save(a_lesson(OWNER_ID, "One", tags=["news"]))

    body = client_for(repository).get("/api/v1/lessons?tags=news,bbc").json()

    assert body["total"] == 1
    assert body["items"][0]["title"] == "Both"


# --- 6.1 fields and 6.2 visibility ----------------------------------------


async def test_the_listing_carries_a_count_not_the_sentences(repository) -> None:
    await repository.save(a_lesson(OWNER_ID, ready=True))

    item = client_for(repository).get("/api/v1/lessons").json()["items"][0]

    assert item["sentence_count"] == 1
    assert "sentences" not in item, "a page of 20 lessons would carry 3000 sentences"


async def test_the_detail_carries_the_sentences(repository) -> None:
    lesson = await repository.save(a_lesson(ready=True))

    body = client_for(repository).get(f"/api/v1/lessons/{lesson.id}").json()

    assert [s["index"] for s in body["sentences"]] == [0]
    assert "id" not in body["sentences"][0], "a sentence is keyed on (lesson_id, index)"


async def test_renaming_and_retagging(repository) -> None:
    lesson = await repository.save(a_lesson(tags=["old"]))

    body = (
        client_for(repository)
        .patch(
            f"/api/v1/lessons/{lesson.id}",
            json={"title": "Renamed", "tags": ["  news  ", "news", "bbc"]},
        )
        .json()
    )

    assert body["title"] == "Renamed"
    assert body["tags"] == ["news", "bbc"], "tags are trimmed and de-duplicated"


async def test_a_field_left_out_of_the_patch_is_untouched(repository) -> None:
    lesson = await repository.save(a_lesson(level=LessonLevel.B1, tags=["news"]))

    body = (
        client_for(repository)
        .patch(f"/api/v1/lessons/{lesson.id}", json={"title": "Renamed"})
        .json()
    )

    assert body["level"] == "B1"
    assert body["tags"] == ["news"]


async def test_a_field_sent_as_null_is_cleared(repository) -> None:
    """`model_fields_set` is what separates this from the test above."""
    lesson = await repository.save(a_lesson(level=LessonLevel.B1))

    body = client_for(repository).patch(f"/api/v1/lessons/{lesson.id}", json={"level": None}).json()

    assert body["level"] is None


async def test_a_patch_cannot_change_the_media(repository) -> None:
    """`media_path` and `status` belong to the pipeline, not to a PATCH."""
    lesson = await repository.save(a_lesson())

    body = (
        client_for(repository)
        .patch(
            f"/api/v1/lessons/{lesson.id}",
            json={"media_path": "/etc/passwd", "status": "ready"},
        )
        .json()
    )

    assert body["media_path"] == "storage/media/a.wav"
    assert body["status"] == "draft"


async def test_a_user_can_only_ask_for_review_not_publish(repository) -> None:
    lesson = await repository.save(a_lesson(ready=True))

    body = (
        client_for(repository)
        .put(f"/api/v1/lessons/{lesson.id}/visibility", json={"visibility": "pending_review"})
        .json()
    )

    assert body["visibility"] == "pending_review"


async def test_a_user_cannot_publish_directly(repository) -> None:
    lesson = await repository.save(a_lesson(ready=True))

    response = client_for(repository).put(
        f"/api/v1/lessons/{lesson.id}/visibility", json={"visibility": "public"}
    )

    assert response.status_code == 400


async def test_an_admin_can_publish_directly(repository) -> None:
    lesson = await repository.save(a_lesson(ready=True))

    body = (
        client_for(repository, ADMIN_ID, Role.ADMIN)
        .put(f"/api/v1/lessons/{lesson.id}/visibility", json={"visibility": "public"})
        .json()
    )

    assert body["visibility"] == "public"


async def test_a_draft_lesson_cannot_be_shared(repository) -> None:
    """Sharing a lesson with no sentences would show an empty exercise."""
    lesson = await repository.save(a_lesson())

    response = client_for(repository).put(
        f"/api/v1/lessons/{lesson.id}/visibility", json={"visibility": "pending_review"}
    )

    assert response.status_code == 400


async def test_deleting_a_lesson_returns_204(repository) -> None:
    lesson = await repository.save(a_lesson())

    response = client_for(repository).delete(f"/api/v1/lessons/{lesson.id}")

    assert response.status_code == 204
    assert await repository.find_by_id(lesson.id) is None


async def test_a_missing_lesson_is_404(repository) -> None:
    response = client_for(repository).get(f"/api/v1/lessons/{uuid.uuid4()}")

    assert response.status_code == 404


async def test_a_malformed_id_is_422(repository) -> None:
    response = client_for(repository).get("/api/v1/lessons/not-a-uuid")

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "VALIDATION_ERROR"


def test_creating_a_lesson_with_invalid_source_type_returns_422(repository) -> None:
    response = client_for(repository).post(
        "/api/v1/lessons",
        json={
            "title": "Weather report",
            "source_type": "upload",
            "media_path": "storage/media/abc.wav",
            "language": "en",
        },
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "VALIDATION_ERROR"
    assert detail["fields"][0]["field"] == "source_type"
