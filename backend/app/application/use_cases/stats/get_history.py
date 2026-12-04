"""GetProgressHistory use case."""

from datetime import date
from uuid import UUID

from app.application.dto.stats_dto import ProgressHistoryDTO
from app.domain.ports.stats_repository import StatsRepository
from app.domain.services.stats_filter_builder import StatsFilterBuilder


class GetProgressHistory:
    """Retrieve daily average scores over an optional UTC date range or lesson."""

    def __init__(self, stats_repo: StatsRepository) -> None:
        self._stats_repo = stats_repo

    async def execute(
        self,
        user_id: UUID,
        date_from: date | None = None,
        date_to: date | None = None,
        lesson_id: UUID | None = None,
    ) -> ProgressHistoryDTO:
        stats_filter = (
            StatsFilterBuilder()
            .for_user(user_id)
            .between(date_from, date_to)
            .for_lesson(lesson_id)
            .build()
        )
        points = await self._stats_repo.progress_over_time(stats_filter)
        return ProgressHistoryDTO(points=points)
