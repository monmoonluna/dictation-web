"""Use case for ingesting media from a source and checking duplicates."""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.application.factory import MediaSourceFactory
from app.domain.exceptions import CaptionUnavailableError
from app.domain.ports.audio_processor import ProcessedAudio
from app.domain.ports.caption import CaptionTrack
from app.domain.ports.media_source import MediaFile, MediaMetadata, MediaSource
from app.domain.services.ingestion_template import MediaIngestionTemplate


@dataclass(frozen=True)
class IngestionResult:
    """Result returned by the media ingestion use case."""

    job_id: str
    status: str
    source_kind: str
    content_hash: str
    media: MediaFile
    metadata: MediaMetadata
    processed_audio: ProcessedAudio
    captions: CaptionTrack | None = None
    is_duplicate: bool = False

    @property
    def has_captions(self) -> bool:
        return self.captions is not None and len(self.captions.segments) > 0

    @property
    def requires_stt(self) -> bool:
        return not self.has_captions


class IngestMediaUseCase:
    """Orchestrate media source creation, caption lookup, ingestion, and deduplication."""

    def __init__(
        self,
        factory: MediaSourceFactory,
        pipeline: MediaIngestionTemplate,
        *,
        dedup_store: dict[str, IngestionResult] | None = None,
    ) -> None:
        self._factory = factory
        self._pipeline = pipeline
        self._dedup_store: dict[str, IngestionResult] = (
            dedup_store if dedup_store is not None else {}
        )

    async def execute(
        self,
        source: MediaSource,
        *,
        source_kind: str = "local",
        language: str = "en",
    ) -> IngestionResult:
        """Run the ingestion workflow on a constructed MediaSource."""
        ingested = await self._pipeline.ingest(source)

        existing = self._dedup_store.get(ingested.content_hash)
        if existing is not None:
            return IngestionResult(
                job_id=existing.job_id,
                status=existing.status,
                source_kind=source_kind,
                content_hash=existing.content_hash,
                media=existing.media,
                metadata=existing.metadata,
                processed_audio=existing.processed_audio,
                captions=existing.captions,
                is_duplicate=True,
            )

        captions: CaptionTrack | None = None
        get_captions_fn = getattr(source, "get_captions", None)
        if callable(get_captions_fn):
            try:
                captions = await get_captions_fn(language=language)
            except CaptionUnavailableError:
                captions = None

        result = IngestionResult(
            job_id=uuid.uuid4().hex,
            status="queued",
            source_kind=source_kind,
            content_hash=ingested.content_hash,
            media=ingested.media,
            metadata=ingested.metadata,
            processed_audio=ingested.processed_audio,
            captions=captions,
            is_duplicate=False,
        )
        self._dedup_store[ingested.content_hash] = result
        return result

    async def ingest_local_file(
        self,
        *,
        content: bytes,
        filename: str,
        duration_seconds: float = 0.0,
        language: str = "en",
    ) -> IngestionResult:
        """Create a local file source via the factory and ingest it."""
        source = self._factory.create(
            "local",
            content=content,
            filename=filename,
            duration_seconds=duration_seconds,
        )
        return await self.execute(source, source_kind="local", language=language)

    async def ingest_url(
        self,
        *,
        url: str,
        kind: str = "youtube",
        language: str = "en",
    ) -> IngestionResult:
        """Create a URL-based media source via the factory and ingest it."""
        normalized_kind = kind.strip().lower()
        source = self._factory.create(normalized_kind, url=url)
        return await self.execute(source, source_kind=normalized_kind, language=language)
