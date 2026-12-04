"""Pydantic request and response schemas for practice endpoints."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.api.schemas.validation import (
    DifficultyText,
    ModeText,
    NulFreeText,
    SentenceIndex,
    StrategyText,
)
from app.domain.services.scoring import MAX_SCORING_CHARS


class StartSessionRequest(BaseModel):
    """Payload to start a new practice session."""

    lesson_id: UUID
    mode: ModeText = "full"
    strategy: StrategyText = "word_by_word"
    # Bounded like the column it is stored in, NUL included.
    difficulty: DifficultyText | None = None


class SentencePromptResponse(BaseModel):
    """Sentence timing metadata returned when starting a session."""

    index: int
    start_seconds: float
    end_seconds: float
    cloze_indexes: list[int] = Field(default_factory=list)


class StartSessionResponse(BaseModel):
    """Response for POST /practice/sessions."""

    session_id: UUID
    lesson_id: UUID
    mode: str
    strategy: str
    started_at: datetime
    sentences: list[SentencePromptResponse]


class SubmitAttemptRequest(BaseModel):
    """Payload to submit a typed sentence attempt within a session."""

    sentence_index: SentenceIndex
    typed_text: NulFreeText = Field(max_length=MAX_SCORING_CHARS)


class LessonAttemptRequest(BaseModel):
    """Payload for POST /lessons/{id}/attempts."""

    sentence_index: SentenceIndex
    typed_text: NulFreeText = Field(max_length=MAX_SCORING_CHARS)
    mode: ModeText = "full"
    strategy: StrategyText = "word_by_word"
    difficulty: DifficultyText | None = None
    session_id: UUID | None = None


class WordDiffItemResponse(BaseModel):
    """Single word-level alignment entry."""

    op: str
    expected: str | None
    actual: str | None
    position: int


class SubmitAttemptResponse(BaseModel):
    """Response for submitting a practice attempt."""

    attempt_id: UUID
    lesson_id: UUID | None
    sentence_index: int
    score: float
    score_percent: int
    strategy: str
    mode: str
    status: str
    word_diff: list[WordDiffItemResponse]
    error_summary: dict[str, int]
    details: dict[str, float]
    cloze_indexes: list[int]
    hints_used: int
    created_at: datetime


class LessonAttemptItemResponse(BaseModel):
    """Single attempt entry in GET /lessons/{id}/attempts."""

    attempt_id: UUID
    session_id: UUID | None
    sentence_index: int
    typed_text: str
    score: float
    score_percent: int
    strategy: str
    status: str
    word_diff: list[WordDiffItemResponse]
    cloze_indexes: list[int]
    hints_used: int
    created_at: datetime


class LessonAttemptsResponse(BaseModel):
    """Response for GET /lessons/{id}/attempts."""

    lesson_id: UUID
    attempts: list[LessonAttemptItemResponse]
    total: int
    limit: int
    offset: int


class SkipSentenceRequest(BaseModel):
    """Payload to skip a sentence."""

    sentence_index: SentenceIndex


class SkipSentenceResponse(BaseModel):
    """Response for POST /practice/sessions/{id}/skip."""

    attempt_id: UUID
    sentence_index: int
    score: float
    status: str


class HintResponse(BaseModel):
    """Response for GET /practice/sessions/{id}/hint."""

    level: int = Field(ge=1, le=3)
    text: str
    hints_used: int


class SentenceResultResponse(BaseModel):
    """Per-sentence summary in session result."""

    sentence_index: int
    score: float
    status: str | None
    attempts: int
    word_diff: list[WordDiffItemResponse]


class SessionResultResponse(BaseModel):
    """Response for finish and result endpoints."""

    session_id: UUID
    lesson_id: UUID | None
    strategy: str
    total_score: float
    total_score_percent: int
    finished_at: datetime | None
    sentences: list[SentenceResultResponse]
    weakest_sentence_index: int | None


class StrategiesResponse(BaseModel):
    """Response for GET /practice/strategies."""

    strategies: list[str]
    default: str = "word_by_word"
