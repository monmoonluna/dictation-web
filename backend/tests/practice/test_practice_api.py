"""API integration tests for practice endpoints using in-memory fakes."""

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


def test_practice_api_full_flow(practice_client: TestClient) -> None:
    headers = {"X-Debug-User-Id": str(uuid4())}

    strategies_res = practice_client.get("/api/v1/practice/strategies", headers=headers)
    assert strategies_res.status_code == 200
    assert strategies_res.json()["default"] == "word_by_word"
    assert "word_by_word" in strategies_res.json()["strategies"]

    start_res = practice_client.post(
        "/api/v1/practice/sessions",
        headers=headers,
        json={"lesson_id": str(LESSON_A1_ID)},
    )
    assert start_res.status_code == 201
    session_data = start_res.json()
    session_id = session_data["session_id"]
    sentences = session_data["sentences"]
    assert len(sentences) == 3
    assert "text" not in sentences[0]

    s1_id = sentences[0]["id"]
    hint_res = practice_client.get(
        f"/api/v1/practice/sessions/{session_id}/hint",
        headers=headers,
        params={"sentence_id": s1_id, "level": 1},
    )
    assert hint_res.status_code == 200
    assert hint_res.json() == {"level": 1, "text": "8 words", "hints_used": 1}

    attempt_res = practice_client.post(
        f"/api/v1/practice/sessions/{session_id}/attempts",
        headers=headers,
        json={"sentence_id": s1_id, "typed_text": "she sell sea shells by sea shore"},
    )
    assert attempt_res.status_code == 200
    attempt_body = attempt_res.json()
    assert attempt_body["score"] == pytest.approx(0.75)
    assert attempt_body["score_percent"] == 75
    assert attempt_body["hints_used"] == 1
    assert attempt_body["error_summary"] == {"correct": 6, "wrong": 1, "missing": 1, "extra": 0}

    skip_res = practice_client.post(
        f"/api/v1/practice/sessions/{session_id}/skip",
        headers=headers,
        json={"sentence_id": sentences[1]["id"]},
    )
    assert skip_res.status_code == 200
    assert skip_res.json()["score"] == 0.0
    assert skip_res.json()["status"] == "skipped"

    finish_res = practice_client.post(
        f"/api/v1/practice/sessions/{session_id}/finish",
        headers=headers,
    )
    assert finish_res.status_code == 200
    assert finish_res.json()["total_score"] == pytest.approx(0.25)
    assert finish_res.json()["total_score_percent"] == 25

    result_res = practice_client.get(
        f"/api/v1/practice/sessions/{session_id}/result",
        headers=headers,
    )
    assert result_res.status_code == 200
    assert result_res.json()["session_id"] == session_id
