"""In-memory StatsRepository computing metrics directly from fake practice repos."""

from collections import Counter, defaultdict
from datetime import UTC, date
from uuid import UUID

from app.domain.entities.attempt import AttemptStatus
from app.domain.ports.stats_repository import StatsRepository
from app.domain.value_objects.stats import (
    MistakeStat,
    OverviewStats,
    ProgressPoint,
    StatsFilter,
)
from app.domain.value_objects.word_diff import WordOp
from tests.fakes.in_memory_practice import (
    InMemoryAttemptRepository,
    InMemoryPracticeSessionRepository,
)


class InMemoryStatsRepository(StatsRepository):
    """In-memory StatsRepository backed by InMemoryPracticeSessionRepository and AttemptRepository."""

    def __init__(
        self,
        session_repo: InMemoryPracticeSessionRepository,
        attempt_repo: InMemoryAttemptRepository,
    ) -> None:
        self._sessions = session_repo
        self._attempts = attempt_repo

    async def overview(self, user_id: UUID) -> OverviewStats:
        sessions = [s for s in await self._sessions.find_all() if s.user_id == user_id]
        attempts = [a for a in await self._attempts.find_all() if a.user_id == user_id]
        submitted = [a for a in attempts if a.status == AttemptStatus.SUBMITTED]
        skipped = [a for a in attempts if a.status == AttemptStatus.SKIPPED]

        avg_score = sum(a.score for a in submitted) / len(submitted) if submitted else 0.0
        best_score = max((a.score for a in submitted), default=0.0)
        finished_sessions = sum(1 for s in sessions if s.finished_at is not None)

        return OverviewStats(
            total_attempts=len(submitted),
            skipped_count=len(skipped),
            average_score=avg_score,
            best_score=best_score,
            total_sessions=len(sessions),
            finished_sessions=finished_sessions,
        )

    @staticmethod
    def _matches_attempt_filter(attempt, stats_filter: StatsFilter) -> bool:
        if attempt.user_id != stats_filter.user_id:
            return False
        if stats_filter.lesson_id is not None and attempt.lesson_id != stats_filter.lesson_id:
            return False
        utc_day = attempt.created_at.astimezone(UTC).date()
        if stats_filter.date_from is not None and utc_day < stats_filter.date_from:
            return False
        return not (stats_filter.date_to is not None and utc_day > stats_filter.date_to)

    async def progress_over_time(self, stats_filter: StatsFilter) -> list[ProgressPoint]:
        grouped: dict[date, list[float]] = defaultdict(list)

        for attempt in await self._attempts.find_all():
            if attempt.status != AttemptStatus.SUBMITTED:
                continue
            if not self._matches_attempt_filter(attempt, stats_filter):
                continue
            utc_day = attempt.created_at.astimezone(UTC).date()
            grouped[utc_day].append(attempt.score)

        return [
            ProgressPoint(
                date=day,
                average_score=sum(scores) / len(scores),
                attempts=len(scores),
            )
            for day, scores in sorted(grouped.items())
        ]

    async def top_mistakes(self, stats_filter: StatsFilter) -> list[MistakeStat]:
        allowed_ops = (
            {stats_filter.error_type}
            if stats_filter.error_type is not None
            else {WordOp.WRONG, WordOp.MISSING, WordOp.EXTRA}
        )
        word_op_counts: dict[str, Counter[str]] = defaultdict(Counter)

        for attempt in await self._attempts.find_all():
            if not self._matches_attempt_filter(attempt, stats_filter):
                continue
            for item in attempt.word_diff:
                word = item.expected if item.expected is not None else item.actual
                if item.op in allowed_ops and word is not None:
                    word_op_counts[word][item.op.value] += 1

        stats = [
            MistakeStat(
                word=word,
                count=sum(counter.values()),
                top_error_type=min(counter.items(), key=lambda kv: (-kv[1], kv[0]))[0],
            )
            for word, counter in word_op_counts.items()
        ]
        stats.sort(key=lambda s: (-s.count, s.word))
        return stats[: stats_filter.limit]

    async def error_breakdown(self, stats_filter: StatsFilter) -> dict[str, int]:
        counts = {"wrong": 0, "missing": 0, "extra": 0}
        for attempt in await self._attempts.find_all():
            if not self._matches_attempt_filter(attempt, stats_filter):
                continue
            for item in attempt.word_diff:
                if item.op.value in counts:
                    counts[item.op.value] += 1
        return counts

    async def practice_days(self, user_id: UUID) -> list[date]:
        days = {
            attempt.created_at.astimezone(UTC).date()
            for attempt in await self._attempts.find_all()
            if attempt.user_id == user_id and attempt.status == AttemptStatus.SUBMITTED
        }
        return sorted(days)
