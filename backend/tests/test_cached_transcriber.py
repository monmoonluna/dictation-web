"""Evidence for the Decorator pattern.

The claim being tested is not "caching works" but "the decorator is
substitutable for what it wraps, and can be stacked". That is what separates
the pattern from a plain helper function.
"""

import json
import logging

import pytest

from app.domain.ports.cache import CachePort
from app.domain.ports.media_source import MediaFile
from app.domain.ports.transcriber import (
    TranscriberPort,
    TranscriptionOptions,
    TranscriptionResult,
    TranscriptSegment,
    TranscriptWord,
)
from app.infrastructure.ai.cached_transcriber import CACHE_KEY_PREFIX, CachedTranscriber
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.cache.in_memory_cache import InMemoryCache


class CountingTranscriber(TranscriberPort):
    """Counts how often the wrapped transcriber is actually reached."""

    def __init__(self, fingerprint: str = "counting:v1") -> None:
        self.calls = 0
        self._fingerprint = fingerprint

    @property
    def fingerprint(self) -> str:
        return self._fingerprint

    async def transcribe(self, media, options=None, on_progress=None) -> TranscriptionResult:
        self.calls += 1
        return TranscriptionResult(
            text="hello world",
            language="en",
            duration_seconds=2.0,
            segments=[TranscriptSegment(text="hello world", start_seconds=0.0, end_seconds=2.0)],
        )


class BrokenCache(CachePort):
    """A cache that is down, the way Redis is down: every call raises.

    `read_only` reproduces a Redis replica or an out-of-memory instance, where
    reads work and only writes are refused.
    """

    def __init__(self, *, read_only: bool = False) -> None:
        self.entries: dict[str, str] = {}
        self._read_only = read_only

    async def get(self, key: str) -> str | None:
        if self._read_only:
            return self.entries.get(key)
        raise ConnectionError("redis is down")

    async def set(self, key: str, value: str, ttl_seconds: int | None = None) -> None:
        raise ConnectionError("READONLY you can't write against a read only replica")

    async def delete(self, key: str) -> None:
        raise ConnectionError("redis is down")


class ExplodingTranscriber(TranscriberPort):
    @property
    def fingerprint(self) -> str:
        return "exploding:v1"

    async def transcribe(self, media, options=None, on_progress=None) -> TranscriptionResult:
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


async def test_an_unspecified_language_is_not_the_same_entry_as_an_explicit_auto() -> None:
    """Issue #28, point 3: `None` and "auto" used to share one entry.

    They are different requests, and the transcriber answers them differently:
    `FakeTranscriber` echoes the requested language back into `result.language`,
    so a lesson asking for "auto" served the entry written for a lesson that
    asked for nothing would come back claiming "en"."""
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, InMemoryCache())

    await decorated.transcribe(media(), TranscriptionOptions(language=None))
    await decorated.transcribe(media(), TranscriptionOptions(language="auto"))

    assert inner.calls == 2


async def test_an_empty_language_shares_the_unspecified_entry() -> None:
    """Replaces an earlier assertion that `""`, `None` and "auto" were three
    separate entries.

    That was right while `""` could reach a transcriber: Whisper rejects it as
    an unsupported code, so it could not share `None`'s transcript. It no
    longer can -- `TranscriptionOptions` folds a blank language into `None` at
    the port boundary, so `""` and "no language asked for" are now literally
    the same request and sharing one entry is correct rather than a collision.

    "auto" keeps its own entry: it is a real string a caller may mean, and
    `lang=auto` is what keeps it from impersonating the unspecified case.
    """
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, InMemoryCache())

    await decorated.transcribe(media(), TranscriptionOptions(language=""))
    await decorated.transcribe(media(), TranscriptionOptions(language=None))
    await decorated.transcribe(media(), TranscriptionOptions(language="auto"))

    assert inner.calls == 2, '"" folds into None; "auto" is still its own entry'


