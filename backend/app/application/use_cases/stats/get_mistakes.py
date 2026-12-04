"""GetMistakeStats use case."""

from uuid import UUID

from app.application.dto.stats_dto import MistakesReportDTO
from app.domain.ports.stats_repository import StatsRepository
from app.domain.services.stats_filter_builder import StatsFilterBuilder
from app.domain.value_objects.word_diff import WordOp


class GetMistakeStats:
    """Retrieve top missed words and error-type breakdown for a user."""

    def __init__(self, stats_repo: StatsRepository) -> None:
        self._stats_repo = stats_repo

    async def execute(
        self,
        user_id: UUID,
        limit: int = 20,
        error_type: WordOp | str | None = None,
    ) -> MistakesReportDTO:
        stats_filter = (
            StatsFilterBuilder().for_user(user_id).limit(limit).error_type(error_type).build()
        )
        mistakes = await self._stats_repo.top_mistakes(stats_filter)
        breakdown = await self._stats_repo.error_breakdown(stats_filter)
        return MistakesReportDTO(mistakes=mistakes, error_breakdown=breakdown)
