"""CleanText and DropMusicTags."""

import pytest

from app.application.pipeline.clean_text import CleanText
from app.application.pipeline.context import Piece, PipelineContext, Word
from app.application.pipeline.drop_music_tags import DropMusicTags
from app.application.pipeline.handler import PipelineHandler


def run(step: PipelineHandler, *pieces: Piece) -> PipelineContext:
    context = PipelineContext(10.0, list(pieces))
    step.handle(context)
    return context


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("  Hello \n\t world  ", "Hello world"),
        ("a\x00b", "ab"),  # PostgreSQL text refuses NUL: the job could never be saved
        ("a\x07b", "ab"),
        ("a\ud800b", "ab"),  # a lone surrogate cannot be encoded as UTF-8 either
        ("﻿Hi​", "Hi"),
        ("Xin chào", "Xin chào"),  # NFC: one form per letter
    ],
)
def test_text_is_cleaned(raw: str, clean: str) -> None:
    assert [p.text for p in run(CleanText(), Piece(raw, 0, 1)).pieces] == [clean]


def test_a_piece_without_text_is_dropped() -> None:
    assert run(CleanText(), Piece(" \x00 ", 0, 1), Piece("Hi", 1, 2)).pieces == [Piece("Hi", 1, 2)]


def test_words_are_cleaned_and_keep_their_leading_space() -> None:
    words = (Word("Hel\x00lo", 0, 1), Word("  world\n", 1, 2), Word(" ", 2, 2))

    piece = run(CleanText(), Piece("Hello world", 0, 2, words)).pieces[0]

    assert piece.words == (Word("Hello", 0, 1), Word(" world", 1, 2))


@pytest.mark.parametrize(
    "tag",
    ["[music]", "[Music]", "(applause)", "♪", "♪♪ ♫", "*music*", "[âm nhạc]", "[BLANK_AUDIO]"],
)
def test_a_piece_that_is_only_a_tag_is_dropped(tag: str) -> None:
    assert run(DropMusicTags(), Piece(tag, 0, 1), Piece("Hi.", 1, 2)).pieces == [Piece("Hi.", 1, 2)]


def test_a_tag_beside_speech_is_removed_and_the_speech_kept() -> None:
    assert run(DropMusicTags(), Piece("[music] Hello", 0, 1)).pieces == [Piece("Hello", 0, 1)]


@pytest.mark.parametrize(
    "text",
    [
        "I love music.",
        "He left (quickly).",
        "[Anna] Hello",
        "I love music and (dance)",
        # Second review of PR #52: inside speech these may be the words that were said.
        "I love *music* a lot",
        "(laughs) that was (music) to my ears",
        "Turn (silence) into gold",
    ],
)
def test_real_speech_is_left_alone(text: str) -> None:
    assert run(DropMusicTags(), Piece(text, 0, 1)).pieces == [Piece(text, 0, 1)]


def test_a_piece_without_any_letter_or_digit_is_dropped() -> None:
    assert run(DropMusicTags(), Piece("...", 0, 1), Piece("♪ - ♪", 1, 2)).pieces == []


@pytest.mark.parametrize("text", ["(music) (applause)", "*music* ♪", "[noise] (laughs)."])
def test_a_segment_of_labels_only_is_dropped(text: str) -> None:
    assert run(DropMusicTags(), Piece(text, 0, 1)).pieces == []


def test_a_square_label_goes_but_a_round_one_beside_speech_stays() -> None:
    words = (Word("[music]", 0, 1), Word(" (cheers)", 1, 2), Word(" friend", 2, 3))

    piece = run(DropMusicTags(), Piece("[music] (cheers) friend", 0, 3, words)).pieces[0]

    assert piece.text == "(cheers) friend"
    assert [w.text for w in piece.words] == [" (cheers)", " friend"]


def test_a_removed_tag_takes_its_word_along() -> None:
    words = (Word("[music]", 0, 1), Word(" Hello", 1, 2))

    assert run(DropMusicTags(), Piece("[music] Hello", 0, 2, words)).pieces == [
        Piece("Hello", 0, 2, (Word(" Hello", 1, 2),))
    ]


def test_words_that_no_longer_match_the_text_are_not_trusted() -> None:
    words = (Word(" Goodbye", 1, 2),)

    context = run(DropMusicTags(), Piece("Hello", 0, 2, words))

    assert context.pieces == [Piece("Hello", 0, 2)]
    assert len(context.warnings) == 1


# --- Codex review of wave 4: a label must not cost the other words their times -----


@pytest.mark.parametrize(
    ("text", "tokens", "kept"),
    [
        ("Hello[music] world.", ["Hello[music]", " world."], ["Hello", " world."]),
        ("[music]Hello world.", ["[music]Hello", " world."], [" Hello", " world."]),
        (
            "Hi [background music] there.",
            [" Hi", " [background", " music]", " there."],
            [" Hi", " there."],
        ),
        ("Hi[music]there.", ["Hi", "[music]", "there."], ["Hi", " there."]),
        ("Hi[music]there.", ["Hi[music]there."], ["Hi there."]),
        ("Hi [music", [" Hi", " [music"], [" Hi", " [music"]),
    ],
)
def test_words_around_a_label_keep_their_times(
    text: str, tokens: list[str], kept: list[str]
) -> None:
    words = tuple(Word(token, i, i + 0.5) for i, token in enumerate(tokens))
    context = PipelineContext(60.0, [Piece(text, 0, 5, words)])

    DropMusicTags().handle(context)

    piece = context.pieces[0]
    assert [word.text for word in piece.words] == kept
    assert "".join(kept).strip() == piece.text
    assert context.warnings == []
