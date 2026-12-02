"""build_worker must never pair the real Whisper model with the fake media bytes.

Review of wave 3, point 2: with the default TRANSCRIBER_PROVIDER=whisper and no
real preparer, every job failed PERMANENTLY ("Invalid data") on fake bytes. The
demo pair stays uncached until A's cache stops failing jobs on a refused write.
"""

import pytest

from app.infrastructure.ai.cached_transcriber import CachedTranscriber
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.ai.whisper_transcriber import WhisperTranscriber
from app.infrastructure.config.settings import get_settings
from app.infrastructure.media.fake_media_preparer import FakeMediaPreparer
from app.worker.__main__ import build_worker

NOT_USED = object()  # sessions and Redis are only touched when a command runs


@pytest.fixture
def whisper_by_default(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv("TRANSCRIBER_PROVIDER", "whisper")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def parts(worker):  # type: ignore[no-untyped-def]
    handler = worker._handler
    return handler._preparer, handler._transcriber


def test_without_a_real_preparer_the_worker_runs_the_fake_pair(whisper_by_default) -> None:  # type: ignore[no-untyped-def]
    preparer, transcriber = parts(build_worker(NOT_USED, NOT_USED))  # type: ignore[arg-type]

    assert isinstance(preparer, FakeMediaPreparer)
    # Bare fake, not behind the cache: CachedTranscriber still lets a refused SET
    # (or TTL=0, sent as SET EX 0) fail a job whose transcription succeeded. Wave 3
    # keeps the only path that runs today off the cache until A fixes that.
    assert type(transcriber) is FakeTranscriber


def test_with_a_real_preparer_the_transcriber_follows_settings(whisper_by_default) -> None:  # type: ignore[no-untyped-def]
    real_preparer = FakeMediaPreparer()  # stands in for IngestionMediaPreparer

    preparer, transcriber = parts(build_worker(NOT_USED, NOT_USED, preparer=real_preparer))  # type: ignore[arg-type]

    assert preparer is real_preparer
    assert isinstance(transcriber, CachedTranscriber)
    assert isinstance(transcriber._inner, WhisperTranscriber)
