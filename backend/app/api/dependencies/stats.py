"""FastAPI dependencies for statistics endpoints."""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.use_cases.stats import (
    GetMistakeStats,
    GetOverviewStats,
    GetProgressHistory,
)
from app.domain.ports.stats_repository import StatsRepository
from app.infrastructure.database.repositories.sqlalchemy_stats_repository import (
    SqlAlchemyStatsRepository,
)
from app.infrastructure.database.session import get_db


def get_stats_repository(db: AsyncSession = Depends(get_db)) -> StatsRepository:
    """Construct SqlAlchemyStatsRepository from request DB session."""
    return SqlAlchemyStatsRepository(db)


def get_overview_use_case(
    repo: StatsRepository = Depends(get_stats_repository),
) -> GetOverviewStats:
    return GetOverviewStats(repo)


def get_history_use_case(
    repo: StatsRepository = Depends(get_stats_repository),
) -> GetProgressHistory:
    return GetProgressHistory(repo)


def get_mistakes_use_case(
    repo: StatsRepository = Depends(get_stats_repository),
) -> GetMistakeStats:
    return GetMistakeStats(repo)
