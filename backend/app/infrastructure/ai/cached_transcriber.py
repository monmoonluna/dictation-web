"""Decorator pattern: a cache in front of any TranscriberPort.

The point of the pattern is in the first line of the class: `CachedTranscriber`
implements the same interface as the thing it wraps, so every caller -- the
worker, the use cases, the tests -- keeps working and cannot tell the
difference. Decorators can therefore be stacked in any order, which plain
inheritance cannot do.
"""

import json
import logging
import math

from app.domain.ports.cache import CachePort
from app.domain.ports.media_source import MediaFile
from app.domain.ports.transcriber import (
    TranscriberPort,
    TranscriptionOptions,
    TranscriptionProgressCallback,
    TranscriptionResult,
    TranscriptSegment,
    TranscriptWord,
)
from app.domain.services.media_hash import compute_media_sha256

logger = logging.getLogger(__name__)

# v2 added the transcriber fingerprint to the key. v3 splits the language
# segment, which until then collapsed `None`, "" and the explicit string "auto"
# into one `auto` entry (see `_key`). The bump is what retires those entries:
# an entry written under `auto` may have come from either an unspecified or an
# explicitly-"auto" request, and there is no way to tell which afterwards, so
# serving it to an explicit "auto" request would reproduce the very bug this
# version fixes. The cost of the bump is one cold cache; the cost of keeping
# the entries is a wrong hit that nothing can detect.
#
# v4 adds per-word timings (`TranscriptSegment.words`). The bump is needed for
# the same reason as the last one, in reverse: `words` defaults to `()`, so a
# v3 entry would decode without complaint and come back as a transcript whose
# words are simply absent -- indistinguishable from a transcriber that cannot
# produce them. M3 splits sentences on those timings, so the result is not a
# visible failure but silently unsplit sentences for a whole TTL.
CACHE_KEY_PREFIX = "transcript:v4"


