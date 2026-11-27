"""Attempt domain entity."""

from dataclasses import dataclass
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
    """Represents a single attempt on a sentence within a practice session."""

    id: UUID
    session_id: UUID
    user_id: UUID
    sentence_id: UUID
    reference_text: str
    typed_text: str
    score: float
    strategy_name: str
    status: AttemptStatus
    hints_used: int
    word_diff: list[WordDiffItem]
    created_at: datetime
