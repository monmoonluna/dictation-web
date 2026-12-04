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

        # Mismatched lesson_id in path vs session_id in body -> 400 LESSON_SESSION_MISMATCH
        mismatch = client.post(
            f"/api/v1/lessons/{uuid4()}/attempts",
            json={
                "sentence_index": 0,
                "typed_text": "hello",
                "session_id": session_id,
            },
        )
        assert mismatch.status_code == 400
        assert mismatch.json()["detail"]["code"] == "LESSON_SESSION_MISMATCH"

        # Over-long input is rejected at the HTTP edge with 422 VALIDATION_ERROR
        long_res = client.post(
            f"/api/v1/lessons/{LESSON_A1_ID}/attempts",
            json={
                "sentence_index": 0,
                "typed_text": "a" * 2500,
                "strategy": "levenshtein",
            },
        )
        assert long_res.status_code == 422
        assert long_res.json()["detail"]["code"] == "VALIDATION_ERROR"
    finally:
        app.dependency_overrides.clear()


def test_practice_api_lesson_authorization_and_empty_history() -> None:
    from app.domain.value_objects.reference_sentence import ReferenceSentence
    from tests.fakes.in_memory_practice import InMemorySentenceReader

    app = create_app()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    user_a = User(
        id=uuid4(),
        email=Email("owner@example.com"),
        password_hash=PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$dummy"),
    )
    user_b = User(
        id=uuid4(),
        email=Email("stranger@example.com"),
        password_hash=PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$dummy"),
    )
    private_lesson = uuid4()
    transcribing_lesson = uuid4()
    reader = InMemorySentenceReader(
        sentences=[
            ReferenceSentence(
                lesson_id=private_lesson,
                index=0,
                text="Secret sentence.",
                start_seconds=0.0,
                end_seconds=2.0,
            )
        ],
        lesson_owners={private_lesson: user_a.id, transcribing_lesson: user_a.id},
        known_lessons={private_lesson, transcribing_lesson},
    )
    active_user = {"user": user_b}
    app.dependency_overrides[get_current_user] = lambda: active_user["user"]
    app.dependency_overrides[get_practice_facade] = lambda: PracticeFacade(
        session_repo, attempt_repo, reader
    )
    app.dependency_overrides[get_lesson_facade] = lambda: LessonFacade(
        session_repo, attempt_repo, reader
    )
    client = TestClient(app)

    try:
        # Stranger cannot start a session or submit/list attempts on a private lesson -> 404
        res_start = client.post(
            "/api/v1/practice/sessions",
            json={"lesson_id": str(private_lesson)},
        )
        assert res_start.status_code == 404
        assert res_start.json()["detail"]["code"] == "LESSON_NOT_FOUND"

        res_hist = client.get(f"/api/v1/lessons/{private_lesson}/attempts")
        assert res_hist.status_code == 404
        assert res_hist.json()["detail"]["code"] == "LESSON_NOT_FOUND"

        # Owner viewing history of a transcribing lesson (0 sentences) gets 200 []
        active_user["user"] = user_a
        empty_hist = client.get(f"/api/v1/lessons/{transcribing_lesson}/attempts")
        assert empty_hist.status_code == 200
        assert empty_hist.json()["attempts"] == []
    finally:
        app.dependency_overrides.clear()
