"""API error handling and authorization tests for practice endpoints."""

from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.practice import get_lesson_facade, get_practice_facade
from app.application.facades.lesson_facade import LessonFacade
from app.application.facades.practice_facade import PracticeFacade
from app.infrastructure.practice.sample_sentence_reader import LESSON_A1_ID, SampleSentenceReader
from app.main import create_app
from tests.fakes.in_memory_practice import (
    InMemoryAttemptRepository,
    InMemoryPracticeSessionRepository,
)


@pytest.fixture
def practice_client() -> Iterator[TestClient]:
    app = create_app()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = SampleSentenceReader()

    app.dependency_overrides[get_practice_facade] = lambda: PracticeFacade(
        session_repo, attempt_repo, reader
    )
    app.dependency_overrides[get_lesson_facade] = lambda: LessonFacade(
        session_repo, attempt_repo, reader
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_practice_api_missing_or_invalid_user_returns_401(practice_client: TestClient) -> None:
    res_missing = practice_client.get("/api/v1/practice/strategies")
    assert res_missing.status_code == 401

    res_bad = practice_client.get(
        "/api/v1/practice/strategies",
        headers={"X-Debug-User-Id": "not-a-uuid"},
    )
    assert res_bad.status_code == 401


def test_practice_api_error_codes(practice_client: TestClient) -> None:
    user_a = {"X-Debug-User-Id": str(uuid4())}
    user_b = {"X-Debug-User-Id": str(uuid4())}

    bad_strategy = practice_client.post(
        "/api/v1/practice/sessions",
        headers=user_a,
        json={"lesson_id": str(LESSON_A1_ID), "strategy": "unknown"},
    )
    assert bad_strategy.status_code == 400
    assert bad_strategy.json()["code"] == "UNKNOWN_STRATEGY"

    cloze_res = practice_client.post(
        "/api/v1/practice/sessions",
        headers=user_a,
        json={"lesson_id": str(LESSON_A1_ID), "mode": "cloze"},
    )
    assert cloze_res.status_code == 422
    assert cloze_res.json()["code"] == "MODE_NOT_SUPPORTED"

    empty_lesson = practice_client.post(
        "/api/v1/practice/sessions",
        headers=user_a,
        json={"lesson_id": str(uuid4())},
    )
    assert empty_lesson.status_code == 409
    assert empty_lesson.json()["code"] == "LESSON_EMPTY"

    started = practice_client.post(
        "/api/v1/practice/sessions",
        headers=user_a,
        json={"lesson_id": str(LESSON_A1_ID)},
    ).json()
    session_id = started["session_id"]

    other_user_res = practice_client.get(
        f"/api/v1/practice/sessions/{session_id}/result",
        headers=user_b,
    )
    assert other_user_res.status_code == 404
    assert other_user_res.json()["code"] == "SESSION_NOT_FOUND"

    bad_sentence = practice_client.post(
        f"/api/v1/practice/sessions/{session_id}/attempts",
        headers=user_a,
        json={"sentence_id": str(uuid4()), "typed_text": "hello"},
    )
    assert bad_sentence.status_code == 404
    assert bad_sentence.json()["code"] == "SENTENCE_NOT_FOUND"

    practice_client.post(f"/api/v1/practice/sessions/{session_id}/finish", headers=user_a)
    finished_again = practice_client.post(
        f"/api/v1/practice/sessions/{session_id}/finish",
        headers=user_a,
    )
    assert finished_again.status_code == 409
    assert finished_again.json()["code"] == "SESSION_FINISHED"
