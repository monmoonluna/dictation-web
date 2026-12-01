"""End-to-end HTTP tests across Practice and Stats endpoints using in-memory fakes."""

from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_current_user
from app.api.dependencies.practice import get_lesson_facade, get_practice_facade
from app.api.dependencies.stats import get_stats_repository
from app.application.facades.lesson_facade import LessonFacade
from app.application.facades.practice_facade import PracticeFacade
from app.domain.entities.user import User
from app.domain.value_objects.email import Email
from app.domain.value_objects.password_hash import PasswordHash
from app.infrastructure.practice.demo_data import LESSON_A1_ID, LESSON_A3_ID
from app.infrastructure.practice.sample_sentence_reader import SampleSentenceReader
from app.main import create_app
from tests.fakes.in_memory_practice import (
    InMemoryAttemptRepository,
    InMemoryPracticeSessionRepository,
)
from tests.fakes.in_memory_stats import InMemoryStatsRepository


@pytest.fixture
def e2e_client() -> Iterator[TestClient]:
    app = create_app()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = SampleSentenceReader()
    stats_repo = InMemoryStatsRepository(session_repo, attempt_repo)
    user = User(
        id=uuid4(),
        email=Email("e2e@example.com"),
        password_hash=PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$dummy"),
    )

    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_practice_facade] = lambda: PracticeFacade(
        session_repo, attempt_repo, reader
    )
    app.dependency_overrides[get_lesson_facade] = lambda: LessonFacade(
        session_repo, attempt_repo, reader
    )
    app.dependency_overrides[get_stats_repository] = lambda: stats_repo
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_end_to_end_practice_and_stats_flow(e2e_client: TestClient) -> None:
    # 1. Start lesson a1 (3 sentences)
    start_res = e2e_client.post(
        "/api/v1/practice/sessions",
        json={"lesson_id": str(LESSON_A1_ID)},
    )
    assert start_res.status_code == 201
    session_id = start_res.json()["session_id"]
    idx0, idx1, idx2 = [s["index"] for s in start_res.json()["sentences"]]

    # 2. Request hint then submit golden attempt on idx0
    hint_res = e2e_client.get(
        f"/api/v1/practice/sessions/{session_id}/hint",
        params={"sentence_index": idx0, "level": 1},
    )
    assert hint_res.json() == {"level": 1, "text": "8 words", "hints_used": 1}

    att1 = e2e_client.post(
        f"/api/v1/practice/sessions/{session_id}/attempts",
        json={"sentence_index": idx0, "typed_text": "she sell sea shells by sea shore"},
    )
    assert att1.status_code == 200
    assert att1.json()["score"] == pytest.approx(0.75)
    assert att1.json()["hints_used"] == 1

    # 3. Retry idx0 with exact text -> latest attempt becomes 1.0
    att1_retry = e2e_client.post(
        f"/api/v1/practice/sessions/{session_id}/attempts",
        json={"sentence_index": idx0, "typed_text": "She sells sea shells by the sea shore."},
    )
    assert att1_retry.json()["score"] == 1.0

    # 4. Skip idx1 and complete idx2
    assert (
        e2e_client.post(
            f"/api/v1/practice/sessions/{session_id}/skip",
            json={"sentence_index": idx1},
        ).status_code
        == 200
    )
    assert (
        e2e_client.post(
            f"/api/v1/practice/sessions/{session_id}/attempts",
            json={"sentence_index": idx2, "typed_text": "I do not know what to say"},
        ).json()["score"]
        == 1.0
    )

    # 5. Finish & check result (latest idx0=1.0, idx1=0.0, idx2=1.0 -> 2/3)
    fin = e2e_client.post(f"/api/v1/practice/sessions/{session_id}/finish")
    assert fin.status_code == 200
    assert fin.json()["total_score"] == pytest.approx(2 / 3)
    assert fin.json()["total_score_percent"] == 67

    res = e2e_client.get(f"/api/v1/practice/sessions/{session_id}/result")
    assert res.status_code == 200
    assert res.json()["weakest_sentence_index"] == idx1

    # 6. Verify stats reflect the completed session
    ov = e2e_client.get("/api/v1/stats/me").json()
    assert ov["total_attempts"] == 3  # 2 submitted on idx0 + 1 submitted on idx2
    assert ov["skipped_count"] == 1
    assert ov["finished_sessions"] == 1
    assert ov["current_streak"] == 1

    hist = e2e_client.get("/api/v1/stats/history").json()
    assert len(hist["points"]) == 1

    mis = e2e_client.get("/api/v1/stats/mistakes").json()
    assert mis["mistakes"] == [
        {"word": "sells", "count": 1, "top_error_type": "wrong"},
        {"word": "the", "count": 1, "top_error_type": "missing"},
    ]
    assert mis["error_breakdown"] == {"wrong": 1, "missing": 1, "extra": 0}


def test_end_to_end_lesson_a3_contraction_normalization(e2e_client: TestClient) -> None:
    start_res = e2e_client.post(
        "/api/v1/practice/sessions",
        json={"lesson_id": str(LESSON_A3_ID)},
    )
    assert start_res.status_code == 201
    session_id = start_res.json()["session_id"]
    idx0 = start_res.json()["sentences"][0]["index"]

    attempt = e2e_client.post(
        f"/api/v1/practice/sessions/{session_id}/attempts",
        json={"sentence_index": idx0, "typed_text": "i cannot believe it is already december"},
    )
    assert attempt.status_code == 200
    assert attempt.json()["score"] == 1.0
