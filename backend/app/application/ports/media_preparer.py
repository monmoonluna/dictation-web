"""MediaPreparer port: what the worker needs from media ingestion (B).

Ports & Adapters, driven side. The consumer (C's handler) defines the port in
the shape it needs, and B's code is plugged in behind it by an adapter. The
handler therefore never imports B's factory, sources or FFmpeg wrapper: it can
be built and tested with `FakeMediaPreparer` while B's work is still in review,
and a rename on B's side only touches the adapter.

It lives in the application layer, next to `CommandQueue`, because it takes a
`Lesson` and returns what one use case needs; it is not a domain concept.
"""

import logging
import math
from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.domain.entities.lesson import Lesson
from app.domain.exceptions import MediaPreparationError
from app.domain.ports.media_source import MediaFile
from app.domain.ports.transcriber import TranscriptSegment

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PreparedMedia:
    """Normalized audio (16 kHz mono, agreed with B), its length, optional captions.

    `captions` is None when the source has none. Times are in seconds.
    """

    audio: MediaFile
    duration_seconds: float
    captions: tuple[TranscriptSegment, ...] | None = None

    def __post_init__(self) -> None:
        if not _is_possible_duration(self.duration_seconds):
            # Bad metadata will not fix itself on a retry. The message reaches the user, so
            # the value (a wrong type can hold anything) only goes to the log, cut short.
            value = self.duration_seconds
            logger.warning(
                "impossible media duration: %s %s", type(value).__name__, _short_repr(value)
            )
            raise MediaPreparationError("Impossible media duration", permanent=True)

    @property
    def has_timed_captions(self) -> bool:
        """True when the job can skip transcription and go straight to segmenting."""
        return bool(self.captions)


def _short_repr(value: object) -> str:
    """For the log only: at most 80 characters, and never raises (repr() of an int
    over 4300 digits is a ValueError, and any object can define a broken one)."""
    try:
        return repr(value)[:80]
    except Exception:  # noqa: BLE001  logging must not hide the real error
        return "<no repr>"


def _is_possible_duration(value: object) -> bool:
    """Type hints are not checked at run time, so B's adapter could hand over None or
    "42.5"; bool is an int subclass, and a huge int overflows `isfinite`. Zero is refused
    too: it means "unknown" and would leave no room for any sentence."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value) and value > 0
    except OverflowError:
        return False


class MediaPreparer(ABC):
    @abstractmethod
    async def prepare(self, lesson: Lesson) -> PreparedMedia:
        """Fetch and normalize the lesson's media.

        Raises `MediaPreparationError`; `permanent=True` when retrying cannot help.
        """
