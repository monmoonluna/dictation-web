"""Decorator pattern: a cache in front of any TranscriberPort.

The point of the pattern is in the first line of the class: `CachedTranscriber`
implements the same interface as the thing it wraps, so every caller -- the
worker, the use cases, the tests -- keeps working and cannot tell the
difference. Decorators can therefore be stacked in any order, which plain
inheritance cannot do.
"""

import json
import logging

from app.domain.ports.cache import CachePort
from app.domain.ports.media_source import MediaFile
from app.domain.ports.transcriber import (
    TranscriberPort,
    TranscriptionOptions,
    TranscriptionResult,
    TranscriptSegment,
)
from app.domain.services.media_hash import compute_media_sha256

logger = logging.getLogger(__name__)

CACHE_KEY_PREFIX = "transcript:v1"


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

    async def transcribe(
        self,
        media: MediaFile,
        options: TranscriptionOptions | None = None,
    ) -> TranscriptionResult:
        key = self._key(media, options)

        cached = await self._cache.get(key)
        if cached is not None:
            logger.info("transcript cache hit for %s", key)
            return self._deserialize(cached)

        logger.info("transcript cache miss for %s", key)
        # A failure must propagate without being written to the cache: a cached
        # error would keep failing for the whole TTL.
        result = await self._inner.transcribe(media, options)

        await self._cache.set(key, self._serialize(result), self._ttl)
        return result

    @staticmethod
    def _key(media: MediaFile, options: TranscriptionOptions | None) -> str:
        """Hash the audio bytes, never the filename.

        Two users uploading a different `lesson1.mp3` must not share a result.
        The options go into the key too: the same audio asked for in English
        and in Vietnamese are two different transcriptions.
        """
        digest = compute_media_sha256(media.buffer)
        language = (options.language if options else None) or "auto"
        timestamps = "ts" if options and options.with_timestamps else "nots"
        return f"{CACHE_KEY_PREFIX}:{digest}:{language}:{timestamps}"

    @staticmethod
    def _serialize(result: TranscriptionResult) -> str:
        return json.dumps(
            {
                "text": result.text,
                "language": result.language,
                "duration_seconds": result.duration_seconds,
                "segments": [
                    {
                        "text": segment.text,
                        "start_seconds": segment.start_seconds,
                        "end_seconds": segment.end_seconds,
                    }
                    for segment in result.segments
                ],
            }
        )

    @staticmethod
    def _deserialize(payload: str) -> TranscriptionResult:
        data = json.loads(payload)
        return TranscriptionResult(
            text=data["text"],
            language=data["language"],
            duration_seconds=data["duration_seconds"],
            segments=[TranscriptSegment(**segment) for segment in data["segments"]],
        )
