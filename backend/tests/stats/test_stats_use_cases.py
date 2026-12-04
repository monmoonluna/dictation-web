"""Unit tests for statistics use cases using in-memory fakes."""

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from app.application.use_cases.stats import (
    GetMistakeStats,
    GetOverviewStats,
    GetProgressHistory,
)
from app.domain.entities.attempt import Attempt, AttemptStatus
from app.domain.entities.practice_session import PracticeMode, PracticeSession
from app.domain.services.stats_filter_builder import StatsFilterBuilder
from app.domain.value_objects.word_diff import WordDiffItem, WordOp
from tests.fakes.in_memory_practice import (
    InMemoryAttemptRepository,
    InMemoryPracticeSessionRepository,
)
from tests.fakes.in_memory_stats import InMemoryStatsRepository


async def test_stats_use_cases_aggregate_correctly() -> None:
    user_id = uuid4()
    other_user = uuid4()
    lesson_id = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    stats_repo = InMemoryStatsRepository(session_repo, attempt_repo)

    s1 = PracticeSession(
        id=uuid4(),
        user_id=user_id,
        lesson_id=lesson_id,
        mode=PracticeMode.FULL,
        strategy_name="word_by_word",
        difficulty=None,
        started_at=datetime(2026, 11, 27, 10, 0, tzinfo=UTC),
        finished_at=datetime(2026, 11, 27, 10, 5, tzinfo=UTC),
        total_score=0.75,
    )
    await session_repo.save(s1)

    diff = [
        WordDiffItem(op=WordOp.WRONG, expected="sells", actual="sell", position=0),
        WordDiffItem(op=WordOp.MISSING, expected="the", actual=None, position=1),
        WordDiffItem(op=WordOp.EXTRA, expected=None, actual="very", position=2),
    ]
    await attempt_repo.save(
        Attempt(
            id=uuid4(),
            session_id=s1.id,
            lesson_id=lesson_id,
            user_id=user_id,
            sentence_index=0,
            reference_text="sells the",
            typed_text="sell very",
            score=0.5,
            strategy_name="word_by_word",
            status=AttemptStatus.SUBMITTED,
            hints_used=0,
            word_diff=diff,
            created_at=datetime(2026, 11, 27, 10, 1, tzinfo=UTC),
        )
    )
    await attempt_repo.save(
        Attempt(
            id=uuid4(),
            session_id=s1.id,
            lesson_id=lesson_id,
            user_id=user_id,
            sentence_index=1,
            reference_text="hello",
            typed_text="hello",
            score=1.0,
            strategy_name="word_by_word",
            status=AttemptStatus.SUBMITTED,
            hints_used=0,
            word_diff=[],
            created_at=datetime(2026, 11, 28, 10, 1, tzinfo=UTC),
        )
    )
    # Skipped attempt should not count toward average score or submitted total_attempts.
    await attempt_repo.save(
        Attempt(
            id=uuid4(),
            session_id=s1.id,
            lesson_id=lesson_id,
            user_id=user_id,
            sentence_index=2,
            reference_text="skip",
            typed_text="",
            score=0.0,
            strategy_name="word_by_word",
            status=AttemptStatus.SKIPPED,
            hints_used=0,
            word_diff=[],
            created_at=datetime(2026, 11, 28, 10, 2, tzinfo=UTC),
        )
    )
    # Other user's attempt must be isolated.
    await attempt_repo.save(
        Attempt(
            id=uuid4(),
            session_id=uuid4(),
            lesson_id=lesson_id,
            user_id=other_user,
            sentence_index=0,
            reference_text="other",
            typed_text="other",
            score=1.0,
            strategy_name="word_by_word",
            status=AttemptStatus.SUBMITTED,
            hints_used=0,
            word_diff=[],
            created_at=datetime(2026, 11, 28, 10, 3, tzinfo=UTC),
        )
    )

    overview = await GetOverviewStats(stats_repo).execute(user_id, today=date(2026, 11, 28))
    assert overview.total_attempts == 2
    assert overview.skipped_count == 1
    assert overview.average_score == pytest.approx(0.75)
    assert overview.best_score == 1.0
    assert overview.current_streak == 2
    assert overview.longest_streak == 2

    history = await GetProgressHistory(stats_repo).execute(user_id)
    assert len(history.points) == 2
    assert history.points[0].date == date(2026, 11, 27)
    assert history.points[0].average_score == pytest.approx(0.5)

    mistakes = await GetMistakeStats(stats_repo).execute(user_id)
    assert [(m.word, m.count, m.top_error_type) for m in mistakes.mistakes] == [
        ("sells", 1, "wrong"),
        ("the", 1, "missing"),
        ("very", 1, "extra"),
    ]
    assert mistakes.error_breakdown == {"wrong": 1, "missing": 1, "extra": 1}

    extra_mistakes = await GetMistakeStats(stats_repo).execute(user_id, error_type="extra")
    assert [(m.word, m.count, m.top_error_type) for m in extra_mistakes.mistakes] == [
        ("very", 1, "extra"),
    ]


