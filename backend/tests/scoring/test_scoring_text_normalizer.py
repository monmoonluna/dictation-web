"""Unit tests for TextNormalizer."""

import unicodedata

from app.domain.services.text_normalizer import NormalizationOptions, TextNormalizer


def test_normalize_lowercases_strips_punctuation_and_collapses_whitespace() -> None:
    normalizer = TextNormalizer()
    assert normalizer.normalize("  Hello,   World!!  ") == "hello world"


def test_normalize_preserves_unicode_letters() -> None:
    normalizer = TextNormalizer()
    assert normalizer.normalize("Café, naïve!") == "café naïve"


def test_normalize_empty_and_whitespace_only() -> None:
    normalizer = TextNormalizer()
    assert normalizer.normalize("") == ""
    assert normalizer.normalize("   \t\n  ") == ""
    assert normalizer.tokenize("   ") == []


def test_normalize_expands_contractions() -> None:
    normalizer = TextNormalizer()
    assert normalizer.normalize("I don't know what it's gonna do.") == (
        "i do not know what it is going to do"
    )
    assert normalizer.normalize("They're sure we've won't can't wanna.") == (
        "they are sure we have will not cannot want to"
    )
    assert normalizer.normalize("He'd call, I'm ready.") == "he would call i am ready"


def test_normalize_preserves_apostrophe_when_contractions_disabled() -> None:
    options = NormalizationOptions(expand_contractions=False)
    normalizer = TextNormalizer(options)
    assert normalizer.normalize("I don't know, 'quoted'.") == "i don't know quoted"


def test_normalize_can_disable_lowercase_and_punctuation() -> None:
    options = NormalizationOptions(
        lowercase=False,
        strip_punctuation=False,
        expand_contractions=False,
    )
    normalizer = TextNormalizer(options)
    assert normalizer.normalize("Hello, World!") == "Hello, World!"


def test_tokenize_splits_normalized_words() -> None:
    normalizer = TextNormalizer()
    assert normalizer.tokenize("She sells sea shells.") == ["she", "sells", "sea", "shells"]


def test_normalize_preserves_possessives_and_digit_separators() -> None:
    normalizer = TextNormalizer()
    assert normalizer.normalize("The dog's bone, 'quoted'.") == "the dog's bone quoted"
    assert normalizer.normalize("It'll rain and you could've gone.") == (
        "it will rain and you could have gone"
    )
    assert normalizer.normalize("3.5 km.") == "3.5 km"
    assert normalizer.normalize("3,5 km.") == "3,5 km"
    assert normalizer.normalize("3.5 km") != normalizer.normalize("3,5 km")
    assert normalizer.normalize("There'll be rain and we shan't go.") == (
        "there will be rain and we shall not go"
    )
    assert normalizer.normalize("What'd you say? Where'd you go? Who'd know?") == (
        "what did you say where did you go who'd know"
    )


def test_tokenize_nfc_and_nfd_vietnamese_produce_identical_tokens() -> None:
    normalizer = TextNormalizer()
    nfc_text = unicodedata.normalize("NFC", "Tôi đi chợ mua cá.")
    nfd_text = unicodedata.normalize("NFD", "Tôi đi chợ mua cá.")

    assert nfc_text != nfd_text
    expected = ["tôi", "đi", "chợ", "mua", "cá"]
    assert normalizer.tokenize(nfc_text) == expected
    assert normalizer.tokenize(nfd_text) == expected


def test_tokenize_preserves_non_precomposed_combining_marks() -> None:
    normalizer = TextNormalizer()
    assert normalizer.tokenize("हिन्दी भाषा.") == ["हिन्दी", "भाषा"]
    assert normalizer.tokenize("हिन्दी's 'quoted' x\u0301'y") == ["हिन्दी's", "quoted", "x\u0301'y"]
    assert normalizer.tokenize("İstanbul!") == ["i\u0307stanbul"]
    assert normalizer.tokenize("\u095b\u0930\u093e") == ["\u091c\u093c\u0930\u093e"]


def test_tokenize_drops_orphan_combining_marks_and_emojis_but_keeps_keycaps() -> None:
    normalizer = TextNormalizer()
    assert normalizer.tokenize("I ❤️ you") == ["i", "you"]
    assert normalizer.tokenize("a \u0301 b") == ["a", "b"]
    assert normalizer.tokenize("1️⃣") == ["1\ufe0f\u20e3"]
