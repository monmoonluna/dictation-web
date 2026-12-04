"""Statistics API endpoints."""

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.dependencies.auth import CurrentUserDep
from app.api.dependencies.stats import (
    get_history_use_case,
    get_mistakes_use_case,
    get_overview_use_case,
)
from app.api.schemas.errors import AUTH_RESPONSES, VALIDATION_RESPONSE
from app.api.schemas.stats_schemas import (
    MistakesReportResponse,
    MistakeStatResponse,
    OverviewStatsResponse,
    ProgressHistoryResponse,
    ProgressPointResponse,
)
from app.application.use_cases.stats import (
    GetMistakeStats,
    GetOverviewStats,
    GetProgressHistory,
)

MistakeErrorType = Literal["wrong", "missing", "extra"]

router = APIRouter(prefix="/stats", tags=["stats"], responses={**AUTH_RESPONSES})


@router.get("/me", response_model=OverviewStatsResponse)
@router.get("/overview", response_model=OverviewStatsResponse)
async def get_overview(
    user: CurrentUserDep,
    use_case: GetOverviewStats = Depends(get_overview_use_case),
) -> OverviewStatsResponse:
    """Return overall practice counts, scores, and UTC streaks."""
    dto = await use_case.execute(user.id)
    return OverviewStatsResponse(
        total_attempts=dto.total_attempts,
        skipped_count=dto.skipped_count,
        average_score=dto.average_score,
        best_score=dto.best_score,
        total_sessions=dto.total_sessions,
        finished_sessions=dto.finished_sessions,
        current_streak=dto.current_streak,
        longest_streak=dto.longest_streak,
    )


@router.get(
    "/history",
    response_model=ProgressHistoryResponse,
    responses={**VALIDATION_RESPONSE},
)
async def get_history(
    user: CurrentUserDep,
    from_date: date | None = Query(default=None, alias="from"),
    to_date: date | None = Query(default=None, alias="to"),
    lesson_id: UUID | None = Query(default=None),
    use_case: GetProgressHistory = Depends(get_history_use_case),
) -> ProgressHistoryResponse:
    """Return daily UTC average scores over an optional date range or lesson."""
    dto = await use_case.execute(
        user_id=user.id,
        date_from=from_date,
        date_to=to_date,
        lesson_id=lesson_id,
    )
    return ProgressHistoryResponse(
        points=[
            ProgressPointResponse(
                date=p.date,
                average_score=p.average_score,
                attempts=p.attempts,
            )
            for p in dto.points
        ]
    )


@router.get(
    "/mistakes",
    response_model=MistakesReportResponse,
    responses={**VALIDATION_RESPONSE},
)
async def get_mistakes(
    user: CurrentUserDep,
    limit: int = Query(default=20, ge=1, le=100),
    error_type: MistakeErrorType | None = Query(default=None),
    use_case: GetMistakeStats = Depends(get_mistakes_use_case),
) -> MistakesReportResponse:
    """Return most frequently missed words and error-type breakdown."""
    dto = await use_case.execute(user_id=user.id, limit=limit, error_type=error_type)
    return MistakesReportResponse(
        mistakes=[
            MistakeStatResponse(
                word=m.word,
                count=m.count,
                top_error_type=m.top_error_type,
            )
            for m in dto.mistakes
        ],
        error_breakdown=dto.error_breakdown,
    )
