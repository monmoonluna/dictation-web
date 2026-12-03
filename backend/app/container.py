"""Composition root.

Every shared resource is resolved here and injected into the API layer, so
nothing in `domain/` or `application/` reaches for a global object.
"""

import asyncio
import functools
import weakref
from collections.abc import AsyncIterator

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.factory import MediaSourceFactory
from app.domain.ports.audio_processor import AudioProcessorPort
from app.domain.ports.media_source import ALLOWED_MEDIA_FORMATS
from app.domain.services.ingestion_template import (
    MediaIngestionTemplate,
    StandardMediaIngestion,
)
from app.domain.value_objects.source_type import SourceType
from app.infrastructure.adapters.ffmpeg_adapter import FFmpegAdapter
from app.infrastructure.adapters.sources.local_file_source import LocalFileSource
from app.infrastructure.config.settings import Settings, get_settings
from app.infrastructure.database.session import get_db

SettingsDep = Depends(get_settings)
DbSessionDep = Depends(get_db)


_FFMPEG_SEMAPHORES: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, dict[int, asyncio.Semaphore]
] = weakref.WeakKeyDictionary()


def _get_ffmpeg_semaphore(max_concurrency: int) -> asyncio.Semaphore:
    for existing_loop in list(_FFMPEG_SEMAPHORES):
        if existing_loop.is_closed():
            _FFMPEG_SEMAPHORES.pop(existing_loop, None)
    loop = asyncio.get_running_loop()
    per_loop = _FFMPEG_SEMAPHORES.setdefault(loop, {})
    semaphore = per_loop.get(max_concurrency)
    if semaphore is None:
        semaphore = asyncio.Semaphore(max_concurrency)
        per_loop[max_concurrency] = semaphore
    return semaphore


def get_audio_processor(settings: Settings = SettingsDep) -> AudioProcessorPort:
    """Return the default FFmpeg-backed AudioProcessorPort."""
    return FFmpegAdapter(
        timeout_seconds=settings.ffmpeg_timeout_seconds,
        queue_timeout_seconds=settings.ffmpeg_queue_timeout_seconds,
        semaphore_factory=functools.partial(
            _get_ffmpeg_semaphore,
            settings.ffmpeg_max_concurrency,
        ),
    )


AudioProcessorDep = Depends(get_audio_processor)


def get_media_source_factory(settings: Settings = SettingsDep) -> MediaSourceFactory:
    """Build a MediaSourceFactory with configured source builders."""
    factory = MediaSourceFactory()
    factory.register(
        SourceType.LOCAL_FILE,
        functools.partial(
            LocalFileSource,
            max_size_bytes=settings.max_upload_size_mb * 1024 * 1024,
        ),
    )
    return factory


MediaSourceFactoryDep = Depends(get_media_source_factory)


def get_media_ingestion(
    settings: Settings = SettingsDep,
    audio_processor: AudioProcessorPort = AudioProcessorDep,
) -> MediaIngestionTemplate:
    """Build the default MediaIngestionTemplate with configured upload limits."""
    return StandardMediaIngestion(
        audio_processor,
        max_size_bytes=settings.max_upload_size_mb * 1024 * 1024,
        allowed_formats=ALLOWED_MEDIA_FORMATS,
        max_duration_seconds=settings.max_media_duration_seconds,
    )


MediaIngestionDep = Depends(get_media_ingestion)

__all__ = [
    "AsyncIterator",
    "AsyncSession",
    "AudioProcessorDep",
    "AudioProcessorPort",
    "DbSessionDep",
    "MediaIngestionDep",
    "MediaIngestionTemplate",
    "MediaSourceFactory",
    "MediaSourceFactoryDep",
    "Settings",
    "SettingsDep",
    "get_audio_processor",
    "get_db",
    "get_media_ingestion",
    "get_media_source_factory",
    "get_settings",
]
