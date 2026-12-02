"""API integration tests for practice endpoints using in-memory fakes."""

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
def practice_client() -> Iterator[TestClient]:
    app = create_app()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = SampleSentenceReader()
    user = User(
        id=uuid4(),
        email=Email("learner@example.com"),
        password_hash=PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$dummy"),
    )

    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_practice_facade] = lambda: PracticeFacade(
        session_repo, attempt_repo, reader
    )
    app.dependency_overrides[get_lesson_facade] = lambda: LessonFacade(
        session_repo, attempt_repo, reader
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_practice_api_full_flow(practice_client: TestClient) -> None:
    strategies_res = practice_client.get("/api/v1/practice/strategies")
    assert strategies_res.status_code == 200
    assert strategies_res.json()["default"] == "word_by_word"
    assert "word_by_word" in strategies_res.json()["strategies"]

    start_res = practice_client.post(
        "/api/v1/practice/sessions",
        json={"lesson_id": str(LESSON_A1_ID)},
    )
    assert start_res.status_code == 201
    session_data = start_res.json()
    session_id = session_data["session_id"]
    sentences = session_data["sentences"]
    assert len(sentences) == 3
    assert "text" not in sentences[0]
    assert "id" not in sentences[0]
    assert sentences[0]["index"] == 0
    assert sentences[0]["cloze_indexes"] == []

    hint_res = practice_client.get(
        f"/api/v1/practice/sessions/{session_id}/hint",
        params={"sentence_index": 0, "level": 1},
    )
    assert hint_res.status_code == 200
    assert hint_res.json() == {"level": 1, "text": "8 words", "hints_used": 1}

    attempt_res = practice_client.post(
        f"/api/v1/practice/sessions/{session_id}/attempts",
        json={"sentence_index": 0, "typed_text": "she sell sea shells by sea shore"},
    )
    assert attempt_res.status_code == 200
    attempt_body = attempt_res.json()
    assert attempt_body["sentence_index"] == 0
    assert attempt_body["score"] == pytest.approx(0.75)
    assert attempt_body["score_percent"] == 75
    assert attempt_body["hints_used"] == 1
    assert attempt_body["cloze_indexes"] == []
    assert attempt_body["error_summary"] == {"correct": 6, "wrong": 1, "missing": 1, "extra": 0}

    skip_res = practice_client.post(
        f"/api/v1/practice/sessions/{session_id}/skip",
        json={"sentence_index": 1},
    )
    assert skip_res.status_code == 200
    assert skip_res.json()["sentence_index"] == 1
    assert skip_res.json()["score"] == 0.0
    assert skip_res.json()["status"] == "skipped"

    finish_res = practice_client.post(f"/api/v1/practice/sessions/{session_id}/finish")
    assert finish_res.status_code == 200
    assert finish_res.json()["total_score"] == pytest.approx(0.25)
    assert finish_res.json()["total_score_percent"] == 25

    result_res = practice_client.get(f"/api/v1/practice/sessions/{session_id}/result")
    assert result_res.status_code == 200
    assert result_res.json()["session_id"] == session_id


def test_lessons_attempts_contract_endpoints(practice_client: TestClient) -> None:
    post_res = practice_client.post(
        f"/api/v1/lessons/{LESSON_A1_ID}/attempts",
        json={
            "sentence_index": 0,
            "typed_text": "she sell sea shells by sea shore",
            "mode": "cloze",
            "difficulty": "normal",
        },
    )
    assert post_res.status_code == 201
    body = post_res.json()
    assert body["lesson_id"] == str(LESSON_A1_ID)
    assert body["sentence_index"] == 0
    assert body["mode"] == "cloze"
    assert body["cloze_indexes"] == [1, 4, 7]
    assert body["score"] == pytest.approx(0.75)

    history_res = practice_client.get(f"/api/v1/lessons/{LESSON_A1_ID}/attempts")
    assert history_res.status_code == 200
    history_body = history_res.json()
    assert history_body["lesson_id"] == str(LESSON_A1_ID)
    assert history_body["total"] == 1
    assert history_body["limit"] == 20
    assert history_body["offset"] == 0
    assert len(history_body["attempts"]) == 1
    assert history_body["attempts"][0]["sentence_index"] == 0
    assert history_body["attempts"][0]["cloze_indexes"] == [1, 4, 7]
