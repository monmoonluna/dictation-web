"""Issue #47: bad input must be a 422 from the schema, not a 500 from Postgres.

A NUL byte cannot be stored in a text column, a string longer than its column
raises, and an integer wider than `integer`/`bigint` raises too. Each row of
the issue's table has a case here. Every request below is turned away before a
repository is touched, so no database is involved.
"""

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_current_user, get_user_repository
from app.api.dependencies.practice import get_lesson_facade, get_practice_facade
from app.api.dependencies.transcription import get_lesson_repository
from app.api.schemas.validation import (
    MAX_BIGINT,
    MAX_INT32,
    MAX_MEDIA_PATH_LENGTH,
    NUL,
)
from app.application.facades.lesson_facade import LessonFacade
from app.application.facades.practice_facade import PracticeFacade
from app.domain.entities.user import User
from app.domain.value_objects.email import Email
from app.domain.value_objects.password_hash import PasswordHash
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.memory.in_memory_user_repository import InMemoryUserRepository
from app.infrastructure.practice.sample_sentence_reader import SampleSentenceReader
from app.main import create_app
from tests.fakes.in_memory_practice import (
    InMemoryAttemptRepository,
    InMemoryPracticeSessionRepository,
)

USER_ID = uuid.uuid4()
LESSON_ID = uuid.uuid4()
SESSION_ID = uuid.uuid4()
HASH = PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$" + "x" * 60)


def a_user() -> User:
    return User(id=USER_ID, email=Email("learner@example.com"), password_hash=HASH)


@pytest.fixture
def client() -> Iterator[TestClient]:
    """One app with every repository and facade faked out."""
    app = create_app()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = SampleSentenceReader()

    app.dependency_overrides[get_current_user] = a_user
    # Lambdas, not the classes: a class handed to `dependency_overrides` has
    # its `__init__` signature read as request fields.
    users = InMemoryUserRepository()
    lessons = InMemoryLessonRepository()
    app.dependency_overrides[get_user_repository] = lambda: users
    app.dependency_overrides[get_lesson_repository] = lambda: lessons
    app.dependency_overrides[get_practice_facade] = lambda: PracticeFacade(
        session_repo, attempt_repo, reader
    )
    app.dependency_overrides[get_lesson_facade] = lambda: LessonFacade(
        session_repo, attempt_repo, reader
    )

    yield TestClient(app)
    app.dependency_overrides.clear()


def a_lesson_body(**overrides) -> dict:
    body = {
        "title": "Weather report",
        "source_type": "local_file",
        "media_path": f"{USER_ID}/fixture.wav",
        "language": "en",
    }
    return {**body, **overrides}


def an_attempt_body(**overrides) -> dict:
    return {"sentence_index": 0, "typed_text": "hello", **overrides}


# --- part A ---------------------------------------------------------------


def test_a_nul_in_full_name_is_rejected_on_register(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "a@b.co", "password": "password123", "full_name": f"Ann{NUL}a"},
    )

    assert response.status_code == 422, response.text


def test_a_nul_in_full_name_is_rejected_on_profile_update(client: TestClient) -> None:
    response = client.patch("/api/v1/users/me", json={"full_name": f"Ann{NUL}a"})

    assert response.status_code == 422, response.text


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(a_lesson_body(title=f"News{NUL}cast"), id="nul-in-title"),
        pytest.param(a_lesson_body(tags=[f"ne{NUL}ws"]), id="nul-in-a-tag"),
        pytest.param(a_lesson_body(media_path=f"a{NUL}.wav"), id="nul-in-media-path"),
        pytest.param(a_lesson_body(language=f"e{NUL}n"), id="nul-in-language"),
        pytest.param(
            a_lesson_body(media_path="x" * (MAX_MEDIA_PATH_LENGTH + 1)),
            id="media-path-past-the-column",
        ),
        pytest.param(a_lesson_body(media_path="x" * 5000), id="media-path-of-5000"),
        pytest.param(a_lesson_body(tags=["x" * 51]), id="tag-past-the-column"),
    ],
)
def test_bad_create_lesson_bodies_are_rejected(client: TestClient, body: dict) -> None:
    response = client.post("/api/v1/lessons", json=body)

    assert response.status_code == 422, response.text


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"title": f"News{NUL}cast"}, id="nul-in-title"),
        pytest.param({"tags": [f"ne{NUL}ws"]}, id="nul-in-a-tag"),
    ],
)
def test_bad_update_lesson_bodies_are_rejected(client: TestClient, body: dict) -> None:
    response = client.patch(f"/api/v1/lessons/{LESSON_ID}", json=body)

    assert response.status_code == 422, response.text


