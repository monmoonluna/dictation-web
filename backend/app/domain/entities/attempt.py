"""Attempt domain entity."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from app.domain.value_objects.word_diff import WordDiffItem


class AttemptStatus(StrEnum):
    """Outcome status of a sentence attempt."""

    SUBMITTED = "submitted"
    SKIPPED = "skipped"


@dataclass
class Attempt:
    """Represents a single attempt on a sentence within a lesson or practice session."""

    id: UUID
    session_id: UUID | None
    lesson_id: UUID | None
    user_id: UUID
    sentence_index: int
    reference_text: str
    typed_text: str
    score: float
    strategy_name: str
    status: AttemptStatus
    hints_used: int
    word_diff: list[WordDiffItem]
    created_at: datetime
    cloze_indexes: list[int] = field(default_factory=list)