async def test_no_language_string_can_impersonate_an_unspecified_language() -> None:
    """The original bug was a sentinel a caller could also pass as a value.

    Renaming the sentinel without tagging the real values would leave that
    trap in place, one string further along."""
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, InMemoryCache())

    await decorated.transcribe(media(), TranscriptionOptions(language=None))
    await decorated.transcribe(media(), TranscriptionOptions(language="detect"))

    assert inner.calls == 2


async def test_two_requests_that_really_match_still_share_an_entry() -> None:
    """The fix must not split entries that belong together: omitting the
    options at all is the same request as passing an unspecified language."""
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, InMemoryCache())

    first = await decorated.transcribe(media())
    second = await decorated.transcribe(media(), TranscriptionOptions(language=None))
    third = await decorated.transcribe(media(), TranscriptionOptions(language="auto"))
    fourth = await decorated.transcribe(media(), TranscriptionOptions(language="auto"))

    assert inner.calls == 2, "only the unspecified and the explicit-auto request should miss"
    assert second == first
    assert fourth == third


async def test_the_fake_does_not_echo_a_borrowed_language_back() -> None:
    """The concrete damage from point 3, through the real demo-mode wiring.

    With the three inputs collapsed, the "auto" lesson was served the ""
    lesson's entry and reported `language == "en"`."""
    decorated = CachedTranscriber(FakeTranscriber(), InMemoryCache())

    await decorated.transcribe(media(), TranscriptionOptions(language=""))
    result = await decorated.transcribe(media(), TranscriptionOptions(language="auto"))

    assert result.language == "auto"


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

    key = decorated._key(media(), None)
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
    await cache.delete(decorated._key(media(), None))
    await decorated.transcribe(media())

    assert inner.calls == 2


# --- stacking --------------------------------------------------------------


class LoggingTranscriber(TranscriberPort):
    """A second decorator, only here to prove decorators compose."""

    def __init__(self, inner: TranscriberPort) -> None:
        self._inner = inner
        self.seen = 0

    @property
    def fingerprint(self) -> str:
        """Forwards, like every decorator must."""
        return self._inner.fingerprint

    async def transcribe(self, media, options=None, on_progress=None) -> TranscriptionResult:
        self.seen += 1
        return await self._inner.transcribe(media, options, on_progress=on_progress)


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


# --- the fingerprint is part of the key -----------------------------------


async def test_a_different_transcriber_is_a_different_entry() -> None:
    """The bug this fixes: switching TRANSCRIBER_PROVIDER from fake to whisper
    kept serving the fake transcript until the TTL ran out."""
    cache = InMemoryCache()
    fake = CountingTranscriber("fake:v1")
    whisper = CountingTranscriber("whisper:base")

    await CachedTranscriber(fake, cache).transcribe(media())
    await CachedTranscriber(whisper, cache).transcribe(media())

    assert fake.calls == 1
    assert whisper.calls == 1, "the second transcriber must not read the first's entry"


async def test_a_different_model_is_a_different_entry() -> None:
    cache = InMemoryCache()
    base = CountingTranscriber("whisper:base")
    small = CountingTranscriber("whisper:small")

    await CachedTranscriber(base, cache).transcribe(media())
    await CachedTranscriber(small, cache).transcribe(media())

    assert base.calls == 1
    assert small.calls == 1


async def test_the_same_transcriber_still_shares_its_entry() -> None:
    """The fingerprint must not defeat caching between two instances of the
    same engine -- two API workers each build their own decorator."""
    cache = InMemoryCache()
    first = CountingTranscriber("whisper:base")
    second = CountingTranscriber("whisper:base")

    await CachedTranscriber(first, cache).transcribe(media())
    await CachedTranscriber(second, cache).transcribe(media())

    assert first.calls == 1
    assert second.calls == 0, "a shared Redis must serve the second worker from cache"


