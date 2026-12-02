"""Composition root.

Every shared resource is resolved here and injected into the API layer, so
nothing in `domain/` or `application/` reaches for a global object.
"""

import functools
from collections.abc import AsyncIterator

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.factory import MediaSourceFactory
from app.domain.value_objects.source_type import SourceType
from app.infrastructure.adapters.sources.local_file_source import LocalFileSource
from app.infrastructure.config.settings import Settings, get_settings
from app.infrastructure.database.session import get_db

SettingsDep = Depends(get_settings)
DbSessionDep = Depends(get_db)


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

__all__ = [
    "AsyncIterator",
    "AsyncSession",
    "DbSessionDep",
    "MediaSourceFactory",
    "MediaSourceFactoryDep",
    "Settings",
    "SettingsDep",
    "get_db",
    "get_media_source_factory",
    "get_settings",
]
