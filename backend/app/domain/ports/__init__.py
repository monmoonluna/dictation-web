"""Shared ports. Import from here so call sites stay stable."""

from app.domain.ports.audio_processor import AudioProcessorPort, ProcessedAudio
from app.domain.ports.media_source import MediaFile, MediaMetadata, MediaSource
from app.domain.ports.repository import BaseRepository
from app.domain.ports.scoring_strategy import ScoringResult, ScoringStrategy
from app.domain.ports.transcriber import (
    TranscriberPort,
    TranscriptionOptions,
    TranscriptionResult,
    TranscriptSegment,
)

__all__ = [
    "AudioProcessorPort",
    "BaseRepository",
    "MediaFile",
    "MediaMetadata",
    "MediaSource",
    "ProcessedAudio",
    "ScoringResult",
    "ScoringStrategy",
    "TranscriberPort",
    "TranscriptSegment",
    "TranscriptionOptions",
    "TranscriptionResult",
]
