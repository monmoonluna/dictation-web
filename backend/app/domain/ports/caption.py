"""CaptionPort interface for fetching existing captions."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass

CAPTION_LANGUAGE_RE = re.compile(r"^[a-z]{2,3}(?:-[a-z0-9]{2,8})*$")
DISALLOWED_CAPTION_LANGUAGES: frozenset[str] = frozenset({"all", "live_chat"})


def normalize_caption_language(language: str | None) -> str | None:
    """Normalize a BCP-47 caption language tag, or return None if blank/disallowed.

    Single source of truth shared by `CaptionAdapter` (which raises `InvalidMediaError`
    when invoked directly with an unsafe selector) and `IngestionMediaPreparer` (which
    treats blank/non-BCP-47 lesson languages as a caption miss and falls back to STT).
    """
    if language is None:
        return None
    normalized = language.strip().lower().replace("_", "-")
    if (
        not normalized
        or normalized in DISALLOWED_CAPTION_LANGUAGES
        or not CAPTION_LANGUAGE_RE.fullmatch(normalized)
    ):
        return None
    return normalized


@dataclass(frozen=True)
class CaptionSegment:
    """Single timed subtitle segment."""

    text: str
    start_seconds: float
    end_seconds: float


@dataclass(frozen=True)
class CaptionTrack:
    """Collection of timed caption segments for a given language."""

    language: str
    segments: tuple[CaptionSegment, ...]
    is_auto_generated: bool = False


class CaptionPort(ABC):
    """Port for retrieving existing captions before falling back to STT."""

    @abstractmethod
    async def fetch_captions(
        self,
        url: str,
        *,
        language: str = "en",
    ) -> CaptionTrack | None:
        """Return available captions for the URL, or None if none exist."""
