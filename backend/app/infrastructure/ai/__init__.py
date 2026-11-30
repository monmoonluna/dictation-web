"""Transcriber adapters: the fake, and the decorators that wrap any of them."""

from app.infrastructure.ai.cached_transcriber import CachedTranscriber
from app.infrastructure.ai.fake_transcriber import FakeTranscriber

__all__ = ["CachedTranscriber", "FakeTranscriber"]
