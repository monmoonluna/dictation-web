"""SQLAlchemy implementation of StatsRepository."""

from datetime import date
from uuid import UUID

from sqlalchemy import Date, Select, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.attempt import AttemptStatus
from app.domain.ports.stats_repository import StatsRepository
from app.domain.value_objects.stats import (
    MistakeStat,
    OverviewStats,
    ProgressPoint,
    StatsFilter,
)
from app.domain.value_objects.word_diff import WordOp
from app.infrastructure.database.models.attempt_model import AttemptModel
from app.infrastructure.database.models.attempt_word_error_model import AttemptWordErrorModel
from app.infrastructure.database.models.practice_session_model import PracticeSessionModel


def _utc_day_expr():
    return cast(func.timezone("UTC", AttemptModel.created_at), Date)


def build_overview_attempts_stmt(user_id: UUID) -> Select:
    """Build SQL statement for submitted/skipped counts and average/best scores."""
    return select(
        func.count()
        .filter(AttemptModel.status == AttemptStatus.SUBMITTED.value)
        .label("submitted"),
        func.count().filter(AttemptModel.status == AttemptStatus.SKIPPED.value).label("skipped"),
        func.avg(AttemptModel.score)
        .filter(AttemptModel.status == AttemptStatus.SUBMITTED.value)
        .label("avg_score"),
        func.max(AttemptModel.score)
        .filter(AttemptModel.status == AttemptStatus.SUBMITTED.value)
        .label("best_score"),
    ).where(AttemptModel.user_id == user_id)


def build_overview_sessions_stmt(user_id: UUID) -> Select:
    """Build SQL statement for total and finished session counts."""
    return select(
        func.count().label("total_sessions"),
        func.count().filter(PracticeSessionModel.finished_at.is_not(None)).label("finished"),
    ).where(PracticeSessionModel.user_id == user_id)


def build_progress_stmt(stats_filter: StatsFilter) -> Select:
    """Build SQL statement for daily UTC progress aggregation."""
    utc_day = _utc_day_expr().label("utc_day")
    stmt = (
        select(
            utc_day,
            func.avg(AttemptModel.score).label("avg_score"),
            func.count(AttemptModel.id).label("attempt_count"),
        )
        .where(
            AttemptModel.user_id == stats_filter.user_id,
            AttemptModel.status == AttemptStatus.SUBMITTED.value,
        )
        .group_by(utc_day)
        .order_by(utc_day.asc())
    )
    if stats_filter.lesson_id is not None:
        stmt = stmt.join(
            PracticeSessionModel,
            AttemptModel.session_id == PracticeSessionModel.id,
        ).where(PracticeSessionModel.lesson_id == stats_filter.lesson_id)
    if stats_filter.date_from is not None:
        stmt = stmt.where(_utc_day_expr() >= stats_filter.date_from)
    if stats_filter.date_to is not None:
        stmt = stmt.where(_utc_day_expr() <= stats_filter.date_to)
    return stmt


def build_top_mistakes_stmt(stats_filter: StatsFilter) -> Select:
    """Build SQL statement for top missed words (wrong/missing) filtered by user."""
    allowed_types = (
        [stats_filter.error_type.value]
        if stats_filter.error_type is not None
        else [WordOp.WRONG.value, WordOp.MISSING.value]
    )
    return (
        select(
            AttemptWordErrorModel.expected_word,
            AttemptWordErrorModel.error_type,
            func.count(AttemptWordErrorModel.id).label("err_count"),
        )
        .join(AttemptModel, AttemptWordErrorModel.attempt_id == AttemptModel.id)
        .where(
            AttemptModel.user_id == stats_filter.user_id,
            AttemptWordErrorModel.expected_word.is_not(None),
            AttemptWordErrorModel.error_type.in_(allowed_types),
        )
        .group_by(AttemptWordErrorModel.expected_word, AttemptWordErrorModel.error_type)
    )


def build_error_breakdown_stmt(stats_filter: StatsFilter) -> Select:
    """Build SQL statement for error counts grouped by error_type."""
    return (
        select(
            AttemptWordErrorModel.error_type,
            func.count(AttemptWordErrorModel.id).label("err_count"),
        )
        .join(AttemptModel, AttemptWordErrorModel.attempt_id == AttemptModel.id)
        .where(AttemptModel.user_id == stats_filter.user_id)
        .group_by(AttemptWordErrorModel.error_type)
    )


def build_practice_days_stmt(user_id: UUID) -> Select:
    """Build SQL statement returning distinct UTC dates with submitted attempts."""
    utc_day = _utc_day_expr().label("utc_day")
    return (
        select(utc_day)
        .where(
            AttemptModel.user_id == user_id,
            AttemptModel.status == AttemptStatus.SUBMITTED.value,
        )
        .distinct()
        .order_by(utc_day.asc())
    )


class SqlAlchemyStatsRepository(StatsRepository):
    """Async SQLAlchemy implementation of StatsRepository."""

    def __init__(self, session: AsyncSession) -> None:
        self._db = session

    async def overview(self, user_id: UUID) -> OverviewStats:
        att_row = (await self._db.execute(build_overview_attempts_stmt(user_id))).one()
        ses_row = (await self._db.execute(build_overview_sessions_stmt(user_id))).one()
        return OverviewStats(
            total_attempts=int(att_row.submitted or 0),
            skipped_count=int(att_row.skipped or 0),
            average_score=float(att_row.avg_score or 0.0),
            best_score=float(att_row.best_score or 0.0),
            total_sessions=int(ses_row.total_sessions or 0),
            finished_sessions=int(ses_row.finished or 0),
        )

    async def progress_over_time(self, stats_filter: StatsFilter) -> list[ProgressPoint]:
        rows = (await self._db.execute(build_progress_stmt(stats_filter))).all()
        return [
            ProgressPoint(
                date=row.utc_day,
                average_score=float(row.avg_score or 0.0),
                attempts=int(row.attempt_count or 0),
            )
            for row in rows
        ]

    async def top_mistakes(self, stats_filter: StatsFilter) -> list[MistakeStat]:
        rows = (await self._db.execute(build_top_mistakes_stmt(stats_filter))).all()
        per_word: dict[str, dict[str, int]] = {}
        for word, err_type, count in rows:
            if word is None:
                continue
            per_word.setdefault(word, {})[err_type] = int(count)

        stats = [
            MistakeStat(
                word=word,
                count=sum(type_counts.values()),
                top_error_type=max(type_counts.items(), key=lambda kv: kv[1])[0],
            )
            for word, type_counts in per_word.items()
        ]
        stats.sort(key=lambda s: (-s.count, s.word))
        return stats[: stats_filter.limit]

    async def error_breakdown(self, stats_filter: StatsFilter) -> dict[str, int]:
        counts = {"wrong": 0, "missing": 0, "extra": 0}
        rows = (await self._db.execute(build_error_breakdown_stmt(stats_filter))).all()
        for err_type, count in rows:
            if err_type in counts:
                counts[err_type] = int(count)
        return counts

    async def practice_days(self, user_id: UUID) -> list[date]:
        rows = (await self._db.execute(build_practice_days_stmt(user_id))).all()
        return [row.utc_day for row in rows]
