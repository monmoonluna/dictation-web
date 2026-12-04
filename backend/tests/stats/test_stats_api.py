"""API tests for statistics endpoints using in-memory fakes."""

from datetime import UTC, datetime
from uuid import uuid4

from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_current_user
from app.api.dependencies.stats import get_stats_repository
from app.domain.entities.attempt import Attempt, AttemptStatus
from app.domain.entities.practice_session import PracticeMode, PracticeSession
from app.domain.entities.user import User
from app.domain.value_objects.email import Email
from app.domain.value_objects.password_hash import PasswordHash
from app.domain.value_objects.word_diff import WordDiffItem, WordOp
from app.main import create_app
from tests.fakes.in_memory_practice import (
    InMemoryAttemptRepository,
    InMemoryPracticeSessionRepository,
)
from tests.fakes.in_memory_stats import InMemoryStatsRepository


async def test_stats_api_endpoints_and_user_isolation() -> None:
    app = create_app()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    stats_repo = InMemoryStatsRepository(session_repo, attempt_repo)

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
    app.dependency_overrides[get_stats_repository] = lambda: stats_repo
    client = TestClient(app)

    try:
        lesson_id = uuid4()
        today_dt = datetime.now(UTC)

        session = PracticeSession(
            id=uuid4(),
            user_id=user_a.id,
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
                lesson_id=lesson_id,
                user_id=user_a.id,
                sentence_index=0,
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

        me_a = client.get("/api/v1/stats/me")
        assert me_a.status_code == 200
        assert me_a.json()["total_attempts"] == 1
        assert me_a.json()["current_streak"] == 1

        ov_a = client.get("/api/v1/stats/overview")
        assert ov_a.status_code == 200
        assert ov_a.json() == me_a.json()

        active_user["user"] = user_b
        ov_b = client.get("/api/v1/stats/me")
        assert ov_b.status_code == 200
        assert ov_b.json()["total_attempts"] == 0

        active_user["user"] = user_a
        hist_a = client.get("/api/v1/stats/history")
        assert hist_a.status_code == 200
        assert len(hist_a.json()["points"]) == 1

        mis_a = client.get("/api/v1/stats/mistakes?limit=5")
        assert mis_a.status_code == 200
        assert mis_a.json()["mistakes"] == [
            {"word": "sells", "count": 1, "top_error_type": "wrong"}
        ]
        assert mis_a.json()["error_breakdown"] == {"wrong": 1, "missing": 0, "extra": 0}
    finally:
        app.dependency_overrides.clear()


def test_stats_api_validation_and_auth() -> None:
    app = create_app()
    unauth_client = TestClient(app)
    assert unauth_client.get("/api/v1/stats/me").status_code == 401
    assert unauth_client.get("/api/v1/stats/overview").status_code == 401

    user = User(
        id=uuid4(),
        email=Email("c@example.com"),
        password_hash=PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$dummy"),
    )
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_stats_repository] = lambda: InMemoryStatsRepository(
        InMemoryPracticeSessionRepository(), InMemoryAttemptRepository()
    )
    client = TestClient(app)
    try:
        assert client.get("/api/v1/stats/mistakes?limit=0").status_code == 422
        assert client.get("/api/v1/stats/mistakes?limit=101").status_code == 422

        bogus_err = client.get("/api/v1/stats/mistakes?error_type=bogus")
        assert bogus_err.status_code == 422
        assert bogus_err.json()["detail"]["code"] == "VALIDATION_ERROR"

        correct_err = client.get("/api/v1/stats/mistakes?error_type=correct")
        assert correct_err.status_code == 422
        assert correct_err.json()["detail"]["code"] == "INVALID_STATS_FILTER"

        assert client.get("/api/v1/stats/mistakes?error_type=extra").status_code == 200

        bad_range = client.get("/api/v1/stats/history?from=2026-11-10&to=2026-11-01")
        assert bad_range.status_code == 422
        assert bad_range.json()["detail"]["code"] == "INVALID_STATS_FILTER"
    finally:
        app.dependency_overrides.clear()
