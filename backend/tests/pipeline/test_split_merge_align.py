"""SplitSentences, MergeShortOrSplitLong and AlignTimestamps."""

import math

import pytest

from app.application.pipeline.align_timestamps import AlignTimestamps
from app.application.pipeline.context import Piece, PipelineContext, Word
from app.application.pipeline.handler import PipelineHandler
from app.application.pipeline.merge_short_or_split_long import MergeShortOrSplitLong
from app.application.pipeline.split_sentences import SplitSentences


def spoken(text: str, start: float = 0.0, step: float = 0.5) -> Piece:
    """A piece whose words are back to back, `step` seconds each."""
    tokens = text.split()
    words = tuple(
        Word(f" {token}", start + i * step, start + (i + 1) * step)
        for i, token in enumerate(tokens)
    )
    return Piece(text, start, start + len(tokens) * step, words)


def run(step: PipelineHandler, *pieces: Piece) -> PipelineContext:
    context = PipelineContext(600.0, list(pieces))
    step.handle(context)
    return context


def texts(context: PipelineContext) -> list[str]:
    return [piece.text for piece in context.pieces]


# --- without words: nothing is guessed --------------------------------------------


@pytest.mark.parametrize("step", [SplitSentences(), MergeShortOrSplitLong(), AlignTimestamps()])
def test_without_words_every_segment_is_left_as_it_is(step: PipelineHandler) -> None:
    # One holds two sentences, one is very short, one very long: still untouched.
    pieces = [Piece("One. Two.", 0, 4), Piece("Hi.", 4, 4.2), Piece("long " * 40, 5, 60)]

    assert run(step, *pieces).pieces == pieces


# --- SplitSentences ---------------------------------------------------------------


def test_a_segment_is_split_after_each_full_stop() -> None:
    assert texts(run(SplitSentences(), spoken("One two. Three? Four!"))) == [
        "One two.",
        "Three?",
        "Four!",
    ]


def test_a_closing_quote_stays_with_its_sentence() -> None:
    assert texts(run(SplitSentences(), spoken('He said "go." Then left.'))) == [
        'He said "go."',
        "Then left.",
    ]


def test_a_sentence_running_over_two_segments_is_joined() -> None:
    context = run(SplitSentences(), spoken("This is"), spoken("one sentence.", start=1.0))

    assert texts(context) == ["This is one sentence."]


@pytest.mark.parametrize(("pause", "expected"), [(0.6, 1), (0.7, 2), (0.9, 2)])
def test_a_pause_of_0_7_seconds_ends_a_sentence(pause: float, expected: int) -> None:
    words = (Word(" one", 0, 1), Word(" two", 1 + pause, 3))

    assert len(run(SplitSentences(), Piece("one two", 0, 3, words)).pieces) == expected


def test_a_segment_without_words_stands_between_its_neighbours() -> None:
    plain = Piece("No words", 1, 2)

    context = run(SplitSentences(), spoken("Start of"), plain, spoken("the end.", start=2))

    assert texts(context) == ["Start of", "No words", "the end."]
    assert context.pieces[1] == plain


@pytest.mark.parametrize(
    "words",
    [
        (Word(" a", 0, math.nan), Word(" b", 1, 2)),
        (Word(" a", 2, 3), Word(" b", 1, 2)),  # goes back in time
        (Word(" a", 1, 0.5), Word(" b", 1, 2)),  # ends before it starts
    ],
)
def test_words_with_impossible_times_fall_back_to_the_segment(words: tuple[Word, ...]) -> None:
    context = run(SplitSentences(), Piece("a b", 0, 2, words))

    assert context.pieces == [Piece("a b", 0, 2)]
    assert len(context.warnings) == 1


def test_words_without_spaces_are_joined_without_spaces() -> None:
    words = (Word("今日", 0, 1), Word("は。", 1, 2))

    assert texts(run(SplitSentences(), Piece("今日は。", 0, 2, words))) == ["今日は。"]


# --- MergeShortOrSplitLong --------------------------------------------------------


def test_a_short_sentence_joins_the_next_one() -> None:
    assert texts(run(MergeShortOrSplitLong(), spoken("Yes."), spoken("I will go.", 0.5))) == [
        "Yes. I will go."
    ]


def test_a_sentence_of_exactly_one_and_a_half_seconds_is_not_short() -> None:
    assert len(run(MergeShortOrSplitLong(), spoken("a b c."), spoken("d e f.", 1.5)).pieces) == 2


def test_a_short_sentence_joins_the_first_part_of_a_long_one() -> None:
    # Found with real Whisper: "Yes," stayed alone because the whole next sentence was
    # too long to join, although that sentence was about to be cut anyway.
    long = "a b c d e f g h, " + "i " * 20 + "end."
    context = run(MergeShortOrSplitLong(), spoken("Yes,"), spoken(long, start=1.0))

    assert texts(context) == ["Yes, a b c d e f g h,", "i " * 20 + "end."]


