"""The composition root must actually hand out a decorated transcriber.

Nothing calls `dependencies/transcription.py` until the lesson endpoints land,
so without this test a broken import there would sit unnoticed for a week.
"""

from app.api.dependencies.transcription import (
    get_base_transcriber,
    get_cache,
    get_transcriber,
)
from app.domain.ports.transcriber import TranscriberPort
from app.infrastructure.ai.cached_transcriber import CachedTranscriber
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.cache.in_memory_cache import InMemoryCache
from app.infrastructure.cache.redis_cache import RedisCache
from app.infrastructure.config.settings import get_settings


def test_the_base_transcriber_is_a_port_implementation() -> None:
    assert isinstance(get_base_transcriber(get_settings()), TranscriberPort)


def test_callers_receive_the_cached_decorator() -> None:
    transcriber = get_transcriber(
        inner=FakeTranscriber(),
        cache=InMemoryCache(),
        settings=get_settings(),
    )

    assert isinstance(transcriber, CachedTranscriber)
    assert isinstance(transcriber, TranscriberPort)


def test_the_ttl_comes_from_settings() -> None:
    settings = get_settings()
    transcriber = get_transcriber(FakeTranscriber(), InMemoryCache(), settings)

    assert transcriber._ttl == settings.transcript_cache_ttl_seconds


def test_the_redis_cache_is_used_in_production_wiring() -> None:
    """`get_cache` must not quietly fall back to the in-memory cache: two API
    workers would then each keep their own transcripts."""

    class FakeRedis:
        pass

    assert isinstance(get_cache(FakeRedis()), RedisCache)
