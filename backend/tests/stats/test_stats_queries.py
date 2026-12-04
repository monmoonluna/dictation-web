"""Unit tests verifying PostgreSQL compilation of SQLAlchemy stats queries."""

from datetime import date
from uuid import uuid4

from sqlalchemy.dialects import postgresql

from app.domain.services.stats_filter_builder import StatsFilterBuilder
from app.infrastructure.database.repositories.sqlalchemy_stats_repository import (
    build_error_breakdown_stmt,
    build_overview_attempts_stmt,
    build_overview_sessions_stmt,
    build_practice_days_stmt,
    build_progress_stmt,
    build_top_mistakes_stmt,
)


def _compile(stmt) -> str:
    return str(stmt.compile(dialect=postgresql.dialect()))


def test_stats_queries_compile_for_postgresql_with_user_filter() -> None:
    uid = uuid4()
    lid = uuid4()
    stats_filter = (
        StatsFilterBuilder()
        .for_user(uid)
        .between(date(2026, 11, 1), date(2026, 11, 28))
        .for_lesson(lid)
        .limit(10)
        .build()
    )

    overview_att_sql = _compile(build_overview_attempts_stmt(uid))
    assert "attempts.user_id" in overview_att_sql
    assert "attempts.status" in overview_att_sql

    overview_ses_sql = _compile(build_overview_sessions_stmt(uid))
    assert "practice_sessions.user_id" in overview_ses_sql

    progress_sql = _compile(build_progress_stmt(stats_filter))
    assert "timezone" in progress_sql
    assert "attempts.user_id" in progress_sql
    assert "attempts.lesson_id" in progress_sql
    assert "attempts.created_at >=" in progress_sql
    assert "attempts.created_at <" in progress_sql
    assert "GROUP BY" in progress_sql

    mistakes_sql = _compile(build_top_mistakes_stmt(stats_filter))
    assert "attempts.user_id" in mistakes_sql
    assert mistakes_sql.count("attempts.lesson_id") == 2
    assert mistakes_sql.count("attempts.created_at >=") == 2
    assert mistakes_sql.count("attempts.created_at <") == 2
    assert "ORDER BY" in mistakes_sql
    assert "LIMIT" in mistakes_sql
    assert "coalesce(" in mistakes_sql.lower()
    assert "IS NOT NULL" in mistakes_sql

    breakdown_sql = _compile(build_error_breakdown_stmt(stats_filter))
    assert "attempts.user_id" in breakdown_sql
    assert "attempts.lesson_id" in breakdown_sql
    assert "attempts.created_at >=" in breakdown_sql
    assert "attempts.created_at <" in breakdown_sql
    assert "GROUP BY attempt_word_errors.error_type" in breakdown_sql

    days_sql = _compile(build_practice_days_stmt(uid))
    assert "DISTINCT" in days_sql
    assert "attempts.user_id" in days_sql
