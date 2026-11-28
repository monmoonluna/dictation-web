"""Shared ports. Import from here so call sites stay stable."""

from app.domain.ports.attempt_repository import AttemptRepository
from app.domain.ports.media_source import MediaFile, MediaMetadata, MediaSource
from app.domain.ports.practice_session_repository import PracticeSessionRepository
from app.domain.ports.repository import BaseRepository
from app.domain.ports.scoring_strategy import ScoringResult, ScoringStrategy
from app.domain.ports.sentence_reader import SentenceReader
from app.domain.ports.stats_repository import StatsRepository
from app.domain.ports.transcriber import (
    TranscriberPort,
    TranscriptionOptions,
    TranscriptionResult,
    TranscriptSegment,
)

__all__ = [
    "AttemptRepository",
    "BaseRepository",
    "MediaFile",
    "MediaMetadata",
    "MediaSource",
    "PracticeSessionRepository",
    "ScoringResult",
    "ScoringStrategy",
    "SentenceReader",
    "StatsRepository",
    "TranscriberPort",
    "TranscriptSegment",
    "TranscriptionOptions",
    "TranscriptionResult",
]
