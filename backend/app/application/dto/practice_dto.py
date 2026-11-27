"""Application DTOs for practice use cases."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.domain.entities.attempt import AttemptStatus
from app.domain.entities.practice_session import PracticeMode
from app.domain.value_objects.word_diff import WordDiffItem


@dataclass(frozen=True)
class SentencePromptDTO:
    """Sentence timing metadata exposed when starting a session (no reference text)."""

    id: UUID
    start_seconds: float
    end_seconds: float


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
    sentence_id: UUID
    score: float
    score_percent: int
    strategy: str
    status: AttemptStatus
    word_diff: list[WordDiffItem]
    error_summary: dict[str, int]
    details: dict[str, float]
    hints_used: int


@dataclass(frozen=True)
class SkipSentenceResultDTO:
    """Output of SkipSentence use case."""

    attempt_id: UUID
    sentence_id: UUID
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

    sentence_id: UUID
    score: float
    status: AttemptStatus | None
    attempts: int
    word_diff: list[WordDiffItem]


@dataclass(frozen=True)
class SessionResultDTO:
    """Output of FinishSession and GetSessionResult use cases."""

    session_id: UUID
    lesson_id: UUID
    strategy: str
    total_score: float
    total_score_percent: int
    finished_at: datetime | None
    sentences: list[SentenceResultDTO]
    weakest_sentence_id: UUID | None
