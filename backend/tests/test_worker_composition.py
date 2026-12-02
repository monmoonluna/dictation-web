"""build_worker must never pair the real Whisper model with the fake media bytes.

Review of wave 3, point 2: with the default TRANSCRIBER_PROVIDER=whisper and no
real preparer, every job failed PERMANENTLY ("Invalid data") on fake bytes. The
demo pair runs behind A's cache since PR #25 (fingerprint) and PR #30 (cache
failures no longer fail a job).
"""

import pytest

from app.application.ports.media_preparer import MediaPreparer, PreparedMedia
from app.domain.entities.lesson import Lesson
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


class RealPreparer(MediaPreparer):
    async def prepare(self, lesson: Lesson) -> PreparedMedia:
        raise AssertionError("only built, never run")


def test_a_fake_preparer_alone_gets_the_fake_transcriber(whisper_by_default) -> None:  # type: ignore[no-untyped-def]
    # Codex review: fake bytes used to reach Whisper when only the preparer was passed.
    fake = FakeMediaPreparer()

    preparer, transcriber = parts(build_worker(NOT_USED, NOT_USED, preparer=fake))  # type: ignore[arg-type]

    assert preparer is fake
    assert type(transcriber._inner) is FakeTranscriber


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
    real_preparer = RealPreparer()  # stands in for IngestionMediaPreparer

    preparer, transcriber = parts(build_worker(NOT_USED, NOT_USED, preparer=real_preparer))  # type: ignore[arg-type]

    assert preparer is real_preparer
    assert isinstance(transcriber, CachedTranscriber)
    assert isinstance(transcriber._inner, WhisperTranscriber)


@pytest.mark.parametrize(
    "transcriber",
    [
        WhisperTranscriber("tiny"),
        FakeTranscriber(),
        CachedTranscriber(FakeTranscriber(), InMemoryCache()),
    ],
)
def test_a_transcriber_without_a_preparer_is_refused(transcriber) -> None:  # type: ignore[no-untyped-def]
    # Whisper on the fake media bytes fails every job as bad media. PR #39 review:
    # guessing "real or fake" from the fingerprint is unsafe, so the rule no longer
    # guesses: whoever chooses a transcriber chooses its media too.
    with pytest.raises(ValueError, match="preparer"):
        build_worker(NOT_USED, NOT_USED, transcriber=transcriber)  # type: ignore[arg-type]


def test_a_given_pair_is_used_as_is_without_a_cache() -> None:
    preparer, transcriber = FakeMediaPreparer(), FakeTranscriber()

    worker = build_worker(NOT_USED, NOT_USED, preparer=preparer, transcriber=transcriber)  # type: ignore[arg-type]

    assert parts(worker) == (preparer, transcriber)