class CachedTranscriber(TranscriberPort):
    def __init__(
        self,
        inner: TranscriberPort,
        cache: CachePort,
        ttl_seconds: int = 86_400,
    ) -> None:
        self._inner = inner
        self._cache = cache
        self._ttl = ttl_seconds

    @property
    def fingerprint(self) -> str:
        """What this decorator wraps, not the decorator itself.

        So `Cached(Timed(Whisper))` still reports `whisper:base`, and the key
        names the engine rather than the stack of wrappers around it.
        """
        return self._inner.fingerprint

    async def transcribe(
        self,
        media: MediaFile,
        options: TranscriptionOptions | None = None,
        on_progress: TranscriptionProgressCallback | None = None,
    ) -> TranscriptionResult:
        # `on_progress` is deliberately not part of the key: who is listening does
        # not change the transcript. A hit reports nothing -- there was no work to
        # report on, and the caller moves straight to its next step.
        key = self._key(media, options)

        cached = await self._load(key)
        if cached is not None:
            result = self._read(cached, key)
            if result is not None:
                logger.info("transcript cache hit for %s", key)
                return result

        logger.info("transcript cache miss for %s", key)
        # A failure must propagate without being written to the cache: a cached
        # error would keep failing for the whole TTL.
        result = await self._inner.transcribe(media, options, on_progress=on_progress)

        await self._store(key, result)
        return result

    async def _load(self, key: str) -> str | None:
        """Read the cache, treating an unreachable cache as a miss.

        Same reasoning as `_read` one level down: the cache is an optimisation,
        so a Redis outage must cost a recomputation, not the whole request.
        Without this, `get` raising fails the job before transcription even
        starts -- for work the cache was never required to do.

        `Exception` rather than `RedisError` on purpose: `CachePort` does not
        name its failure modes, and naming Redis's here would tie the decorator
        to one adapter. `CancelledError` is a `BaseException`, so a cancelled
        request still unwinds.
        """
        try:
            return await self._cache.get(key)
        except Exception as error:  # the cache is optional -- see the docstring
            logger.warning(
                "cache read failed (%s at %s); treating it as a miss",
                type(error).__name__,
                key,
            )
            return None

    async def _store(self, key: str, result: TranscriptionResult) -> None:
        """Write the cache, keeping the result when the write fails.

        The transcription has already succeeded by this point. Letting `set`
        raise would throw away minutes of Whisper output and fail the job over
        a cache that is only there to save the *next* caller time.

        Encoding is a separate step from the write because the two failures
        call for different fixes, and one log line that named both would tell
        the reader neither: an unencodable result means the transcriber is
        emitting values outside the contract, and a failing `set` means Redis
        is unwell.
        """
        try:
            payload = self._serialize(result)
        except (TypeError, ValueError, OverflowError, AttributeError) as error:
            # Not cached rather than cached-and-unreadable: `_read` applies the
            # same checks, so storing this would make every later read discard
            # it and recompute -- a cache that silently never hits, costing a
            # full transcription per request. Fix the transcriber (clamp the
            # value at the adapter) rather than loosening the checks here.
            # `AttributeError` is in the tuple for a value that is not a
            # result-shaped object at all: `words=(None,)` reads `None.text`,
            # and without it the transcription -- minutes of Whisper output
            # that has already succeeded -- is lost to a cache write, which is
            # precisely what this method exists to prevent. `words=None` was
            # already covered, so the two neighbouring mistakes now cost the
            # same warning rather than one of them costing the job.
            logger.warning(
                "not caching a result the cache could not read back (%s: %s at %s)",
                type(error).__name__,
                error,
                key,
            )
            return

        try:
            await self._cache.set(key, payload, self._ttl)
        except Exception as error:  # the cache is optional -- see the docstring
            logger.warning(
                "cache write failed (%s at %s); returning the fresh result",
                type(error).__name__,
                key,
            )

    def _key(self, media: MediaFile, options: TranscriptionOptions | None) -> str:
        """Hash the audio bytes, never the filename.

        Two users uploading a different `lesson1.mp3` must not share a result.
        The options go into the key too: the same audio asked for in English
        and in Vietnamese are two different transcriptions.

        The fingerprint comes last before the digest because it is the part a
        human scans for when reading `KEYS transcript:v4:*` in redis-cli.

        The digest comes from the domain's `compute_media_sha256`, the same
        function the ingestion template uses for `IngestedMedia.content_hash`.
        Two copies of "sha256 of the media bytes" would read as one value and
        drift apart the first time either side changed how it hashes.
        """
        digest = compute_media_sha256(media.buffer)
        language = self._language_segment(options.language if options else None)
        timestamps = "ts" if options and options.with_timestamps else "nots"
        return f"{CACHE_KEY_PREFIX}:{self.fingerprint}:{digest}:{language}:{timestamps}"

    @staticmethod
    def _language_segment(language: str | None) -> str:
        """Keep "no language asked for" distinct from every language string.

        These are three different requests, and transcribers answer them
        differently: `FakeTranscriber` echoes the requested language into
        `result.language`, and Whisper auto-detects for `None` but rejects ""
        as an unsupported code. Collapsing them -- which `(language or "auto")`
        did -- let a lesson that asked for "auto" be served the entry written
        for a lesson that asked for nothing, and come back claiming "en".

        `None` becomes `detect`; everything else is tagged `lang=` and goes in
        verbatim. The tag is the point: with a bare sentinel, a caller passing
        the literal string "detect" (or "auto", as before) would collide with
        the unspecified case all over again, which is the shape of the original
        bug rather than a fix for it.
        """
        return "detect" if language is None else f"lang={language}"

    def _read(self, payload: str, key: str) -> TranscriptionResult | None:
        """Decode a cached entry, or None when it no longer fits the schema.

        Treating a stale entry as a miss costs one recomputation. The
        alternatives are worse: raising turns a cache detail into a failed
        request, and accepting a partial decode hands back a result whose new
        fields are silently empty -- which is what the v3-to-v4 bump exists to
        prevent, `words` being exactly such a field.

        `RecursionError` is in the tuple because `json.loads` raises it, not a
        `ValueError`, on a deeply nested document: `"[" * 100_000` is 200 KB in
        Redis and blows the C stack while parsing. Without it a corrupt entry
        fails the job as a TRANSIENT error -- the one outcome this method
        exists to prevent -- and a retry reads the same entry and fails again.
        It is a `RuntimeError` subclass, so none of the other three cover it.

        `OverflowError` is there for the same reason: it is an
        `ArithmeticError`, so it is not covered either, and `float()` raises it
        on an integer too large to represent -- 400 digits of `9` is valid JSON
        and costs 400 bytes in Redis. `_finite` turns that case into a
        `ValueError` itself; this stays as the net, because every number
        reaching this class comes from a decoder that accepts an integer of any
        size at all.
        """
        try:
            return self._deserialize(payload)
        except (KeyError, TypeError, ValueError, RecursionError, OverflowError) as error:
            logger.warning(
                "discarding a cache entry that no longer matches the schema "
                "(%s at %s); recomputing",
                type(error).__name__,
                key,
            )
            return None

    @classmethod
    def _serialize(cls, result: TranscriptionResult) -> str:
        """Encode a result, refusing one `_read` would then throw away.

        The same checks as the read side, on purpose. Without them the two
        sides disagree and the disagreement is invisible: `json.dumps` writes
        `inf` as the literal `Infinity` quite happily, and nothing here looked
        at sign or type, so a result carrying one was stored and then
        discarded by every subsequent read -- a cache that never hits, paying
        for a transcription on every request, with one warning line to show
        for it. Validating here turns that into a single warning at the write,
        naming the field, which is where the problem actually is.

        `allow_nan=False` is the net underneath: it covers a numeric field
        added later and not routed through `_finite`, which would otherwise
        reintroduce exactly this bug.
        """
        return json.dumps(
            {
                "text": cls._text(result.text, "text"),
                "language": cls._text(result.language, "language"),
                "duration_seconds": cls._finite(result.duration_seconds, "duration_seconds"),
                "segments": [
                    {
                        "text": cls._text(segment.text, "segment.text"),
                        "start_seconds": cls._finite(
                            segment.start_seconds, "segment.start_seconds"
                        ),
                        "end_seconds": cls._finite(segment.end_seconds, "segment.end_seconds"),
                        "words": [
                            {
                                "text": cls._text(word.text, "word.text"),
                                "start_seconds": cls._finite(
                                    word.start_seconds, "word.start_seconds"
                                ),
                                "end_seconds": cls._finite(word.end_seconds, "word.end_seconds"),
                            }
                            for word in segment.words
                        ],
                    }
                    for segment in result.segments
                ],
            },
            allow_nan=False,
        )

    @classmethod
    def _deserialize(cls, payload: str) -> TranscriptionResult:
        """Rebuild the result, refusing a payload that only *looks* like one.

        Decoding is not validation. `json.loads` accepts `1e999` and hands back
        `inf`; it accepts the bare words `Infinity` and `NaN` as well. Those
        values pass `isinstance(..., float)` and reach the client as JSON no
        parser accepts (`NaN` also makes every comparison against it false), so
        a cache entry carrying one is a wrong answer rather than a stale one --
        worse than the miss it should have been. Hence the explicit checks:
        anything that is not a finite number, or not a string where a string
        belongs, raises and `_read` turns it into a miss.
        """
        data = json.loads(payload)
        return TranscriptionResult(
            text=cls._text(data["text"], "text"),
            language=cls._text(data["language"], "language"),
            duration_seconds=cls._finite(data["duration_seconds"], "duration_seconds"),
            segments=[
                TranscriptSegment(
                    text=cls._text(segment["text"], "segment.text"),
                    start_seconds=cls._finite(segment["start_seconds"], "segment.start_seconds"),
                    end_seconds=cls._finite(segment["end_seconds"], "segment.end_seconds"),
                    words=tuple(
                        TranscriptWord(
                            text=cls._text(word["text"], "word.text"),
                            start_seconds=cls._finite(word["start_seconds"], "word.start_seconds"),
                            end_seconds=cls._finite(word["end_seconds"], "word.end_seconds"),
                        )
                        for word in cls._array(segment["words"], "segment.words")
                    ),
                )
                for segment in cls._array(data["segments"], "segments")
            ],
        )

    @staticmethod
    def _finite(value: object, field: str) -> float:
        """A real, non-negative number, not just something JSON spelled like one.

        `bool` is checked first because it is an `int` subclass in Python, so
        `True` would otherwise be accepted and become `1.0`.

        The `float()` call is guarded because JSON integers have no width:
        `json.loads` returns a Python `int` of whatever size the document
        carried, and converting a 400-digit one raises `OverflowError`, which
        is an `ArithmeticError` and so not caught as a schema problem. The
        value is unusable either way, so it is reported as the `ValueError` it
        morally is rather than as a new failure mode for callers to learn.

        Negative is refused too: no transcriber emits a negative duration or a
        timestamp before the start of the audio, so an entry carrying one did
        not come from a transcription. The checks stop at values that are
        impossible on their own, though -- `end_seconds < start_seconds` is not
        rejected, because `TranscriptSegment` does not enforce it either, and a
        cache stricter than the port it caches would refuse entries it had just
        written itself.
        """
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"{field} is {type(value).__name__}, not a number")
        try:
            number = float(value)
        except OverflowError as error:
            raise ValueError(f"{field} is too large to be a number of seconds") from error
        if not math.isfinite(number):
            raise ValueError(f"{field} is {number}, not a finite number")
        if number < 0:
            raise ValueError(f"{field} is {number}, which is before the start of the audio")
        return number

    @staticmethod
    def _array(value: object, field: str) -> list[object]:
        """A JSON array, not anything else that happens to be iterable.

        `{}` is the case that matters: a dict iterates over its keys, so an
        entry whose `segments` had been corrupted into an empty object decoded
        into a result with *no* segments and was served as a hit. A transcript
        without segments looks like a plausible answer rather than a broken
        one, so nothing downstream would notice -- the practice player would
        show a lesson with no sentences. A non-empty dict was caught only by
        accident, because indexing its keys (strings) raises `TypeError`.

        `segment.words` needs the identical check for a quieter version of the
        same outcome: a corrupted `{}` there is an empty word list, which is
        also what a transcriber without word timings legitimately writes, so
        the caller cannot tell the two apart and M3 would leave the sentence
        unsplit instead of reporting anything.
        """
        if not isinstance(value, list):
            raise TypeError(f"{field} is {type(value).__name__}, not a list")
        return value

    @staticmethod
    def _text(value: object, field: str) -> str:
        if not isinstance(value, str):
            raise TypeError(f"{field} is {type(value).__name__}, not a string")
        return value
