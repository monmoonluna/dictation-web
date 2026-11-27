"""Pydantic request and response schemas for practice endpoints."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class StartSessionRequest(BaseModel):
    """Payload to start a new practice session."""

    lesson_id: UUID
    mode: str = "full"
    strategy: str = "word_by_word"
    difficulty: str | None = None


class SentencePromptResponse(BaseModel):
    """Sentence timing metadata returned when starting a session."""

    id: UUID
    start_seconds: float
    end_seconds: float


class StartSessionResponse(BaseModel):
    """Response for POST /practice/sessions."""

    session_id: UUID
    lesson_id: UUID
    mode: str
    strategy: str
    started_at: datetime
    sentences: list[SentencePromptResponse]


class SubmitAttemptRequest(BaseModel):
    """Payload to submit a typed sentence attempt."""

    sentence_id: UUID
    typed_text: str


class WordDiffItemResponse(BaseModel):
    """Single word-level alignment entry."""

    op: str
    expected: str | None
    actual: str | None
    position: int


class SubmitAttemptResponse(BaseModel):
    """Response for POST /practice/sessions/{id}/attempts."""

    attempt_id: UUID
    sentence_id: UUID
    score: float
    score_percent: int
    strategy: str
    status: str
    word_diff: list[WordDiffItemResponse]
    error_summary: dict[str, int]
    details: dict[str, float]
    hints_used: int


class SkipSentenceRequest(BaseModel):
    """Payload to skip a sentence."""

    sentence_id: UUID


class SkipSentenceResponse(BaseModel):
    """Response for POST /practice/sessions/{id}/skip."""

    attempt_id: UUID
    sentence_id: UUID
    score: float
    status: str


class HintResponse(BaseModel):
    """Response for GET /practice/sessions/{id}/hint."""

    level: int = Field(ge=1, le=3)
    text: str
    hints_used: int


class SentenceResultResponse(BaseModel):
    """Per-sentence summary in session result."""

    sentence_id: UUID
    score: float
    status: str | None
    attempts: int
    word_diff: list[WordDiffItemResponse]


class SessionResultResponse(BaseModel):
    """Response for finish and result endpoints."""

    session_id: UUID
    lesson_id: UUID
    strategy: str
    total_score: float
    total_score_percent: int
    finished_at: datetime | None
    sentences: list[SentenceResultResponse]
    weakest_sentence_id: UUID | None


class StrategiesResponse(BaseModel):
    """Response for GET /practice/strategies."""

    strategies: list[str]
    default: str = "word_by_word"
