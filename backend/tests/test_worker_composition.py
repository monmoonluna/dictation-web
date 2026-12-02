"""build_worker must never pair the real Whisper model with the fake media bytes.

Review of wave 3, point 2: with the default TRANSCRIBER_PROVIDER=whisper and no
real preparer, every job failed PERMANENTLY ("Invalid data") on fake bytes. The
demo pair runs behind A's cache since PR #25 (fingerprint) and PR #30 (cache
failures no longer fail a job).
"""

import pytest

from app.infrastructure.ai.cached_transcriber import CachedTranscriber
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.ai.whisper_transcriber import WhisperTranscriber
from app.infrastructure.cache.in_memory_cache import InMemoryCache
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
    # Behind A's cache decorator, so the Decorator pattern runs in the demo too.
    # Safe now: the key carries the fingerprint (PR #25), so a `fake:v1` entry is
    # never read by Whisper, and a cache failure no longer fails the job (PR #30).
    assert isinstance(transcriber, CachedTranscriber)
    assert type(transcriber._inner) is FakeTranscriber
    assert transcriber.fingerprint == "fake:v1"


def test_with_a_real_preparer_the_transcriber_follows_settings(whisper_by_default) -> None:  # type: ignore[no-untyped-def]
    real_preparer = FakeMediaPreparer()  # stands in for IngestionMediaPreparer

    preparer, transcriber = parts(build_worker(NOT_USED, NOT_USED, preparer=real_preparer))  # type: ignore[arg-type]

    assert preparer is real_preparer
    assert isinstance(transcriber, CachedTranscriber)
    assert isinstance(transcriber._inner, WhisperTranscriber)


def test_a_real_transcriber_without_a_real_preparer_is_refused() -> None:
    # Review: build_worker(transcriber=WhisperTranscriber(...)) without a preparer
    # paired Whisper with the fake media bytes; every job then failed as bad media.
    with pytest.raises(ValueError, match="preparer"):
        build_worker(NOT_USED, NOT_USED, transcriber=WhisperTranscriber("tiny"))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "fake", [FakeTranscriber(), CachedTranscriber(FakeTranscriber(), InMemoryCache())]
)
def test_a_fake_transcriber_without_a_preparer_is_the_demo_pair(fake) -> None:  # type: ignore[no-untyped-def]
    preparer, transcriber = parts(build_worker(NOT_USED, NOT_USED, transcriber=fake))  # type: ignore[arg-type]
    assert isinstance(preparer, FakeMediaPreparer)
    assert transcriber is fake
