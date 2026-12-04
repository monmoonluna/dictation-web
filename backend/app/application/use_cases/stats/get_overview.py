"""GetOverviewStats use case."""

from datetime import UTC, date, datetime
from uuid import UUID

from app.application.dto.stats_dto import OverviewStatsDTO
from app.domain.ports.stats_repository import StatsRepository
from app.domain.services.streak import compute_streak


class GetOverviewStats:
    """Aggregate overall practice metrics and UTC streaks for a user."""

    def __init__(self, stats_repo: StatsRepository) -> None:
        self._stats_repo = stats_repo

    async def execute(self, user_id: UUID, today: date | None = None) -> OverviewStatsDTO:
        summary = await self._stats_repo.overview(user_id)
        days = await self._stats_repo.practice_days(user_id)
        ref_today = today or datetime.now(UTC).date()
        current_streak, longest_streak = compute_streak(days, ref_today)

        return OverviewStatsDTO(
            total_attempts=summary.total_attempts,
            skipped_count=summary.skipped_count,
            average_score=summary.average_score,
            best_score=summary.best_score,
            total_sessions=summary.total_sessions,
            finished_sessions=summary.finished_sessions,
            current_streak=current_streak,
            longest_streak=longest_streak,
        )
