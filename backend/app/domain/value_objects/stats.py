"""Value objects for learner progress and mistake statistics."""

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from app.domain.value_objects.word_diff import WordOp


@dataclass(frozen=True)
class StatsFilter:
    """Validated filter parameters for statistics queries."""

    user_id: UUID
    date_from: date | None = None
    date_to: date | None = None
    lesson_id: UUID | None = None
    error_type: WordOp | None = None
    limit: int = 20


@dataclass(frozen=True)
class ProgressPoint:
    """Daily aggregated practice score and attempt count (UTC date)."""

    date: date
    average_score: float
    attempts: int


@dataclass(frozen=True)
class MistakeStat:
    """Frequently missed word with its most common error category."""

    word: str
    count: int
    top_error_type: str


@dataclass(frozen=True)
class OverviewStats:
    """Aggregated practice summary for a user (streaks populated by use case)."""

    total_attempts: int
    skipped_count: int
    average_score: float
    best_score: float
    total_sessions: int
    finished_sessions: int
    current_streak: int = 0
    longest_streak: int = 0