def test_the_key_carries_the_fingerprint() -> None:
    decorated = CachedTranscriber(CountingTranscriber("whisper:base"), InMemoryCache())

    assert ":whisper:base:" in decorated._key(media(), None)


def test_a_decorator_reports_the_engine_not_itself() -> None:
    """`Cached(Logging(whisper))` is still whisper as far as the key cares."""
    stacked = CachedTranscriber(
        LoggingTranscriber(CountingTranscriber("whisper:base")), InMemoryCache()
    )

    assert stacked.fingerprint == "whisper:base"


def test_the_fake_declares_a_versioned_fingerprint() -> None:
    assert FakeTranscriber().fingerprint == "fake:v1"


# --- an entry from an older schema is a miss, not a crash -----------------


async def test_an_entry_that_no_longer_fits_the_schema_is_recomputed() -> None:
    """When C adds `words` to TranscriptionResult, old entries lack the field.
    Accepting them would hand back a result with silently empty words."""
    cache = InMemoryCache()
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, cache)
    key = decorated._key(media(), None)

    await cache.set(key, '{"text": "old", "language": "en"}')
    result = await decorated.transcribe(media())

    assert inner.calls == 1, "the broken entry must be treated as a miss"
    assert result.text == "hello world"


async def test_an_unreadable_entry_is_recomputed() -> None:
    cache = InMemoryCache()
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, cache)

    await cache.set(decorated._key(media(), None), "not json at all")

    assert (await decorated.transcribe(media())).text == "hello world"
    assert inner.calls == 1


async def test_a_discarded_entry_is_overwritten_by_the_fresh_one() -> None:
    cache = InMemoryCache()
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, cache)
    await cache.set(decorated._key(media(), None), "not json at all")

    await decorated.transcribe(media())
    await decorated.transcribe(media())

    assert inner.calls == 1, "the second call reads the entry just written"


async def test_a_deeply_nested_entry_is_a_miss_not_a_failed_job() -> None:
    """`json.loads` raises RecursionError, not ValueError, on this input.

    200 KB of brackets in Redis is enough. Letting it out of `_read` fails the
    job as TRANSIENT, and because the entry is still there the retry reads it
    and fails the same way -- a poisoned key that costs every attempt.
    """
    cache = InMemoryCache()
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, cache)

    await cache.set(decorated._key(media(), None), "[" * 100_000 + "]" * 100_000)

    assert (await decorated.transcribe(media())).text == "hello world"
    assert inner.calls == 1, "the unparseable entry must be treated as a miss"


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param('{"duration_seconds": 1e999}', id="overflow-to-inf"),
        pytest.param('{"duration_seconds": -1e999}', id="overflow-to-minus-inf"),
        pytest.param('{"duration_seconds": Infinity}', id="bare-Infinity"),
        pytest.param('{"duration_seconds": NaN}', id="bare-NaN"),
        pytest.param('{"duration_seconds": "2.0"}', id="number-as-string"),
        pytest.param('{"duration_seconds": null}', id="null"),
        pytest.param('{"duration_seconds": true}', id="bool-is-not-a-number"),
    ],
)
async def test_a_duration_that_is_not_a_finite_number_is_a_miss(payload: str) -> None:
    """A wrong answer, not a stale one: these decode without raising.

    `inf` reaches the client as JSON no parser accepts, and `NaN` makes every
    comparison against it false, so a progress bar or a sentence split built on
    it misbehaves far from here. Recomputing is the cheap outcome.
    """
    cache = InMemoryCache()
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, cache)
    entry = json.loads('{"text": "x", "language": "en", "segments": []}')
    entry["duration_seconds"] = json.loads(payload)["duration_seconds"]
    await cache.set(decorated._key(media(), None), json.dumps(entry))

    result = await decorated.transcribe(media())

    assert inner.calls == 1, "the entry must be treated as a miss"
    assert result.duration_seconds == 2.0


