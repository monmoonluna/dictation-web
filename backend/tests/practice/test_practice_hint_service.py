"""Unit tests for HintService."""

import unicodedata

import pytest

from app.domain.exceptions.practice_errors import PracticeError
from app.domain.services.hint_service import HintService


def test_hint_service_golden_levels() -> None:
    service = HintService()
    ref = "She sells sea shells by the sea shore."
    hyp = "she sell sea shells by sea shore"

    h1 = service.build_hint(ref, hyp, level=1)
    assert h1.text == "8 words"

    h2 = service.build_hint(ref, hyp, level=2)
    assert h2.text == "s** s**** s** s***** b* t** s** s****"

    h3 = service.build_hint(ref, hyp, level=3)
    assert h3.text == "sells"


def test_hint_level_3_when_nothing_typed_returns_first_word() -> None:
    service = HintService()
    assert service.build_hint("Practice makes perfect.", "", level=3).text == "practice"


def test_hint_invalid_level_raises() -> None:
    service = HintService()
    with pytest.raises(PracticeError):
        service.build_hint("Hello world", "", level=4)


def test_hint_uses_raw_tokens_for_contractions() -> None:
    service = HintService()
    ref = "I don't know what to say."

    assert service.build_hint(ref, "", level=1).text == "6 words"
    assert service.build_hint(ref, "", level=2).text == "i d**** k*** w*** t* s**"
    assert service.build_hint(ref, "i", level=3).text == "don't"
    assert service.build_hint(ref, "i do not", level=3).text == "know"


def test_hint_handles_nfd_vietnamese_consistently_with_nfc() -> None:
    service = HintService()
    nfc_ref = unicodedata.normalize("NFC", "Tôi đi chợ mua cá.")
    nfd_ref = unicodedata.normalize("NFD", "Tôi đi chợ mua cá.")
    nfd_hyp = unicodedata.normalize("NFD", "tôi đi chợ mua")

    assert service.build_hint(nfd_ref, "", level=1).text == "5 words"
    assert service.build_hint(nfd_ref, "", level=2).text == (
        service.build_hint(nfc_ref, "", level=2).text
    )
    assert service.build_hint(nfd_ref, nfd_hyp, level=3).text == "cá"


def test_hint_preserves_trailing_combining_marks() -> None:
    service = HintService()
    assert service.build_hint("हिन्दी भाषा.", "", level=3).text == "हिन्दी"
    assert service.build_hint("हिन्दी भाषा.", "हिन्दी", level=3).text == "भाषा"


def test_hint_skips_emoji_variation_selector_and_keeps_keycap() -> None:
    service = HintService()
    assert service.build_hint("I ❤️ you", "I", level=3).text == "you"
    assert service.build_hint("hi❤️", "", level=3).text == "hi"
    assert service.build_hint("1️⃣.", "", level=3).text == "1\ufe0f\u20e3"
