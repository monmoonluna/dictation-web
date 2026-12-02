"""PracticeSession domain entity."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class PracticeMode(StrEnum):
    """Supported dictation practice modes."""

    FULL = "full"
    CLOZE = "cloze"


@dataclass
class PracticeSession:
    """Represents a learner's practice session for a lesson."""

    id: UUID
    user_id: UUID
    lesson_id: UUID | None
    mode: PracticeMode
    strategy_name: str
    difficulty: str | None
    started_at: datetime
    hint_counts: dict[int, int] = field(default_factory=dict)
    finished_at: datetime | None = None
    total_score: float | None = None