@pytest.mark.parametrize(
    "field",
    ["start_seconds", "end_seconds"],
)
async def test_a_segment_timestamp_that_is_not_finite_is_a_miss(field: str) -> None:
    """The timestamps matter as much as the duration: C's practice player seeks
    on them, and `inf` there is a segment that never ends."""
    cache = InMemoryCache()
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, cache)
    segment = {"text": "hello", "start_seconds": 0.0, "end_seconds": 2.0}
    segment[field] = float("inf")
    await cache.set(
        decorated._key(media(), None),
        json.dumps({"text": "x", "language": "en", "duration_seconds": 2.0, "segments": [segment]}),
    )

    assert (await decorated.transcribe(media())).text == "hello world"
    assert inner.calls == 1


async def test_a_non_string_text_is_a_miss() -> None:
    cache = InMemoryCache()
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, cache)
    await cache.set(
        decorated._key(media(), None),
        json.dumps({"text": 42, "language": "en", "duration_seconds": 2.0, "segments": []}),
    )

    assert (await decorated.transcribe(media())).text == "hello world"
    assert inner.calls == 1


async def test_an_integer_too_large_for_a_float_is_a_miss() -> None:
    """`float()` raises OverflowError on it, which is an ArithmeticError.

    JSON integers have no width, so 400 digits of `9` is a valid document and
    400 bytes in Redis. Without the guard the conversion escapes `_read` and
    fails the job -- the same poisoned-key shape as the nesting case above,
    reached through the type check rather than through the parser.
    """
    cache = InMemoryCache()
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, cache)

    await cache.set(
        decorated._key(media(), None),
        '{"text": "x", "language": "en", "duration_seconds": ' + "9" * 400 + ', "segments": []}',
    )

    assert (await decorated.transcribe(media())).duration_seconds == 2.0
    assert inner.calls == 1, "the oversized entry must be treated as a miss"


@pytest.mark.parametrize(
    "field",
    ["duration_seconds", "start_seconds", "end_seconds"],
)
async def test_a_negative_number_of_seconds_is_a_miss(field: str) -> None:
    """No transcriber emits a negative duration, or a timestamp before the
    start of the audio, so an entry carrying one did not come from one."""
    cache = InMemoryCache()
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, cache)
    entry: dict[str, object] = {
        "text": "x",
        "language": "en",
        "duration_seconds": 2.0,
        "segments": [{"text": "hello", "start_seconds": 0.0, "end_seconds": 2.0}],
    }
    if field == "duration_seconds":
        entry[field] = -5
    else:
        entry["segments"][0][field] = -5.0  # type: ignore[index]
    await cache.set(decorated._key(media(), None), json.dumps(entry))

    assert (await decorated.transcribe(media())).text == "hello world"
    assert inner.calls == 1


async def test_a_segment_list_out_of_order_is_still_a_hit() -> None:
    """The guard rejects values that are impossible alone, not relationships
    between them: `TranscriptSegment` does not require end >= start, so a cache
    that did would refuse entries this class had written itself."""
    cache = InMemoryCache()
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, cache)
    await cache.set(
        decorated._key(media(), None),
        json.dumps(
            {
                "text": "x",
                "language": "en",
                "duration_seconds": 2.0,
                "segments": [
                    {
                        "text": "hello",
                        "start_seconds": 2.0,
                        "end_seconds": 1.0,
                        "words": [],
                    }
                ],
            }
        ),
    )

    assert (await decorated.transcribe(media())).text == "x"
    assert inner.calls == 0, "a decodable entry is a hit, odd ordering or not"