@pytest.mark.parametrize(
    "params",
    [
        pytest.param({"q": f"ne{NUL}ws"}, id="nul-in-q"),
        pytest.param({"tags": f"ne{NUL}ws"}, id="nul-in-tags"),
        pytest.param({"offset": MAX_BIGINT + 1}, id="offset-past-bigint"),
    ],
)
@pytest.mark.parametrize("path", ["/api/v1/lessons", "/api/v1/lessons/public"])
def test_bad_lesson_search_queries_are_rejected(
    client: TestClient, path: str, params: dict
) -> None:
    response = client.get(path, params=params)

    assert response.status_code == 422, response.text


# --- part D ---------------------------------------------------------------


@pytest.mark.parametrize(
    "difficulty",
    [
        pytest.param(f"ea{NUL}sy", id="nul-in-difficulty"),
        pytest.param("x" * 300, id="difficulty-past-the-column"),
    ],
)
def test_bad_difficulty_is_rejected_when_starting_a_session(
    client: TestClient, difficulty: str
) -> None:
    response = client.post(
        "/api/v1/practice/sessions",
        json={"lesson_id": str(LESSON_ID), "difficulty": difficulty},
    )

    assert response.status_code == 422, response.text


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(an_attempt_body(typed_text=f"hel{NUL}lo"), id="nul-in-typed-text"),
        pytest.param(an_attempt_body(sentence_index=MAX_INT32 + 1), id="index-past-int32"),
    ],
)
def test_bad_session_attempts_are_rejected(client: TestClient, body: dict) -> None:
    response = client.post(f"/api/v1/practice/sessions/{SESSION_ID}/attempts", json=body)

    assert response.status_code == 422, response.text


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(an_attempt_body(typed_text=f"hel{NUL}lo"), id="nul-in-typed-text"),
        pytest.param(an_attempt_body(sentence_index=MAX_INT32 + 1), id="index-past-int32"),
        pytest.param(an_attempt_body(difficulty=f"ea{NUL}sy"), id="nul-in-difficulty"),
        pytest.param(an_attempt_body(difficulty="x" * 300), id="difficulty-past-the-column"),
    ],
)
def test_bad_lesson_attempts_are_rejected(client: TestClient, body: dict) -> None:
    response = client.post(f"/api/v1/lessons/{LESSON_ID}/attempts", json=body)

    assert response.status_code == 422, response.text


def test_a_sentence_index_past_int32_is_rejected_when_skipping(client: TestClient) -> None:
    response = client.post(
        f"/api/v1/practice/sessions/{SESSION_ID}/skip",
        json={"sentence_index": MAX_INT32 + 1},
    )

    assert response.status_code == 422, response.text


def test_a_sentence_index_past_int32_is_rejected_when_asking_for_a_hint(
    client: TestClient,
) -> None:
    response = client.get(
        f"/api/v1/practice/sessions/{SESSION_ID}/hint",
        params={"sentence_index": MAX_INT32 + 1, "level": 1},
    )

    assert response.status_code == 422, response.text


def test_an_offset_past_bigint_is_rejected_when_listing_attempts(client: TestClient) -> None:
    response = client.get(
        f"/api/v1/lessons/{LESSON_ID}/attempts",
        params={"offset": MAX_BIGINT + 1},
    )

    assert response.status_code == 422, response.text
