"""Composition root for the lesson/transcription side.

This is the one file that decides which concrete transcriber runs. Swapping
`FakeTranscriber` for C's Whisper adapter is a one-line change here and
nothing above it moves -- that is the payoff of depending on `TranscriberPort`.
"""

from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.ports.cache import CachePort
from app.domain.ports.transcriber import TranscriberPort
from app.domain.repositories.lesson_repository import LessonRepository
from app.infrastructure.ai.cached_transcriber import CachedTranscriber
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.cache.redis_cache import RedisCache
from app.infrastructure.config.settings import Settings, get_settings
from app.infrastructure.database.repositories.sqlalchemy_lesson_repository import (
    SqlAlchemyLessonRepository,
)
from app.infrastructure.database.session import get_db
from app.infrastructure.messaging.queue_client import get_queue_client


def get_lesson_repository(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> LessonRepository:
    return SqlAlchemyLessonRepository(session)


def get_cache(client: Annotated[Redis, Depends(get_queue_client)]) -> CachePort:
    return RedisCache(client)


def get_base_transcriber(settings: Annotated[Settings, Depends(get_settings)]) -> TranscriberPort:
    """Undecorated transcriber.

    Only `fake` exists today; when C lands the Whisper adapter, add the branch
    here and `TRANSCRIBER_PROVIDER=whisper` switches the whole app over.
    """
    del settings  # the provider choice is read here once C's adapter exists
    return FakeTranscriber()


def get_transcriber(
    inner: Annotated[TranscriberPort, Depends(get_base_transcriber)],
    cache: Annotated[CachePort, Depends(get_cache)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TranscriberPort:
    """The decorated transcriber every caller receives.

    The cache sits on the outside, so a hit never reaches the inner
    transcriber at all.
    """
    return CachedTranscriber(inner, cache, ttl_seconds=settings.transcript_cache_ttl_seconds)


LessonRepositoryDep = Annotated[LessonRepository, Depends(get_lesson_repository)]
CacheDep = Annotated[CachePort, Depends(get_cache)]
TranscriberDep = Annotated[TranscriberPort, Depends(get_transcriber)]