def test_a_merge_that_would_be_too_long_is_not_made() -> None:
    long_words = spoken("w " * 25, 0.5, step=0.3)
    long_time = Piece("x y", 0.5, 16, (Word(" x", 0.5, 15.4), Word(" y", 15.4, 16)))

    assert len(run(MergeShortOrSplitLong(), spoken("Yes."), long_words).pieces) == 2
    assert run(MergeShortOrSplitLong(), spoken("Yes."), long_time).pieces[0].text == "Yes."


def test_a_short_sentence_is_not_merged_into_a_segment_without_words() -> None:
    pieces = [spoken("Yes."), Piece("No words.", 1, 4)]

    assert run(MergeShortOrSplitLong(), *pieces).pieces == pieces


def test_a_sentence_over_25_words_is_split_at_the_comma_nearest_the_middle() -> None:
    tokens = [f"w{i}" for i in range(30)]
    tokens[4] += ","
    tokens[14] += ","

    result = texts(run(MergeShortOrSplitLong(), spoken(" ".join(tokens), step=0.3)))

    assert result == [" ".join(tokens[:15]), " ".join(tokens[15:])]


def test_exactly_25_words_is_not_long() -> None:
    piece = spoken(" ".join(["w,"] * 25), step=0.3)

    assert len(run(MergeShortOrSplitLong(), piece).pieces) == 1


def test_a_sentence_over_15_seconds_is_split_at_its_longest_pause_when_it_has_no_comma() -> None:
    words = (
        Word(" a", 0, 5),
        Word(" b", 5.1, 9),
        Word(" c", 9.5, 12),
        Word(" d", 12, 16),
    )

    assert texts(run(MergeShortOrSplitLong(), Piece("a b c d", 0, 16, words))) == ["a b", "c d"]


def test_a_part_that_is_still_too_long_is_split_again() -> None:
    piece = spoken(" ".join(["w,"] * 60), step=0.3)

    context = run(MergeShortOrSplitLong(), piece)

    assert all(len(p.words) <= 25 for p in context.pieces)
    assert "".join(w.text for p in context.pieces for w in p.words).split() == ["w,"] * 60


def test_a_cut_never_leaves_a_part_shorter_than_the_minimum() -> None:
    tokens = ["Well,"] + ["w"] * 29  # the only comma would leave a 0.3 s sentence

    context = run(MergeShortOrSplitLong(), spoken(" ".join(tokens), step=0.3))

    assert [len(piece.words) for piece in context.pieces] == [15, 15]


def test_a_long_sentence_with_no_room_for_two_parts_is_kept_whole() -> None:
    context = run(MergeShortOrSplitLong(), spoken(" ".join(["w"] * 30), step=0.05))  # 1.5 s

    assert len(context.pieces) == 1
    assert len(context.warnings) == 1  # kept whole: no safe place to cut


# --- AlignTimestamps --------------------------------------------------------------


def test_a_piece_takes_its_times_from_its_first_and_last_word() -> None:
    piece = Piece("a b", 0, 9, (Word(" a", 1, 2), Word(" b", 2, 3)))

    aligned = run(AlignTimestamps(), piece).pieces[0]

    assert (aligned.start_seconds, aligned.end_seconds) == (1, 3)


# --- overlapping segments: never glue words that go back in time ------------------


def test_a_segment_that_goes_back_in_time_starts_a_new_sentence() -> None:
    context = run(SplitSentences(), spoken("later words", 5), spoken("earlier words", 3))

    assert texts(context) == ["later words", "earlier words"]


def test_a_short_sentence_is_not_merged_with_one_that_goes_back_in_time() -> None:
    assert len(run(MergeShortOrSplitLong(), spoken("Yes.", 5), spoken("a b c.", 3)).pieces) == 2


# --- Codex review of wave 4: odd but usable word times ----------------------------


def test_a_piece_ends_with_the_word_that_ends_last() -> None:
    words = (Word(" One", 1, 9), Word(" two.", 2, 3))

    piece = run(AlignTimestamps(), Piece("One two.", 0, 10, words)).pieces[0]

    assert (piece.start_seconds, piece.end_seconds) == (1, 9)


def test_words_that_span_no_time_keep_the_segment_times() -> None:
    piece = Piece("Yes.", 1, 3, (Word(" Yes.", 2, 2),))

    assert run(AlignTimestamps(), piece).pieces == [piece]


def test_a_sentence_is_measured_to_the_word_that_ends_last() -> None:
    words = (Word(" One", 0, 20), Word(" two,", 2, 3), Word(" three.", 4, 5))

    # 20 seconds long although its last word ends at 5: too long to take one more.
    context = run(
        MergeShortOrSplitLong(),
        Piece("Yes.", 0, 1, (Word(" Yes.", 0, 1),)),
        Piece("x", 0, 20, words),
    )

    assert "Yes. One two, three." not in texts(context)


