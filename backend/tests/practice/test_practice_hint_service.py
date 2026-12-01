"""Unit tests for HintService."""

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
