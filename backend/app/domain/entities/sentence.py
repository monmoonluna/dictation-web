"""Sentence entity: one spoken line of a lesson, with its timestamps.

Plain Python on purpose: no SQLAlchemy here. The repository translates
between this entity and `SentenceModel`, which is what keeps the domain
independent of the database.

A sentence has no id of its own. It only exists inside a lesson, so it is
identified by `(lesson_id, index)` -- see `SentenceModel`.
"""

from dataclasses import dataclass

from app.domain.exceptions import InvalidSentenceError


@dataclass
class Sentence:
    index: int
    text: str
    start_seconds: float
    end_seconds: float

    def __post_init__(self) -> None:
        if self.index < 0:
            raise InvalidSentenceError("Sentence index cannot be negative")
        if not self.text.strip():
            raise InvalidSentenceError("Sentence text cannot be empty")
        if self.start_seconds < 0:
            raise InvalidSentenceError("Sentence cannot start before the recording")
        if self.end_seconds < self.start_seconds:
            raise InvalidSentenceError("Sentence cannot end before it starts")

    @property
    def duration_seconds(self) -> float:
        return self.end_seconds - self.start_seconds
