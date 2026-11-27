"""ReferenceSentence value object representing a sentence from a lesson."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class ReferenceSentence:
    """Immutable view of a lesson sentence needed for practice and scoring."""

    id: UUID
    lesson_id: UUID
    text: str
    start_seconds: float
    end_seconds: float
