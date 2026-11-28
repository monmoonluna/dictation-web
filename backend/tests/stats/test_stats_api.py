"""API tests for statistics endpoints using in-memory fakes."""

from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.stats import get_stats_repository
from app.domain.entities.attempt import Attempt, AttemptStatus
from app.domain.entities.practice_session import PracticeMode, PracticeSession
from app.domain.value_objects.word_diff import WordDiffItem, WordOp
from app.main import create_app
from tests.fakes.in_memory_practice import (
    InMemoryAttemptRepository,
    InMemoryPracticeSessionRepository,
)
from tests.fakes.in_memory_stats import InMemoryStatsRepository


@pytest.fixture
def stats_client() -> Iterator[
    tuple[TestClient, InMemoryPracticeSessionRepository, InMemoryAttemptRepository]
]:
    app = create_app()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    stats_repo = InMemoryStatsRepository(session_repo, attempt_repo)

    app.dependency_overrides[get_stats_repository] = lambda: stats_repo
    yield TestClient(app), session_repo, attempt_repo
    app.dependency_overrides.clear()


async def test_stats_api_endpoints_and_user_isolation(
    stats_client: tuple[TestClient, InMemoryPracticeSessionRepository, InMemoryAttemptRepository],
) -> None:
    client, session_repo, attempt_repo = stats_client
    user_a = uuid4()
    user_b = uuid4()
    lesson_id = uuid4()
    today_dt = datetime.now(UTC)

    session = PracticeSession(
        id=uuid4(),
        user_id=user_a,
        lesson_id=lesson_id,
        mode=PracticeMode.FULL,
        strategy_name="word_by_word",
        difficulty=None,
        started_at=today_dt,
        finished_at=today_dt,
        total_score=0.75,
    )
    await session_repo.save(session)
    await attempt_repo.save(
        Attempt(
            id=uuid4(),
            session_id=session.id,
            user_id=user_a,
            sentence_id=uuid4(),
            reference_text="she sells",
            typed_text="she sell",
            score=0.75,
            strategy_name="word_by_word",
            status=AttemptStatus.SUBMITTED,
            hints_used=0,
            word_diff=[
                WordDiffItem(op=WordOp.CORRECT, expected="she", actual="she", position=0),
                WordDiffItem(op=WordOp.WRONG, expected="sells", actual="sell", position=1),
            ],
            created_at=today_dt,
        )
    )

    headers_a = {"X-Debug-User-Id": str(user_a)}
    headers_b = {"X-Debug-User-Id": str(user_b)}

    ov_a = client.get("/api/v1/stats/overview", headers=headers_a)
    assert ov_a.status_code == 200
    assert ov_a.json()["total_attempts"] == 1
    assert ov_a.json()["current_streak"] == 1

    ov_b = client.get("/api/v1/stats/overview", headers=headers_b)
    assert ov_b.status_code == 200
    assert ov_b.json()["total_attempts"] == 0

    hist_a = client.get("/api/v1/stats/history", headers=headers_a)
    assert hist_a.status_code == 200
    assert len(hist_a.json()["points"]) == 1

    mis_a = client.get("/api/v1/stats/mistakes?limit=5", headers=headers_a)
    assert mis_a.status_code == 200
    assert mis_a.json()["mistakes"] == [{"word": "sells", "count": 1, "top_error_type": "wrong"}]
    assert mis_a.json()["error_breakdown"] == {"wrong": 1, "missing": 0, "extra": 0}


def test_stats_api_validation_and_auth(
    stats_client: tuple[TestClient, InMemoryPracticeSessionRepository, InMemoryAttemptRepository],
) -> None:
    client, _, _ = stats_client
    headers = {"X-Debug-User-Id": str(uuid4())}

    assert client.get("/api/v1/stats/overview").status_code == 401
    assert client.get("/api/v1/stats/mistakes?limit=0", headers=headers).status_code == 422
    assert client.get("/api/v1/stats/mistakes?limit=101", headers=headers).status_code == 422

    bad_range = client.get(
        "/api/v1/stats/history?from=2026-11-10&to=2026-11-01",
        headers=headers,
    )
    assert bad_range.status_code == 422
    assert bad_range.json()["code"] == "INVALID_STATS_FILTER"