@pytest.mark.parametrize(
    "segments",
    [
        pytest.param({}, id="empty-object"),
        pytest.param({"a": 1}, id="object"),
        pytest.param("hello", id="string"),
        pytest.param(None, id="null"),
        pytest.param(3, id="number"),
    ],
)
async def test_segments_that_are_not_a_list_are_a_miss(segments: object) -> None:
    """`{}` is the one that bit: a dict iterates over its keys, so an empty
    object decoded into a result with no segments and was served as a hit --
    a plausible-looking answer, which is worse than a visibly broken one."""
    cache = InMemoryCache()
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, cache)
    await cache.set(
        decorated._key(media(), None),
        json.dumps({"text": "x", "language": "en", "duration_seconds": 2.0, "segments": segments}),
    )

    result = await decorated.transcribe(media())

    assert inner.calls == 1, "the entry must be treated as a miss"
    assert len(result.segments) == 1, "the recomputed result has its segments"


async def test_a_sound_entry_still_round_trips() -> None:
    """The guard rejects corrupt data, not the data this class itself writes."""
    cache = InMemoryCache()
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, cache)

    first = await decorated.transcribe(media())
    second = await decorated.transcribe(media())

    assert inner.calls == 1, "the second call must be a hit"
    assert second == first


# --- what the cache writes, the cache can read -----------------------------


class OddTranscriber(TranscriberPort):
    """A transcriber that emits a value outside the result contract.

    Stands in for a real adapter: `FakeTranscriber` never produces any of
    these, which is why the asymmetry below was invisible until the real
    Whisper adapter would have hit it.
    """

    def __init__(self, **overrides: object) -> None:
        self.calls = 0
        self._overrides = overrides

    @property
    def fingerprint(self) -> str:
        return "odd:v1"

    async def transcribe(self, media, options=None, on_progress=None) -> TranscriptionResult:
        self.calls += 1
        return TranscriptionResult(
            text="hello world",
            language=self._overrides.get("language", "en"),  # type: ignore[arg-type]
            duration_seconds=self._overrides.get("duration_seconds", 2.0),  # type: ignore[arg-type]
            segments=[
                TranscriptSegment(
                    text="hello world",
                    start_seconds=self._overrides.get("start_seconds", 0.0),  # type: ignore[arg-type]
                    end_seconds=2.0,
                )
            ],
        )


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"duration_seconds": float("inf")}, id="inf-duration"),
        pytest.param({"duration_seconds": float("nan")}, id="nan-duration"),
        pytest.param({"duration_seconds": -1.0}, id="negative-duration"),
        pytest.param({"start_seconds": -0.001}, id="negative-start"),
        pytest.param({"language": None}, id="null-language"),
    ],
)
async def test_a_result_the_cache_cannot_read_is_never_written(
    overrides: dict[str, object],
) -> None:
    """The write side applies the same checks as the read side.

    Otherwise the two disagree silently: `json.dumps` writes `inf` as the
    literal `Infinity`, so the entry was stored and then discarded by every
    later read. The cache never hit, and each request paid for a whole
    transcription -- strictly worse than not caching, because it also wrote.
    """
    cache = InMemoryCache()
    inner = OddTranscriber(**overrides)
    decorated = CachedTranscriber(inner, cache)

    for _ in range(3):
        await decorated.transcribe(media())

    assert inner.calls == 3, "an unstorable result cannot be served from cache"
    assert await cache.get(decorated._key(media(), None)) is None, (
        "nothing may be written that `_read` would throw away"
    )


async def test_the_odd_transcriber_is_cached_when_it_behaves() -> None:
    """Guards the test above: it must fail for the *overridden* value, not
    because `OddTranscriber` is unservable in general."""
    inner = OddTranscriber()
    decorated = CachedTranscriber(inner, InMemoryCache())

    for _ in range(3):
        await decorated.transcribe(media())

    assert inner.calls == 1


