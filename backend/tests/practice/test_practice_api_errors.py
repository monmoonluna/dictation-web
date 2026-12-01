"""API error handling and authorization tests for practice endpoints."""

from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_current_user
from app.api.dependencies.practice import get_lesson_facade, get_practice_facade
from app.application.facades.lesson_facade import LessonFacade
from app.application.facades.practice_facade import PracticeFacade
from app.domain.entities.user import User
from app.domain.value_objects.email import Email
from app.domain.value_objects.password_hash import PasswordHash
from app.infrastructure.practice.sample_sentence_reader import LESSON_A1_ID, SampleSentenceReader
from app.main import create_app
from tests.fakes.in_memory_practice import (
    InMemoryAttemptRepository,
    InMemoryPracticeSessionRepository,
)


@pytest.fixture
def unauth_client() -> Iterator[TestClient]:
    app = create_app()
    yield TestClient(app)


def test_practice_api_missing_or_invalid_token_returns_401(unauth_client: TestClient) -> None:
    res_missing = unauth_client.get("/api/v1/practice/strategies")
    assert res_missing.status_code == 401
    assert res_missing.json()["detail"]["code"] == "INVALID_TOKEN"

    res_bad = unauth_client.get(
        "/api/v1/practice/strategies",
        headers={"Authorization": "Bearer not-a-valid-jwt"},
    )
    assert res_bad.status_code == 401
    assert res_bad.json()["detail"]["code"] == "INVALID_TOKEN"


def test_practice_api_error_codes() -> None:
    app = create_app()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = SampleSentenceReader()
    user_a = User(
        id=uuid4(),
        email=Email("a@example.com"),
        password_hash=PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$dummy"),
    )
    user_b = User(
        id=uuid4(),
        email=Email("b@example.com"),
        password_hash=PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$dummy"),
    )
    active_user = {"user": user_a}

    app.dependency_overrides[get_current_user] = lambda: active_user["user"]
    app.dependency_overrides[get_practice_facade] = lambda: PracticeFacade(
        session_repo, attempt_repo, reader
    )
    app.dependency_overrides[get_lesson_facade] = lambda: LessonFacade(
        session_repo, attempt_repo, reader
    )
    client = TestClient(app)

    try:
        bad_strategy = client.post(
            "/api/v1/practice/sessions",
            json={"lesson_id": str(LESSON_A1_ID), "strategy": "unknown"},
        )
        assert bad_strategy.status_code == 400
        assert bad_strategy.json()["detail"]["code"] == "UNKNOWN_STRATEGY"

        bad_mode = client.post(
            "/api/v1/practice/sessions",
            json={"lesson_id": str(LESSON_A1_ID), "mode": "invalid_mode"},
        )
        assert bad_mode.status_code == 422
        assert bad_mode.json()["detail"]["code"] == "MODE_NOT_SUPPORTED"

        empty_lesson = client.post(
            "/api/v1/practice/sessions",
            json={"lesson_id": str(uuid4())},
        )
        assert empty_lesson.status_code == 409
        assert empty_lesson.json()["detail"]["code"] == "LESSON_EMPTY"

        started = client.post(
            "/api/v1/practice/sessions",
            json={"lesson_id": str(LESSON_A1_ID)},
        ).json()
        session_id = started["session_id"]

        active_user["user"] = user_b
        other_user_res = client.get(f"/api/v1/practice/sessions/{session_id}/result")
        assert other_user_res.status_code == 404
        assert other_user_res.json()["detail"]["code"] == "SESSION_NOT_FOUND"

        active_user["user"] = user_a
        bad_sentence = client.post(
            f"/api/v1/practice/sessions/{session_id}/attempts",
            json={"sentence_index": 999, "typed_text": "hello"},
        )
        assert bad_sentence.status_code == 404
        assert bad_sentence.json()["detail"]["code"] == "SENTENCE_NOT_FOUND"

        client.post(f"/api/v1/practice/sessions/{session_id}/finish")
        finished_again = client.post(f"/api/v1/practice/sessions/{session_id}/finish")
        assert finished_again.status_code == 409
        assert finished_again.json()["detail"]["code"] == "SESSION_FINISHED"
    finally:
        app.dependency_overrides.clear()
