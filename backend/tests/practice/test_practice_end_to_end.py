"""End-to-end HTTP tests across Practice and Stats endpoints using in-memory fakes."""

from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.practice import get_lesson_facade, get_practice_facade
from app.api.dependencies.stats import get_stats_repository
from app.application.facades.lesson_facade import LessonFacade
from app.application.facades.practice_facade import PracticeFacade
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
    headers = {"X-Debug-User-Id": str(uuid4())}

    # 1. Start lesson a1 (3 sentences)
    start_res = e2e_client.post(
        "/api/v1/practice/sessions",
        headers=headers,
        json={"lesson_id": str(LESSON_A1_ID)},
    )
    assert start_res.status_code == 201
    session_id = start_res.json()["session_id"]
    s1, s2, s3 = [s["id"] for s in start_res.json()["sentences"]]

    # 2. Request hint then submit golden attempt on s1
    hint_res = e2e_client.get(
        f"/api/v1/practice/sessions/{session_id}/hint",
        headers=headers,
        params={"sentence_id": s1, "level": 1},
    )
    assert hint_res.json() == {"level": 1, "text": "8 words", "hints_used": 1}

    att1 = e2e_client.post(
        f"/api/v1/practice/sessions/{session_id}/attempts",
        headers=headers,
        json={"sentence_id": s1, "typed_text": "she sell sea shells by sea shore"},
    )
    assert att1.status_code == 200
    assert att1.json()["score"] == pytest.approx(0.75)
    assert att1.json()["hints_used"] == 1

    # 3. Retry s1 with exact text -> latest attempt becomes 1.0
    att1_retry = e2e_client.post(
        f"/api/v1/practice/sessions/{session_id}/attempts",
        headers=headers,
        json={"sentence_id": s1, "typed_text": "She sells sea shells by the sea shore."},
    )
    assert att1_retry.json()["score"] == 1.0

    # 4. Skip s2 and complete s3
    assert (
        e2e_client.post(
            f"/api/v1/practice/sessions/{session_id}/skip",
            headers=headers,
            json={"sentence_id": s2},
        ).status_code
        == 200
    )
    assert (
        e2e_client.post(
            f"/api/v1/practice/sessions/{session_id}/attempts",
            headers=headers,
            json={"sentence_id": s3, "typed_text": "I do not know what to say"},
        ).json()["score"]
        == 1.0
    )

    # 5. Finish & check result (latest s1=1.0, s2=0.0, s3=1.0 -> 2/3)
    fin = e2e_client.post(f"/api/v1/practice/sessions/{session_id}/finish", headers=headers)
    assert fin.status_code == 200
    assert fin.json()["total_score"] == pytest.approx(2 / 3)
    assert fin.json()["total_score_percent"] == 67

    res = e2e_client.get(f"/api/v1/practice/sessions/{session_id}/result", headers=headers)
    assert res.status_code == 200
    assert res.json()["weakest_sentence_id"] == s2

    # 6. Verify stats reflect the completed session
    ov = e2e_client.get("/api/v1/stats/overview", headers=headers).json()
    assert ov["total_attempts"] == 3  # 2 submitted on s1 + 1 submitted on s3
    assert ov["skipped_count"] == 1
    assert ov["finished_sessions"] == 1
    assert ov["current_streak"] == 1

    hist = e2e_client.get("/api/v1/stats/history", headers=headers).json()
    assert len(hist["points"]) == 1

    mis = e2e_client.get("/api/v1/stats/mistakes", headers=headers).json()
    assert mis["mistakes"] == [
        {"word": "sells", "count": 1, "top_error_type": "wrong"},
        {"word": "the", "count": 1, "top_error_type": "missing"},
    ]
    assert mis["error_breakdown"] == {"wrong": 1, "missing": 1, "extra": 0}


def test_end_to_end_lesson_a3_contraction_normalization(e2e_client: TestClient) -> None:
    headers = {"X-Debug-User-Id": str(uuid4())}
    start_res = e2e_client.post(
        "/api/v1/practice/sessions",
        headers=headers,
        json={"lesson_id": str(LESSON_A3_ID)},
    )
    assert start_res.status_code == 201
    session_id = start_res.json()["session_id"]
    a301 = start_res.json()["sentences"][0]["id"]

    attempt = e2e_client.post(
        f"/api/v1/practice/sessions/{session_id}/attempts",
        headers=headers,
        json={"sentence_id": a301, "typed_text": "i cannot believe it is already december"},
    )
    assert attempt.status_code == 200
    assert attempt.json()["score"] == 1.0
