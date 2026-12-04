"""Pydantic response schemas for statistics endpoints."""

from datetime import date

from pydantic import BaseModel


class OverviewStatsResponse(BaseModel):
    """Response for GET /stats/overview."""

    total_attempts: int
    skipped_count: int
    average_score: float
    best_score: float
    total_sessions: int
    finished_sessions: int
    current_streak: int
    longest_streak: int


class ProgressPointResponse(BaseModel):
    """Single daily progress data point."""

    date: date
    average_score: float
    attempts: int


class ProgressHistoryResponse(BaseModel):
    """Response for GET /stats/history."""

    points: list[ProgressPointResponse]


class MistakeStatResponse(BaseModel):
    """Single frequently missed word entry."""

    word: str
    count: int
    top_error_type: str


class MistakesReportResponse(BaseModel):
    """Response for GET /stats/mistakes."""

    mistakes: list[MistakeStatResponse]
    error_breakdown: dict[str, int]
