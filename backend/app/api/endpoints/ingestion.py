"""API router for media ingestion endpoints."""
from __future__ import annotations

from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.api.schemas.ingestion import IngestionResponse, UrlIngestionRequest
from app.application.factory import MediaSourceFactory
from app.application.use_cases.ingest_media import IngestMediaUseCase
from app.domain.exceptions import (
    AudioProcessingError,
    IngestionError,
    InvalidMediaError,
    MediaDownloadError,
    MediaDurationExceededError,
    MediaTooLargeError,
    UnsupportedMediaFormatError,
    UnsupportedSourceError,
)
from app.domain.services.ingestion_template import StandardMediaIngestion
from app.infrastructure.adapters.caption_adapter import CaptionAdapter
from app.infrastructure.adapters.ffmpeg_adapter import FFmpegAdapter
from app.infrastructure.adapters.sources.local_file_source import LocalFileSource
from app.infrastructure.adapters.sources.podcast_source import PodcastSource
from app.infrastructure.adapters.sources.youtube_source import YouTubeSource
from app.infrastructure.adapters.ytdlp_adapter import YtDlpAdapter

router = APIRouter(prefix="/ingestion", tags=["ingestion"])


@lru_cache
def get_default_ingest_use_case() -> IngestMediaUseCase:
    """Build the default ingestion use case with production adapters."""
    factory = MediaSourceFactory()
    factory.register("local", LocalFileSource)
    downloader = YtDlpAdapter()
    caption_adapter = CaptionAdapter()
    factory.register(
        "youtube",
        lambda url: YouTubeSource(url, downloader, caption_port=caption_adapter),
    )
    factory.register(
        "podcast",
        lambda url: PodcastSource(url, downloader),
    )
    pipeline = StandardMediaIngestion(FFmpegAdapter())
    return IngestMediaUseCase(factory, pipeline)


def _raise_http_for_ingestion_error(exc: IngestionError) -> None:
    if isinstance(exc, MediaTooLargeError):
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
        ) from exc
    if isinstance(exc, (UnsupportedMediaFormatError, UnsupportedSourceError)):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(exc),
        ) from exc
    if isinstance(exc, (MediaDurationExceededError, InvalidMediaError)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    if isinstance(exc, (MediaDownloadError, AudioProcessingError)):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=str(exc),
    ) from exc


@router.post(
    "/url",
    response_model=IngestionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def ingest_from_url(
    payload: UrlIngestionRequest,
    use_case: IngestMediaUseCase = Depends(get_default_ingest_use_case),
) -> IngestionResponse:
    """Ingest media from a remote URL (e.g., YouTube)."""
    try:
        result = await use_case.ingest_url(
            url=payload.url,
            kind=payload.kind,
            language=payload.language,
        )
    except IngestionError as exc:
        _raise_http_for_ingestion_error(exc)
    return IngestionResponse.from_result(result)


@router.post(
    "/upload",
    response_model=IngestionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def ingest_uploaded_file(
    request: Request,
    filename: str = Query(..., min_length=1, description="Original filename with extension"),
    duration_seconds: float = Query(default=0.0, ge=0.0),
    language: str = Query(default="en", min_length=2, max_length=10),
    use_case: IngestMediaUseCase = Depends(get_default_ingest_use_case),
) -> IngestionResponse:
    """Ingest a raw uploaded audio or video binary stream."""
    content = await request.body()
    try:
        result = await use_case.ingest_local_file(
            content=content,
            filename=filename,
            duration_seconds=duration_seconds,
            language=language,
        )
    except IngestionError as exc:
        _raise_http_for_ingestion_error(exc)
    return IngestionResponse.from_result(result)
