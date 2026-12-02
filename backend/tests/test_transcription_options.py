"""`TranscriptionOptions` normalises the language it is given.

Issue #28 point 3 split "no language asked for" from every language string.
That was right, but it left `""` with a cache entry of its own
(`...:lang=:...`) for a request Whisper rejects as an unsupported code. An
empty or blank string means the user did not pick one, which is what `None`
already means, so the port folds them together instead of asking every caller
to remember.
"""

from dataclasses import FrozenInstanceError

import pytest

from app.domain.ports.media_source import MediaFile
from app.domain.ports.transcriber import TranscriptionOptions
from app.infrastructure.ai.cached_transcriber import CachedTranscriber
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.cache.in_memory_cache import InMemoryCache


def media(payload: bytes = b"audio") -> MediaFile:
    return MediaFile(buffer=payload, mime_type="audio/wav", filename="a.wav")


def decorated() -> CachedTranscriber:
    return CachedTranscriber(FakeTranscriber(), InMemoryCache())


@pytest.mark.parametrize("blank", ["", "   ", "\t", "\n"])
def test_a_blank_language_becomes_unspecified(blank: str) -> None:
    """Whisper rejects "" as a language code, so an empty database column must
    not reach it."""
    assert TranscriptionOptions(language=blank).language is None


def test_a_real_language_is_kept() -> None:
    assert TranscriptionOptions(language="vi").language == "vi"


def test_surrounding_space_is_stripped() -> None:
    assert TranscriptionOptions(language="  en  ").language == "en"


@pytest.mark.parametrize("written", ["EN", "En", "eN"])
def test_case_is_folded(written: str) -> None:
    """BCP 47 tags are case-insensitive: these are one request, not three, and
    must not become three cache entries."""
    assert TranscriptionOptions(language=written).language == "en"


def test_a_subtag_is_kept_after_folding() -> None:
    assert TranscriptionOptions(language="zh-Hant").language == "zh-hant"


def test_none_stays_none() -> None:
    assert TranscriptionOptions(language=None).language is None
    assert TranscriptionOptions().language is None


def test_the_options_are_still_frozen() -> None:
    """Normalising uses object.__setattr__, which must not unfreeze the class."""
    options = TranscriptionOptions(language="en")

    with pytest.raises(FrozenInstanceError):
        options.language = "vi"  # type: ignore[misc]


# --- what this means for the cache key ------------------------------------


def test_a_blank_language_shares_the_unspecified_entry() -> None:
    """It is the same request, so sharing the entry is correct, not a collision."""
    cache = CachedTranscriber(FakeTranscriber(), InMemoryCache())

    assert cache._key(media(), TranscriptionOptions(language="")) == cache._key(
        media(), TranscriptionOptions(language=None)
    )


def test_the_key_no_longer_has_an_empty_language_tag() -> None:
    key = decorated()._key(media(), TranscriptionOptions(language=""))

    assert ":lang=:" not in key
    assert ":detect:" in key


def test_case_variants_share_one_entry() -> None:
    cache = decorated()

    assert cache._key(media(), TranscriptionOptions(language="EN")) == cache._key(
        media(), TranscriptionOptions(language="en")
    )


async def test_a_blank_language_is_a_cache_hit_for_the_unspecified_request() -> None:
    """End to end: one call, then the other reads what the first wrote."""
    inner = FakeTranscriber()
    cache = CachedTranscriber(inner, InMemoryCache())

    await cache.transcribe(media(), TranscriptionOptions(language=None))
    await cache.transcribe(media(), TranscriptionOptions(language="  "))

    assert inner.call_count == 1


async def test_two_real_languages_still_do_not_share() -> None:
    inner = FakeTranscriber()
    cache = CachedTranscriber(inner, InMemoryCache())

    await cache.transcribe(media(), TranscriptionOptions(language="en"))
    await cache.transcribe(media(), TranscriptionOptions(language="vi"))

    assert inner.call_count == 2