def test_a_merge_may_not_pass_15_seconds_by_a_fraction_of_a_millisecond() -> None:
    context = run(
        MergeShortOrSplitLong(),
        Piece("Yes.", 0, 1, (Word(" Yes.", 0, 1),)),
        Piece("Next.", 14, 15.0004, (Word(" Next.", 14, 15.0004),)),
    )

    assert texts(context) == ["Yes.", "Next."]


def test_a_short_sentence_is_not_merged_across_a_long_pause() -> None:
    # Review PR #52: the merge undid the pause SplitSentences had split on.
    yes = Piece("Yes.", 0.0, 0.8, (Word(" Yes.", 0.0, 0.8),))
    later = Piece("Now listen.", 9.0, 11.0, (Word(" Now", 9.0, 9.5), Word(" listen.", 9.6, 11.0)))

    assert texts(run(MergeShortOrSplitLong(), yes, later)) == ["Yes.", "Now listen."]


def test_a_short_sentence_is_merged_across_a_pause_just_under_the_limit() -> None:
    yes = Piece("Yes.", 0.0, 0.8, (Word(" Yes.", 0.0, 0.8),))
    soon = Piece("Go on.", 1.49, 3, (Word(" Go", 1.49, 2), Word(" on.", 2, 3)))

    assert texts(run(MergeShortOrSplitLong(), yes, soon)) == ["Yes. Go on."]


def test_a_pause_of_exactly_the_limit_is_not_merged_across() -> None:
    # 2.3 - 1.6 is 0.69999... in floating point.
    first = Piece("Yes.", 0.5, 1.6, (Word(" Yes.", 0.5, 1.6),))
    second = Piece("Go.", 2.3, 4.0, (Word(" Go.", 2.3, 4.0),))

    assert texts(run(MergeShortOrSplitLong(), first, second)) == ["Yes.", "Go."]


def test_the_pause_is_measured_from_the_latest_word_end() -> None:
    first = Piece("a b.", 0.0, 1.4, (Word(" a", 0.0, 1.4), Word(" b.", 0.2, 0.5)))
    second = Piece("Go.", 1.5, 3.0, (Word(" Go.", 1.5, 3.0),))

    assert texts(run(MergeShortOrSplitLong(), first, second)) == ["a b. Go."]


@pytest.mark.parametrize(
    "words",
    [
        (Word(" Hello", 0, 4), Word(" there.", 4, 8), Word(" ...", 8.1, 17)),
        (Word(" (", 0, 9), Word(" Hello", 9.5, 13), Word(" there.", 13, 17)),
    ],
)
def test_a_long_sentence_is_never_cut_into_punctuation_alone(words: tuple[Word, ...]) -> None:
    # Review of wave 4: nobody can type a sentence that is only "...".
    piece = Piece("".join(w.text for w in words).strip(), 0, 17, words)

    for text in texts(run(MergeShortOrSplitLong(), piece)):
        assert any(char.isalnum() for char in text)


# --- second review of PR #52 ------------------------------------------------------


def test_unbroken_speech_without_punctuation_still_respects_the_limits() -> None:
    context = run(MergeShortOrSplitLong(), spoken(" ".join(["w"] * 300), step=0.3))

    assert all(len(piece.words) <= 25 for piece in context.pieces)
    assert sum(len(piece.words) for piece in context.pieces) == 300
    assert context.warnings == []


def test_a_short_last_sentence_joins_the_one_before() -> None:
    first = spoken("So this is the first sentence.")  # 0 to 3 s
    last = spoken("Right.", start=3.0, step=0.35)

    assert texts(run(MergeShortOrSplitLong(), first, last)) == [
        "So this is the first sentence. Right."
    ]


@pytest.mark.parametrize(
    ("first", "last"),
    [
        (spoken("So this is the first sentence."), spoken("Yes.", start=20, step=0.3)),  # pause
        (spoken(" ".join(["w"] * 25)), spoken("Yes.", start=12.5, step=0.3)),  # too long
        (spoken("One two three four."), Piece("Yes.", 2.0, 2.3)),  # no word times
    ],
)
def test_a_short_last_sentence_stays_alone_when_joining_is_not_safe(
    first: Piece, last: Piece
) -> None:
    assert len(run(MergeShortOrSplitLong(), first, last).pieces) == 2


@pytest.mark.parametrize(
    "short",
    ["Mr.", "Mrs.", "Ms.", "Dr.", "Prof.", "St.", "Mt.", "vs.", "e.g.", "i.e.", "U.S.", '"Dr.'],
)
def test_an_abbreviation_does_not_end_a_sentence(short: str) -> None:
    piece = spoken(f"Yesterday I met {short} Jones here.")

    assert texts(run(SplitSentences(), piece)) == [piece.text]


def test_a_word_that_only_ends_like_an_abbreviation_still_ends_a_sentence() -> None:
    assert len(run(SplitSentences(), spoken("I like jams. Me too.")).pieces) == 2
