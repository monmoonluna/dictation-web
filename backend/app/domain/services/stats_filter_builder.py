"""Builder pattern for constructing validated StatsFilter objects."""

from datetime import date
from typing import Self
from uuid import UUID

from app.domain.exceptions.practice_errors import InvalidStatsFilterError
from app.domain.value_objects.stats import StatsFilter
from app.domain.value_objects.word_diff import WordOp

MIN_LIMIT = 1
MAX_LIMIT = 100


class StatsFilterBuilder:
    """Step-by-step builder for StatsFilter."""

    def __init__(self) -> None:
        self._user_id: UUID | None = None
        self._date_from: date | None = None
        self._date_to: date | None = None
        self._lesson_id: UUID | None = None
        self._error_type: WordOp | None = None
        self._limit: int = 20

    def for_user(self, user_id: UUID) -> Self:
        """Set the target user id (required)."""
        self._user_id = user_id
        return self

    def between(self, date_from: date | None, date_to: date | None) -> Self:
        """Restrict statistics to an inclusive UTC date range."""
        self._date_from = date_from
        self._date_to = date_to
        return self

    def for_lesson(self, lesson_id: UUID | None) -> Self:
        """Restrict statistics to a specific lesson."""
        self._lesson_id = lesson_id
        return self

    def error_type(self, op: WordOp | str | None) -> Self:
        """Filter mistakes by error operation (wrong, missing, extra)."""
        if op is None:
            self._error_type = None
        elif isinstance(op, WordOp):
            self._error_type = op
        else:
            try:
                self._error_type = WordOp(op)
            except ValueError as exc:
                raise InvalidStatsFilterError(f"Invalid error_type: {op}") from exc
        if self._error_type == WordOp.CORRECT:
            raise InvalidStatsFilterError("error_type cannot be 'correct' for mistake stats.")
        return self

    def limit(self, value: int) -> Self:
        """Set maximum number of mistake rows returned (1..100)."""
        self._limit = value
        return self

    def reset(self) -> Self:
        """Reset builder state for reuse."""
        self._user_id = None
        self._date_from = None
        self._date_to = None
        self._lesson_id = None
        self._error_type = None
        self._limit = 20
        return self

    def build(self) -> StatsFilter:
        """Validate constraints and return an immutable StatsFilter."""
        if self._user_id is None:
            raise InvalidStatsFilterError("user_id is required to build StatsFilter.")
        if (
            self._date_from is not None
            and self._date_to is not None
            and self._date_from > self._date_to
        ):
            raise InvalidStatsFilterError("'from' date must be on or before 'to' date.")
        if not (MIN_LIMIT <= self._limit <= MAX_LIMIT):
            raise InvalidStatsFilterError(
                f"limit must be between {MIN_LIMIT} and {MAX_LIMIT} (got {self._limit})."
            )

        return StatsFilter(
            user_id=self._user_id,
            date_from=self._date_from,
            date_to=self._date_to,
            lesson_id=self._lesson_id,
            error_type=self._error_type,
            limit=self._limit,
        )
