"""Shared ports. Import from here so call sites stay stable."""

from app.domain.ports.attempt_repository import AttemptRepository
from app.domain.ports.audio_processor import AudioProcessorPort, ProcessedAudio
from app.domain.ports.cache import CachePort
from app.domain.ports.caption import CaptionPort, CaptionSegment, CaptionTrack
from app.domain.ports.downloader import DownloaderPort
from app.domain.ports.media_source import MediaFile, MediaMetadata, MediaSource
from app.domain.ports.password_hasher import PasswordHasher
from app.domain.ports.practice_session_repository import PracticeSessionRepository
from app.domain.ports.repository import BaseRepository
from app.domain.ports.scoring_strategy import ScoringResult, ScoringStrategy
from app.domain.ports.sentence_reader import SentenceReader
from app.domain.ports.stats_repository import StatsRepository
from app.domain.ports.token_service import TokenClaims, TokenService, TokenType
from app.domain.ports.transcriber import (
    TranscriberPort,
    TranscriptionOptions,
    TranscriptionResult,
    TranscriptSegment,
    TranscriptWord,
)

__all__ = [
    "AttemptRepository",
    "AudioProcessorPort",
    "BaseRepository",
    "CachePort",
    "CaptionPort",
    "CaptionSegment",
    "CaptionTrack",
    "DownloaderPort",
    "MediaFile",
    "MediaMetadata",
    "MediaSource",
    "PasswordHasher",
    "PracticeSessionRepository",
    "ProcessedAudio",
    "ScoringResult",
    "ScoringStrategy",
    "SentenceReader",
    "StatsRepository",
    "TokenClaims",
    "TokenService",
    "TokenType",
    "TranscriberPort",
    "TranscriptSegment",
    "TranscriptWord",
    "TranscriptionOptions",
    "TranscriptionResult",
]
