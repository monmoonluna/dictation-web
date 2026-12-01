"""Application DTOs for practice use cases."""

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from app.domain.entities.attempt import AttemptStatus
from app.domain.entities.practice_session import PracticeMode
from app.domain.value_objects.word_diff import WordDiffItem


@dataclass(frozen=True)
class SentencePromptDTO:
    """Sentence timing metadata exposed when starting a session (no reference text)."""

    index: int
    start_seconds: float
    end_seconds: float
    cloze_indexes: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class StartSessionResultDTO:
    """Output of StartSession use case."""

    session_id: UUID
    lesson_id: UUID
    mode: PracticeMode
    strategy: str
    started_at: datetime
    sentences: list[SentencePromptDTO]


@dataclass(frozen=True)
class SubmitAttemptResultDTO:
    """Output of SubmitAttempt use case."""

    attempt_id: UUID
    lesson_id: UUID | None
    sentence_index: int
    score: float
    score_percent: int
    strategy: str
    mode: str
    status: AttemptStatus
    word_diff: list[WordDiffItem]
    error_summary: dict[str, int]
    details: dict[str, float]
    cloze_indexes: list[int]
    hints_used: int
    created_at: datetime


@dataclass(frozen=True)
class LessonAttemptItemDTO:
    """Single attempt entry returned for GET /lessons/{id}/attempts."""

    attempt_id: UUID
    session_id: UUID | None
    sentence_index: int
    typed_text: str
    score: float
    score_percent: int
    strategy: str
    status: AttemptStatus
    word_diff: list[WordDiffItem]
    cloze_indexes: list[int]
    hints_used: int
    created_at: datetime


@dataclass(frozen=True)
class LessonAttemptsResultDTO:
    """Output of ListLessonAttempts use case."""

    lesson_id: UUID
    attempts: list[LessonAttemptItemDTO]
    total: int
    limit: int
    offset: int


@dataclass(frozen=True)
class SkipSentenceResultDTO:
    """Output of SkipSentence use case."""

    attempt_id: UUID
    sentence_index: int
    score: float
    status: AttemptStatus


@dataclass(frozen=True)
class HintResultDTO:
    """Output of GetHint use case."""

    level: int
    text: str
    hints_used: int


@dataclass(frozen=True)
class SentenceResultDTO:
    """Per-sentence summary in a session result."""

    sentence_index: int
    score: float
    status: AttemptStatus | None
    attempts: int
    word_diff: list[WordDiffItem]


@dataclass(frozen=True)
class SessionResultDTO:
    """Output of FinishSession and GetSessionResult use cases."""

    session_id: UUID
    lesson_id: UUID | None
    strategy: str
    total_score: float
    total_score_percent: int
    finished_at: datetime | None
    sentences: list[SentenceResultDTO]
    weakest_sentence_index: int | None
