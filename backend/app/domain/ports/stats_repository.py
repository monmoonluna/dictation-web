"""Repository port for aggregated learner statistics."""

from abc import ABC, abstractmethod
from datetime import date
from uuid import UUID

from app.domain.value_objects.stats import (
    MistakeStat,
    OverviewStats,
    ProgressPoint,
    StatsFilter,
)


class StatsRepository(ABC):
    """Read-only aggregation port for learner progress and mistakes."""

    @abstractmethod
    async def overview(self, user_id: UUID) -> OverviewStats:
        """Return aggregate counts and scores for the user."""

    @abstractmethod
    async def progress_over_time(self, stats_filter: StatsFilter) -> list[ProgressPoint]:
        """Return daily UTC average scores and attempt counts."""

    @abstractmethod
    async def top_mistakes(self, stats_filter: StatsFilter) -> list[MistakeStat]:
        """Return most frequently missed words (wrong/missing) ordered by count desc."""

    @abstractmethod
    async def error_breakdown(self, stats_filter: StatsFilter) -> dict[str, int]:
        """Return total counts for wrong, missing, and extra error types."""

    @abstractmethod
    async def practice_days(self, user_id: UUID) -> list[date]:
        """Return distinct UTC dates where the user has at least one submitted attempt."""
