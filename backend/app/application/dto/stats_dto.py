"""Application DTOs for statistics use cases."""

from dataclasses import dataclass

from app.domain.value_objects.stats import MistakeStat, ProgressPoint


@dataclass(frozen=True)
class OverviewStatsDTO:
    """Output of GetOverviewStats use case."""

    total_attempts: int
    skipped_count: int
    average_score: float
    best_score: float
    total_sessions: int
    finished_sessions: int
    current_streak: int
    longest_streak: int


@dataclass(frozen=True)
class ProgressHistoryDTO:
    """Output of GetProgressHistory use case."""

    points: list[ProgressPoint]


@dataclass(frozen=True)
class MistakesReportDTO:
    """Output of GetMistakeStats use case."""

    mistakes: list[MistakeStat]
    error_breakdown: dict[str, int]
