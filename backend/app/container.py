"""Composition root.

Every shared resource is resolved here and injected into the API layer, so
nothing in `domain/` or `application/` reaches for a global object.
"""

import functools
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.factory import MediaSourceFactory
from app.application.ports.media_storage import MediaStoragePort
from app.domain.ports.audio_processor import AudioProcessorPort
from app.domain.ports.caption import CaptionPort
from app.domain.ports.downloader import DownloaderPort
from app.domain.ports.media_source import ALLOWED_MEDIA_FORMATS
from app.domain.services.ingestion_template import (
    MediaIngestionTemplate,
    StandardMediaIngestion,
)
from app.domain.value_objects.source_type import SourceType
from app.infrastructure.adapters._ytdlp_runner import DEFAULT_YTDLP_MAX_CONCURRENCY
from app.infrastructure.adapters.caption_adapter import CaptionAdapter
from app.infrastructure.adapters.ffmpeg_adapter import FFmpegAdapter, LoopSemaphoreRegistry
from app.infrastructure.adapters.sources.local_file_source import LocalFileSource
from app.infrastructure.adapters.sources.podcast_source import PodcastSource
from app.infrastructure.adapters.sources.youtube_source import YouTubeSource
from app.infrastructure.adapters.ytdlp_adapter import YtDlpAdapter
from app.infrastructure.config.settings import Settings, get_settings
from app.infrastructure.database.session import get_db
from app.infrastructure.storage.local_media_storage import LocalMediaStorage

SettingsDep = Depends(get_settings)
DbSessionDep = Depends(get_db)

_FFMPEG_SEMAPHORES = LoopSemaphoreRegistry()
_YTDLP_SEMAPHORES = LoopSemaphoreRegistry()


def get_audio_processor(settings: Settings = SettingsDep) -> AudioProcessorPort:
    """Return the default FFmpeg-backed AudioProcessorPort."""
    return FFmpegAdapter(
        timeout_seconds=settings.ffmpeg_timeout_seconds,
        queue_timeout_seconds=settings.ffmpeg_queue_timeout_seconds,
        semaphore_factory=functools.partial(
            _FFMPEG_SEMAPHORES.get,
            settings.ffmpeg_max_concurrency,
        ),
    )


AudioProcessorDep = Depends(get_audio_processor)


def get_downloader(settings: Settings = SettingsDep) -> DownloaderPort:
    """Return the default yt-dlp DownloaderPort with configured max download size."""
    resolved_settings = settings if isinstance(settings, Settings) else get_settings()
    return YtDlpAdapter(
        max_size_bytes=resolved_settings.max_upload_size_mb * 1024 * 1024,
        semaphore_factory=functools.partial(
            _YTDLP_SEMAPHORES.get,
            DEFAULT_YTDLP_MAX_CONCURRENCY,
        ),
    )


DownloaderDep = Depends(get_downloader)


def get_caption_port() -> CaptionPort:
    """Return the default WebVTT CaptionPort."""
    return CaptionAdapter(
        semaphore_factory=functools.partial(
            _YTDLP_SEMAPHORES.get,
            DEFAULT_YTDLP_MAX_CONCURRENCY,
        ),
    )


CaptionPortDep = Depends(get_caption_port)


def get_media_source_factory(
    settings: Settings = SettingsDep,
    downloader: DownloaderPort = DownloaderDep,
    caption_port: CaptionPort = CaptionPortDep,
) -> MediaSourceFactory:
    """Build a MediaSourceFactory with configured source builders."""
    resolved_downloader = (
        downloader if isinstance(downloader, DownloaderPort) else get_downloader(settings)
    )
    resolved_caption_port = (
        caption_port if isinstance(caption_port, CaptionPort) else get_caption_port()
    )
    factory = MediaSourceFactory()
    factory.register(
        SourceType.LOCAL_FILE,
        functools.partial(
            LocalFileSource,
            max_size_bytes=settings.max_upload_size_mb * 1024 * 1024,
        ),
    )
    factory.register(
        SourceType.YOUTUBE,
        functools.partial(
            YouTubeSource,
            downloader=resolved_downloader,
            caption_port=resolved_caption_port,
        ),
    )
    factory.register(
        SourceType.PODCAST,
        functools.partial(
            PodcastSource,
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


def get_media_storage(settings: Settings = SettingsDep) -> MediaStoragePort:
    """Return the configured media storage adapter for uploaded files."""
    resolved_settings = settings if isinstance(settings, Settings) else get_settings()
    return LocalMediaStorage(Path(resolved_settings.media_storage_path))


MediaStorageDep = Depends(get_media_storage)

__all__ = [
    "AsyncIterator",
    "AsyncSession",
    "AudioProcessorDep",
    "AudioProcessorPort",
    "CaptionPort",
    "CaptionPortDep",
    "DbSessionDep",
    "DownloaderDep",
    "DownloaderPort",
    "MediaIngestionDep",
    "MediaIngestionTemplate",
    "MediaSourceFactory",
    "MediaSourceFactoryDep",
    "MediaStorageDep",
    "MediaStoragePort",
    "Settings",
    "SettingsDep",
    "get_audio_processor",
    "get_caption_port",
    "get_db",
    "get_downloader",
    "get_media_ingestion",
    "get_media_source_factory",
    "get_media_storage",
    "get_settings",
]
