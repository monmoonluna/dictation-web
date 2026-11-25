"""Request and response schemas for media ingestion."""
from __future__ import annotations

from pydantic import BaseModel, Field

from app.application.use_cases.ingest_media import IngestionResult


class UrlIngestionRequest(BaseModel):
    """Payload for ingesting media from a remote URL (e.g., YouTube)."""

    url: str = Field(..., min_length=1, description="Remote media URL")
    kind: str = Field(default="youtube", min_length=1, description="Registered source kind")
    language: str = Field(default="en", min_length=2, max_length=10)


class MediaMetadataSchema(BaseModel):
    """Validated media metadata summary."""

    duration_seconds: float
    size_bytes: int
    format: str


class CaptionSegmentSchema(BaseModel):
    """Single timed caption segment."""

    text: str
    start_seconds: float
    end_seconds: float


class IngestionResponse(BaseModel):
    """API response returned when media ingestion is accepted."""

    job_id: str
    status: str
    source_kind: str
    content_hash: str
    is_duplicate: bool
    has_captions: bool
    requires_stt: bool
    metadata: MediaMetadataSchema
    caption_segments: list[CaptionSegmentSchema] = Field(default_factory=list)

    @classmethod
    def from_result(cls, result: IngestionResult) -> IngestionResponse:
        segments = (
            [
                CaptionSegmentSchema(
                    text=seg.text,
                    start_seconds=seg.start_seconds,
                    end_seconds=seg.end_seconds,
                )
                for seg in result.captions.segments
            ]
            if result.captions is not None
            else []
        )
        return cls(
            job_id=result.job_id,
            status=result.status,
            source_kind=result.source_kind,
            content_hash=result.content_hash,
            is_duplicate=result.is_duplicate,
            has_captions=result.has_captions,
            requires_stt=result.requires_stt,
            metadata=MediaMetadataSchema(
                duration_seconds=result.metadata.duration_seconds,
                size_bytes=result.metadata.size_bytes,
                format=result.metadata.format,
            ),
            caption_segments=segments,
        )