async def test_progress_history_includes_standalone_attempts_without_session() -> None:
    user_id = uuid4()
    lesson_id = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    stats_repo = InMemoryStatsRepository(session_repo, attempt_repo)

    await attempt_repo.save(
        Attempt(
            id=uuid4(),
            session_id=None,
            lesson_id=lesson_id,
            user_id=user_id,
            sentence_index=0,
            reference_text="hello",
            typed_text="hello",
            score=1.0,
            strategy_name="word_by_word",
            status=AttemptStatus.SUBMITTED,
            hints_used=0,
            word_diff=[],
            created_at=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        )
    )

    history = await GetProgressHistory(stats_repo).execute(user_id, lesson_id=lesson_id)
    assert len(history.points) == 1
    assert history.points[0].attempts == 1
    assert history.points[0].average_score == pytest.approx(1.0)


async def test_top_mistakes_tie_break_is_deterministic() -> None:
    user_id = uuid4()
    lesson_id = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    stats_repo = InMemoryStatsRepository(session_repo, attempt_repo)

    await attempt_repo.save(
        Attempt(
            id=uuid4(),
            session_id=None,
            lesson_id=lesson_id,
            user_id=user_id,
            sentence_index=0,
            reference_text="apple",
            typed_text="aple",
            score=0.0,
            strategy_name="word_by_word",
            status=AttemptStatus.SUBMITTED,
            hints_used=0,
            word_diff=[
                WordDiffItem(op=WordOp.WRONG, expected="apple", actual="aple", position=0),
                WordDiffItem(op=WordOp.MISSING, expected="apple", actual=None, position=1),
            ],
            created_at=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        )
    )

    mistakes = await GetMistakeStats(stats_repo).execute(user_id)
    assert [(m.word, m.count, m.top_error_type) for m in mistakes.mistakes] == [
        ("apple", 2, "missing"),
    ]


async def test_top_mistakes_and_breakdown_respect_date_and_lesson_filters() -> None:
    user_id = uuid4()
    lesson_a = uuid4()
    lesson_b = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    stats_repo = InMemoryStatsRepository(session_repo, attempt_repo)

    await attempt_repo.save(
        Attempt(
            id=uuid4(),
            session_id=None,
            lesson_id=lesson_a,
            user_id=user_id,
            sentence_index=0,
            reference_text="alpha",
            typed_text="alpa",
            score=0.0,
            strategy_name="word_by_word",
            status=AttemptStatus.SUBMITTED,
            hints_used=0,
            word_diff=[WordDiffItem(op=WordOp.WRONG, expected="alpha", actual="alpa", position=0)],
            created_at=datetime(2026, 11, 20, 10, 0, tzinfo=UTC),
        )
    )
    await attempt_repo.save(
        Attempt(
            id=uuid4(),
            session_id=None,
            lesson_id=lesson_b,
            user_id=user_id,
            sentence_index=0,
            reference_text="beta",
            typed_text="",
            score=0.0,
            strategy_name="word_by_word",
            status=AttemptStatus.SUBMITTED,
            hints_used=0,
            word_diff=[WordDiffItem(op=WordOp.MISSING, expected="beta", actual=None, position=0)],
            created_at=datetime(2026, 11, 25, 10, 0, tzinfo=UTC),
        )
    )

    stats_filter = (
        StatsFilterBuilder()
        .for_user(user_id)
        .between(date(2026, 11, 21), date(2026, 11, 30))
        .for_lesson(lesson_b)
        .build()
    )
    mistakes = await stats_repo.top_mistakes(stats_filter)
    assert [(m.word, m.count, m.top_error_type) for m in mistakes] == [
        ("beta", 1, "missing"),
    ]
    assert await stats_repo.error_breakdown(stats_filter) == {
        "wrong": 0,
        "missing": 1,
        "extra": 0,
    }
