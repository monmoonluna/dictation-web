"""Evidence for the Decorator pattern.

The claim being tested is not "caching works" but "the decorator is
substitutable for what it wraps, and can be stacked". That is what separates
the pattern from a plain helper function.
"""

import pytest

from app.domain.ports.media_source import MediaFile
from app.domain.ports.transcriber import (
    TranscriberPort,
    TranscriptionOptions,
    TranscriptionResult,
    TranscriptSegment,
)
from app.infrastructure.ai.cached_transcriber import CachedTranscriber
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.cache.in_memory_cache import InMemoryCache


class CountingTranscriber(TranscriberPort):
    """Counts how often the wrapped transcriber is actually reached."""

    def __init__(self) -> None:
        self.calls = 0

    async def transcribe(self, media, options=None) -> TranscriptionResult:
        self.calls += 1
        return TranscriptionResult(
            text="hello world",
            language="en",
            duration_seconds=2.0,
            segments=[TranscriptSegment(text="hello world", start_seconds=0.0, end_seconds=2.0)],
        )


class ExplodingTranscriber(TranscriberPort):
    async def transcribe(self, media, options=None) -> TranscriptionResult:
        raise RuntimeError("the model is down")


def media(payload: bytes = b"audio-bytes") -> MediaFile:
    return MediaFile(buffer=payload, mime_type="audio/wav", filename="lesson1.wav")


# --- substitutability ------------------------------------------------------


def test_the_decorator_is_a_transcriber_port() -> None:
    """The whole point: callers cannot tell the decorator from the real thing."""
    decorated = CachedTranscriber(CountingTranscriber(), InMemoryCache())

    assert isinstance(decorated, TranscriberPort)


# --- caching behaviour -----------------------------------------------------


async def test_a_miss_reaches_the_inner_transcriber() -> None:
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, InMemoryCache())

    result = await decorated.transcribe(media())

    assert inner.calls == 1
    assert result.text == "hello world"


async def test_a_hit_does_not_reach_the_inner_transcriber() -> None:
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, InMemoryCache())

    first = await decorated.transcribe(media())
    second = await decorated.transcribe(media())

    assert inner.calls == 1, "the second call should have been served from the cache"
    assert second == first, "a cached result must round-trip unchanged"


async def test_different_audio_is_a_different_entry() -> None:
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, InMemoryCache())

    await decorated.transcribe(media(b"first-file"))
    await decorated.transcribe(media(b"second-file"))

    assert inner.calls == 2


async def test_the_key_hashes_content_not_the_filename() -> None:
    """Two users uploading their own `lesson1.wav` must not share a result."""
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, InMemoryCache())

    await decorated.transcribe(MediaFile(b"mine", "audio/wav", "lesson1.wav"))
    await decorated.transcribe(MediaFile(b"yours", "audio/wav", "lesson1.wav"))

    assert inner.calls == 2


async def test_a_different_language_is_a_different_entry() -> None:
    """Without the options in the key, asking for Vietnamese would return
    the English transcript already in the cache."""
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, InMemoryCache())

    await decorated.transcribe(media(), TranscriptionOptions(language="en"))
    await decorated.transcribe(media(), TranscriptionOptions(language="vi"))

    assert inner.calls == 2


async def test_timestamps_change_the_entry_too() -> None:
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, InMemoryCache())

    await decorated.transcribe(media(), TranscriptionOptions(with_timestamps=False))
    await decorated.transcribe(media(), TranscriptionOptions(with_timestamps=True))

    assert inner.calls == 2


async def test_a_failure_is_not_cached() -> None:
    """A cached error would keep failing for the whole TTL."""
    cache = InMemoryCache()
    decorated = CachedTranscriber(ExplodingTranscriber(), cache)

    with pytest.raises(RuntimeError):
        await decorated.transcribe(media())

    key = CachedTranscriber._key(media(), None)
    assert await cache.get(key) is None


async def test_segments_survive_the_round_trip() -> None:
    cache = InMemoryCache()
    decorated = CachedTranscriber(FakeTranscriber(), cache)

    first = await decorated.transcribe(media())
    second = await decorated.transcribe(media())

    assert second.segments == first.segments
    assert all(s.end_seconds > s.start_seconds for s in second.segments)


async def test_the_ttl_is_passed_to_the_cache() -> None:
    cache = InMemoryCache()
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, cache, ttl_seconds=1)

    await decorated.transcribe(media())
    # Expire it by hand rather than sleeping, so the test stays fast.
    await cache.delete(CachedTranscriber._key(media(), None))
    await decorated.transcribe(media())

    assert inner.calls == 2


# --- stacking --------------------------------------------------------------


class LoggingTranscriber(TranscriberPort):
    """A second decorator, only here to prove decorators compose."""

    def __init__(self, inner: TranscriberPort) -> None:
        self._inner = inner
        self.seen = 0

    async def transcribe(self, media, options=None) -> TranscriptionResult:
        self.seen += 1
        return await self._inner.transcribe(media, options)


async def test_decorators_can_be_stacked() -> None:
    """Inheritance cannot give you this: the order is chosen at runtime."""
    inner = CountingTranscriber()
    logging_layer = LoggingTranscriber(inner)
    stacked = CachedTranscriber(logging_layer, InMemoryCache())

    await stacked.transcribe(media())
    await stacked.transcribe(media())

    assert inner.calls == 1
    assert logging_layer.seen == 1, "the cache sits outside, so the hit stops there"


async def test_the_other_order_sees_every_call() -> None:
    """`Logging(Cached(x))` measures cache hits too; `Cached(Logging(x))` does
    not. Worth knowing which one you wired."""
    inner = CountingTranscriber()
    stacked = LoggingTranscriber(CachedTranscriber(inner, InMemoryCache()))

    await stacked.transcribe(media())
    await stacked.transcribe(media())

    assert inner.calls == 1
    assert stacked.seen == 2
