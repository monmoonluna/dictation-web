"""A TranscriberPort that needs no model, no GPU and no network.

Hand this to the team: the decorator, the scoring work (D) and the UI (E) can
all be built and demoed against it while the real Whisper adapter (C) is still
being written. Swapping it for the real one is a one-line change at the
composition root -- which is the whole argument for depending on the port.

Output is deterministic: the same bytes always give the same sentences, so a
test can assert on them.
"""

import hashlib
import logging

from app.domain.ports.media_source import MediaFile
from app.domain.ports.transcriber import (
    TranscriberPort,
    TranscriptionOptions,
    TranscriptionProgress,
    TranscriptionProgressCallback,
    TranscriptionResult,
    TranscriptSegment,
)

logger = logging.getLogger(__name__)

SAMPLE_SENTENCES = [
    "The quick brown fox jumps over the lazy dog.",
    "She sells seashells by the seashore.",
    "Practice makes perfect, so listen again.",
]

SECONDS_PER_SENTENCE = 4.0


class FakeTranscriber(TranscriberPort):
    def __init__(self, sentences: list[str] | None = None) -> None:
        self._sentences = sentences or SAMPLE_SENTENCES
        self.call_count = 0

    @property
    def fingerprint(self) -> str:
        """Bump the version when the canned output changes, or a cache written by
        the old fake would be served as if it came from the new one."""
        return "fake:v1"

    async def transcribe(
        self,
        media: MediaFile,
        options: TranscriptionOptions | None = None,
        on_progress: TranscriptionProgressCallback | None = None,
    ) -> TranscriptionResult:
        self.call_count += 1

        # Derived from the bytes so two different files look different, but
        # stable across runs.
        seed = int(hashlib.sha256(media.buffer).hexdigest()[:4], 16)
        count = 1 + seed % len(self._sentences)
        chosen = [self._sentences[(seed + i) % len(self._sentences)] for i in range(count)]

        segments = [
            TranscriptSegment(
                text=text,
                start_seconds=index * SECONDS_PER_SENTENCE,
                end_seconds=(index + 1) * SECONDS_PER_SENTENCE,
            )
            for index, text in enumerate(chosen)
        ]

        duration = len(segments) * SECONDS_PER_SENTENCE
        if on_progress is not None:
            # One report per sentence, like the real adapter, so the progress path
            # (handler, SSE, UI) can be built and demoed without a model.
            try:
                for done, segment in enumerate(segments, start=1):
                    await on_progress(TranscriptionProgress(segment.end_seconds, duration, done))
            except Exception as error:  # the port: a failing listener never fails the work
                logger.warning("progress listener failed (%s)", type(error).__name__)

        return TranscriptionResult(
            text=" ".join(chosen),
            language=(options.language if options else None) or "en",
            duration_seconds=duration,
            segments=segments,
        )