async def test_not_caching_an_odd_result_is_logged_with_the_field(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The warning has to name the field, or there is nothing to act on: the
    fix is to clamp the value in the transcriber, not to relax the cache."""
    decorated = CachedTranscriber(OddTranscriber(duration_seconds=-1.0), InMemoryCache())

    with caplog.at_level(logging.WARNING):
        await decorated.transcribe(media())

    assert "not caching" in caplog.text
    assert "duration_seconds" in caplog.text


# --- a broken cache must not break the job --------------------------------


async def test_a_failing_cache_read_is_a_miss_not_a_failure() -> None:
    """Redis being down must cost a recomputation, not the whole job.

    Before this, `get` raising failed the job before transcription even
    started -- for work the cache was never required to do.
    """
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, BrokenCache())

    result = await decorated.transcribe(media())

    assert inner.calls == 1
    assert result.text == "hello world"


async def test_a_failing_cache_write_still_returns_the_transcript() -> None:
    """The transcription has already succeeded; a refused write must not throw
    away minutes of Whisper output and mark the job FAILED."""
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, BrokenCache(read_only=True))

    result = await decorated.transcribe(media())

    assert result.text == "hello world"
    assert inner.calls == 1


async def test_a_failing_cache_write_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Silently dropping the write would hide a cache that caches nothing."""
    decorated = CachedTranscriber(CountingTranscriber(), BrokenCache(read_only=True))

    with caplog.at_level(logging.WARNING):
        await decorated.transcribe(media())

    assert any("cache write failed" in record.message for record in caplog.records)


async def test_a_failing_cache_read_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    decorated = CachedTranscriber(CountingTranscriber(), BrokenCache())

    with caplog.at_level(logging.WARNING):
        await decorated.transcribe(media())

    assert any("cache read failed" in record.message for record in caplog.records)


async def test_a_broken_cache_never_serves_a_stale_result() -> None:
    """Degrading to no cache must mean every call reaches the transcriber,
    not that one result is pinned forever."""
    inner = CountingTranscriber()
    decorated = CachedTranscriber(inner, BrokenCache())

    await decorated.transcribe(media())
    await decorated.transcribe(media())

    assert inner.calls == 2


# --- per-word timings survive the round trip -------------------------------


WORDS = (
    TranscriptWord(text="hello", start_seconds=0.0, end_seconds=0.5),
    TranscriptWord(text=" world", start_seconds=0.5, end_seconds=2.0),
)


class WordTranscriber(TranscriberPort):
    """A transcriber that reports word timings, as Whisper does with
    `word_timestamps=True`."""

    def __init__(self, words: tuple[TranscriptWord, ...] = WORDS) -> None:
        self.calls = 0
        self._words = words

    @property
    def fingerprint(self) -> str:
        return "words:v1"

    async def transcribe(self, media, options=None, on_progress=None) -> TranscriptionResult:
        self.calls += 1
        return TranscriptionResult(
            text="hello world",
            language="en",
            duration_seconds=2.0,
            segments=[
                TranscriptSegment(
                    text="hello world",
                    start_seconds=0.0,
                    end_seconds=2.0,
                    words=self._words,
                )
            ],
        )


async def test_words_round_trip_through_the_cache() -> None:
    """A hit has to carry the word timings, or M3 cannot split sentences on a
    cached transcript -- and a cached transcript is the common case."""
    inner = WordTranscriber()
    decorated = CachedTranscriber(inner, InMemoryCache())

    fresh = await decorated.transcribe(media())
    hit = await decorated.transcribe(media())

    assert inner.calls == 1, "the second call must be a hit"
    assert hit == fresh
    assert hit.segments[0].words == WORDS


async def test_a_cached_word_keeps_its_leading_space() -> None:
    """The space is data, not formatting: the caller rebuilds the segment with
    `"".join(...)`, so stripping it would glue "hello" to "world" -- and adding
    one would break a language written without spaces between words."""
    decorated = CachedTranscriber(WordTranscriber(), InMemoryCache())

    await decorated.transcribe(media())
    hit = await decorated.transcribe(media())

    assert [word.text for word in hit.segments[0].words] == ["hello", " world"]


async def test_a_segment_without_words_round_trips() -> None:
    """Empty is a legitimate value -- a transcriber that cannot produce word
    timings -- so it must be stored and served, not treated as corrupt."""
    inner = WordTranscriber(words=())
    decorated = CachedTranscriber(inner, InMemoryCache())

    await decorated.transcribe(media())
    hit = await decorated.transcribe(media())

    assert inner.calls == 1, "an empty word list is storable and readable"
    assert hit.segments[0].words == ()


def _entry_with_words(words: object) -> str:
    return json.dumps(
        {
            "text": "x",
            "language": "en",
            "duration_seconds": 2.0,
            "segments": [
                {"text": "hello", "start_seconds": 0.0, "end_seconds": 2.0, "words": words}
            ],
        }
    )


@pytest.mark.parametrize(
    "words",
    [
        pytest.param({}, id="empty-object"),
        pytest.param({"a": 1}, id="object"),
        pytest.param("hello", id="string"),
        pytest.param(None, id="null"),
        pytest.param([{"text": 1, "start_seconds": 0.0, "end_seconds": 0.5}], id="text-not-string"),
        pytest.param(
            [{"text": "hi", "start_seconds": "0", "end_seconds": 0.5}], id="start-not-a-number"
        ),
        pytest.param([{"text": "hi", "start_seconds": 1e999, "end_seconds": 0.5}], id="inf-start"),
        pytest.param(
            [{"text": "hi", "start_seconds": float("nan"), "end_seconds": 0.5}], id="nan-start"
        ),
        pytest.param(
            [{"text": "hi", "start_seconds": -0.5, "end_seconds": 0.5}], id="negative-start"
        ),
        pytest.param(
            [{"text": "hi", "start_seconds": 0.0, "end_seconds": "0.5"}], id="end-not-a-number"
        ),
        pytest.param(
            [{"text": "hi", "start_seconds": 0.0, "end_seconds": True}], id="end-is-a-bool"
        ),
        pytest.param([{"text": "hi", "start_seconds": 0.0, "end_seconds": 1e999}], id="inf-end"),
        pytest.param(
            [{"text": "hi", "start_seconds": 0.0, "end_seconds": float("nan")}], id="nan-end"
        ),
        pytest.param(
            [{"text": "hi", "start_seconds": 0.0, "end_seconds": -0.5}], id="negative-end"
        ),
        pytest.param([{"text": "hi", "start_seconds": 0.0}], id="missing-end"),
        pytest.param([{"start_seconds": 0.0, "end_seconds": 0.5}], id="missing-text"),
    ],
)
async def test_a_corrupt_word_list_is_a_miss(words: object) -> None:
    """Same bargain as the other guards: a miss costs one recomputation, while
    serving the entry hands M3 timings that are not timings.

    `{}` is the quiet one. A dict iterates over its keys, so without the list
    check it would decode to *no* words -- which is exactly what a transcriber
    without word timings writes, so nothing downstream could tell it was
    corruption rather than an honest absence.
    """
    cache = InMemoryCache()
    inner = WordTranscriber()
    decorated = CachedTranscriber(inner, cache)
    await cache.set(decorated._key(media(), None), _entry_with_words(words))

    result = await decorated.transcribe(media())

    assert inner.calls == 1, "the entry must be treated as a miss"
    assert result.segments[0].words == WORDS, "the recomputed result has its words"


async def test_a_segment_with_no_words_key_at_all_is_a_miss() -> None:
    """A v4 entry always carries `words`, so one without it is corrupt rather
    than wordless. The distinction matters: accepting it would be the partial
    decode the version bump exists to prevent."""
    cache = InMemoryCache()
    inner = WordTranscriber()
    decorated = CachedTranscriber(inner, cache)
    await cache.set(
        decorated._key(media(), None),
        json.dumps(
            {
                "text": "x",
                "language": "en",
                "duration_seconds": 2.0,
                "segments": [{"text": "hello", "start_seconds": 0.0, "end_seconds": 2.0}],
            }
        ),
    )

    await decorated.transcribe(media())

    assert inner.calls == 1


async def test_an_entry_written_under_v3_is_never_served() -> None:
    """The bump is the whole mechanism. A v3 entry has no `words`, and `words`
    defaults to `()`, so reading it would succeed and return a transcript that
    merely looks wordless -- unsplit sentences for a TTL, with nothing logged.
    """
    assert CACHE_KEY_PREFIX == "transcript:v4", "this test pins the version it retires"
    cache = InMemoryCache()
    inner = WordTranscriber()
    decorated = CachedTranscriber(inner, cache)
    v3_key = decorated._key(media(), None).replace("transcript:v4", "transcript:v3", 1)
    await cache.set(
        v3_key,
        json.dumps(
            {
                "text": "stale",
                "language": "en",
                "duration_seconds": 2.0,
                "segments": [{"text": "stale", "start_seconds": 0.0, "end_seconds": 2.0}],
            }
        ),
    )

    result = await decorated.transcribe(media())

    assert inner.calls == 1, "a v3 entry is not even looked at"
    assert result.text == "hello world"
    assert await cache.get(v3_key) is not None, "the old entry is left for the prune script"


@pytest.mark.parametrize(
    "word",
    [
        pytest.param({"start_seconds": float("inf")}, id="inf-start"),
        pytest.param({"start_seconds": float("nan")}, id="nan-start"),
        pytest.param({"start_seconds": -0.001}, id="negative-start"),
        pytest.param({"end_seconds": float("inf")}, id="inf-end"),
        pytest.param({"end_seconds": float("nan")}, id="nan-end"),
        pytest.param({"end_seconds": -0.001}, id="negative-end"),
        pytest.param({"text": 1}, id="text-not-a-string"),
        pytest.param({"text": None}, id="null-text"),
    ],
)
async def test_a_word_the_cache_cannot_read_is_never_written(word: dict[str, object]) -> None:
    """The write side applies the same checks to `words` as the read side.

    Every field, and each of them on its own: a check dropped from one field
    is invisible while another field's test covers the shape of the bug. The
    cost of missing one is a cache that writes an entry every later read
    discards -- never a hit, a whole transcription per request, and one
    warning line to show for it.
    """
    cache = InMemoryCache()
    fields: dict[str, object] = {"text": "hi", "start_seconds": 0.0, "end_seconds": 0.5}
    fields.update(word)
    inner = WordTranscriber(words=(TranscriptWord(**fields),))  # type: ignore[arg-type]
    decorated = CachedTranscriber(inner, cache)

    for _ in range(3):
        await decorated.transcribe(media())

    assert inner.calls == 3, "an unstorable result cannot be served from cache"
    assert await cache.get(decorated._key(media(), None)) is None


async def test_a_word_that_is_not_a_word_at_all_still_returns_the_transcript() -> None:
    """`words=(None,)` reads `None.text`, which is an `AttributeError`.

    The neighbouring mistake, `words=None`, was merely not cached. This one
    escaped `_store` and failed the job, throwing away a transcription that
    had already succeeded -- for a cache write. The two now cost the same
    warning. Whisper does not emit this; a hand-built result or a future
    adapter can.
    """
    cache = InMemoryCache()
    inner = WordTranscriber(words=(None,))  # type: ignore[arg-type]
    decorated = CachedTranscriber(inner, cache)

    result = await decorated.transcribe(media())

    assert result.text == "hello world", "the transcription must survive the cache"
    assert await cache.get(decorated._key(media(), None)) is None


async def test_words_that_are_not_a_tuple_at_all_still_return_the_transcript() -> None:
    """The neighbour of the test above, kept beside it: `words=None` is not
    iterable, so it raises `TypeError` instead, and must end the same way."""
    cache = InMemoryCache()
    inner = WordTranscriber(words=None)  # type: ignore[arg-type]
    decorated = CachedTranscriber(inner, cache)

    result = await decorated.transcribe(media())

    assert result.text == "hello world"
    assert await cache.get(decorated._key(media(), None)) is None
