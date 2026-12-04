"""The whole chain on odd but possible transcripts (Codex review of wave 4, round 2)."""

import pytest

from app.application.pipeline import build_segmenting_pipeline
from app.application.pipeline.context import Piece, PipelineContext, Word
from app.application.pipeline.split_sentences import SplitSentences
from app.domain.ports.transcriber import TranscriptSegment, TranscriptWord


def segment(text: str, start: float, end: float, *words: tuple[str, float, float]):  # type: ignore[no-untyped-def]
    return TranscriptSegment(text, start, end, tuple(TranscriptWord(*w) for w in words))


def sentences(duration: float, *segments: TranscriptSegment) -> list[tuple[str, float, float]]:
    context = PipelineContext.from_segments(segments, duration)
    build_segmenting_pipeline().handle(context)
    return [(s.text, s.start_seconds, s.end_seconds) for s in context.sentences]


@pytest.mark.parametrize(
    "words",
    [
        [("Hello ", 1, 2), ("world.", 2, 4)],  # the space ends the word before
        [("Hello", 1, 2), (" ", 2, 2), ("world.", 2, 4)],  # the space is a word of its own
    ],
)
def test_a_space_after_a_word_still_separates_it_from_the_next(
    words: list[tuple[str, float, float]],
) -> None:
    assert sentences(10, segment("Hello world.", 0, 5, *words)) == [("Hello world.", 1, 4)]


def test_words_after_the_end_of_the_audio_fall_back_to_the_segment() -> None:
    assert sentences(5, segment("Yes.", 1, 3, ("Yes.", 5.1, 5.2))) == [("Yes.", 1, 3)]


def test_one_word_after_the_end_of_the_audio_makes_the_segment_fall_back() -> None:
    words = [(" One.", 1, 3), (" Two.", 5, 5.2)]

    assert sentences(5, segment("One. Two.", 1, 4.5, *words)) == [("One. Two.", 1, 4.5)]


def test_sentences_without_any_time_keep_their_segment_once() -> None:
    words = [("Yes.", 1, 1), (" No.", 17, 17)]

    assert sentences(20, segment("Yes. No.", 0, 20, *words)) == [("Yes. No.", 0, 20)]


def test_one_sentence_without_time_is_enough_to_keep_the_segment() -> None:
    words = [(" I went home.", 1, 4), (" No.", 17, 17)]

    assert sentences(20, segment("I went home. No.", 0, 20, *words)) == [
        ("I went home. No.", 0, 20)
    ]


def test_an_untimed_word_inside_a_timed_sentence_costs_nothing() -> None:
    words = [(" I", 1, 1), (" went.", 1, 4)]

    assert sentences(20, segment("I went.", 0, 20, *words)) == [("I went.", 1, 4)]


def test_sentences_that_start_together_stay_in_transcript_order() -> None:
    found = sentences(10, segment("First.", 0, 4), segment("Second.", 0, 2))

    assert [text for text, _, _ in found] == ["First.", "Second."]


@pytest.mark.parametrize(
    "words",
    [
        [(" Yes.", 1, 1), (" No.", 1.1, 4)],  # a full stop ends the sentence without time
        [(" Yes", 1, 1), (" no.", 3, 5)],  # a pause ends it
    ],
)
def test_a_first_sentence_without_time_is_found_where_it_ends(
    words: list[tuple[str, float, float]],
) -> None:
    text = "".join(word for word, _, _ in words).strip()

    assert sentences(20, segment(text, 0, 20, *words)) == [(text, 0, 20)]


# --- round 3: across segments, and words whose times overlap -----------------------


@pytest.mark.parametrize(
    "first",
    [
        segment("Hello", 0, 1, ("Hello ", 0, 1)),
        segment("Hello[music]", 0, 1, ("Hello", 0, 0.6), ("[music]", 0.6, 1)),
    ],
)
def test_a_space_at_the_end_of_a_segment_reaches_the_next_one(first: TranscriptSegment) -> None:
    found = sentences(5, first, segment("world.", 1, 2, ("world.", 1, 2)))

    assert [text for text, _, _ in found] == ["Hello world."]


def test_a_dropped_label_segment_still_separates_its_neighbours() -> None:
    found = sentences(
        5,
        segment("Hello", 0, 1, ("Hello", 0, 1)),
        segment("[music]", 1, 1.2, ("[music]", 1, 1.2)),
        segment("world.", 1.2, 2, ("world.", 1.2, 2)),
    )

    assert found == [("Hello world.", 0, 2)]


def test_segments_without_a_space_between_them_gain_none() -> None:
    found = sentences(
        5,
        segment("こん", 0, 1, ("こん", 0, 1)),
        segment("にちは。", 1, 2, ("にちは。", 1, 2)),
    )

    assert found == [("こんにちは。", 0, 2)]


def test_a_word_still_being_spoken_is_not_a_pause() -> None:
    words = [(" One", 0, 9), (" two", 1, 2), (" three.", 4, 5)]

    assert sentences(20, segment("One two three.", 0, 10, *words)) == [("One two three.", 0, 9)]


def test_a_long_sentence_is_not_cut_while_a_word_is_still_spoken() -> None:
    # 0.5 s of silence at 11.5-12; the larger gap 2-4 lies under "One".
    words = [(" One", 0, 9), (" two", 1, 2), (" three", 4, 11.5), (" four.", 12, 16)]

    assert sentences(20, segment("One two three four.", 0, 17, *words)) == [
        ("One two three", 0, 11.5),
        ("four.", 12, 16),
    ]


# --- round 4: labels without words, and very long speech without punctuation --------


def test_a_label_segment_without_words_still_separates_its_neighbours() -> None:
    found = sentences(
        5,
        segment("Hello", 0, 1, ("Hello", 0, 1)),
        segment("[music]", 1, 1.2),
        segment("world.", 1.2, 2, ("world.", 1.2, 2)),
    )

    assert found == [("Hello world.", 0, 2)]


@pytest.mark.parametrize(
    ("first", "second"), [("Hello[music]", "world."), ("Hello", "[music]world.")]
)
def test_a_label_only_in_the_text_still_separates_segments(first: str, second: str) -> None:
    found = sentences(
        5,
        segment(first, 0, 1, ("Hello", 0, 1)),
        segment(second, 1, 2, ("world.", 1, 2)),
    )

    assert found == [("Hello world.", 0, 2)]


def test_words_that_lose_a_space_of_the_text_are_not_trusted() -> None:
    words = [("Hi", 1, 2), ("there.", 2, 3)]

    assert sentences(5, segment("Hi[music]there.", 0, 4, *words)) == [("Hi there.", 0, 4)]


def unpunctuated(count: int, pause: float) -> TranscriptSegment:
    words = [(f" w{i}", i * 0.5, (i + 1) * 0.5 - pause) for i in range(count)]
    return segment("".join(w for w, _, _ in words).strip(), 0, count * 0.5, *words)


def test_equal_pauses_are_cut_near_the_middle_not_into_scraps() -> None:
    found = sentences(60, unpunctuated(40, 0.1))

    assert [len(text.split()) for text, _, _ in found] == [20, 20]


def test_very_long_speech_does_not_break_the_chain() -> None:
    # Pauses that keep growing make every cut take the last possible place.
    words = [(f" w{i}", i * 0.5, (i + 1) * 0.5 - 0.1 - i * 0.0001 - 0.0005) for i in range(3000)]
    text = "".join(w for w, _, _ in words).strip()

    found = sentences(1500, segment(text, 0, 1500, *words))

    assert " ".join(t for t, _, _ in found) == text
    assert max(len(t.split()) for t, _, _ in found) <= 25


def test_the_split_step_reads_each_word_a_bounded_number_of_times() -> None:
    reads = 0

    class CountingWord(Word):
        def __getattribute__(self, name: str):  # type: ignore[no-untyped-def]
            nonlocal reads
            if name == "end_seconds":
                reads += 1
            return super().__getattribute__(name)

    words = tuple(CountingWord(f" w{i}", i * 0.5, (i + 1) * 0.5) for i in range(2000))
    context = PipelineContext(1000.0, [Piece("x", 0, 1000, words)])

    SplitSentences().process(context)

    assert reads < 20 * len(words)  # a count, not a clock: the same on every machine


def test_an_earlier_sentence_does_not_hide_a_pause_in_the_next_one() -> None:
    words = [(" One.", 0, 9), (" two", 1, 3), (" three.", 5, 7)]

    found = sentences(20, segment("One. two three.", 0, 10, *words))

    assert found == [("One.", 0, 9), ("two", 1, 3), ("three.", 5, 7)]


def test_an_earlier_sentence_does_not_lend_its_time_to_the_next_one() -> None:
    words = [(" One.", 0, 9), (" two.", 1, 1)]

    assert sentences(20, segment("One. two.", 0, 10, *words)) == [("One. two.", 0, 10)]


def test_an_untimed_word_under_one_still_spoken_is_not_a_sentence_of_its_own() -> None:
    words = [(" One", 0, 9), (" two", 1, 2), (" three.", 4, 4)]

    assert sentences(20, segment("One two three.", 0, 10, *words)) == [("One two three.", 0, 9)]


def test_a_long_sentence_is_not_cut_just_before_a_short_end() -> None:
    # The longest pause is before the last word, which lasts only 0.5 s.
    words = [(" a", 0, 8), (" b", 8.1, 15), (" c.", 15.6, 16.1)]

    assert sentences(20, segment("a b c.", 0, 17, *words)) == [("a", 0, 8), ("b c.", 8.1, 16.1)]


# --- round 5: segments joined although neither side brings a space ------------------


@pytest.mark.parametrize(
    ("first", "second", "joined"),
    [
        ("Hello", "world.", "Hello world."),
        ("Xin", "chào.", "Xin chào."),
        ("안녕", "하세요.", "안녕 하세요."),  # Korean does use spaces
        ("He said", "“go.”", "He said “go.”"),
        ("Hello", ", world.", "Hello, world."),
        ("It", "'s fine.", "It's fine."),
        ("well-", "known.", "well-known."),
        # A quote mark opens, closes or is an apostrophe: told apart by what is around it.
        ("He said", "'go now.'", "He said 'go now.'"),
        ("He said", "'so now.'", "He said 'so now.'"),  # starts like 's, but is a word
        ("He said 'go'", "then left.", "He said 'go' then left."),
        ("He said ’go’", "then left.", "He said ’go’ then left."),
        ("He met 'Paul'", "then left.", "He met 'Paul' then left."),  # not the French l'
        ('He said "go"', "then left.", 'He said "go" then left.'),
        ("He said '", "go now.'", "He said 'go now.'"),
        ('He said "', 'go now."', 'He said "go now."'),
        ("He said 'go", "' then left.", "He said 'go' then left."),
        ('He said "go', '" then left.', 'He said "go" then left.'),
        ("We", "'ll see.", "We'll see."),
        ("We", "’RE here.", "We’RE here."),
        ("J'", "aime.", "J'aime."),
        ("Aujourd", "'hui.", "Aujourd'hui."),
        ("dit qu’", "il part.", "dit qu’il part."),
        ("こん", "にちは。", "こんにちは。"),
        ("你好，", "安娜。", "你好，安娜。"),
        ("สวัส", "ดี.", "สวัสดี."),
        ("私はAnna", "です。", "私はAnnaです。"),
        ("私は", "Annaです。", "私はAnnaです。"),
    ],
)
def test_joined_segments_get_a_space_only_where_the_script_uses_one(
    first: str, second: str, joined: str
) -> None:
    found = sentences(5, segment(first, 0, 2, (first, 0, 2)), segment(second, 2, 4, (second, 2, 4)))

    assert found == [(joined, 0, 4)]


def test_a_short_sentence_joined_to_the_next_segment_gets_a_space() -> None:
    found = sentences(
        9, segment("Yes.", 0, 1, ("Yes.", 0, 1)), segment("I do.", 1, 4, ("I do.", 1, 4))
    )

    assert found == [("Yes. I do.", 0, 4)]


def test_a_word_without_a_space_inside_one_segment_is_trusted() -> None:
    words = [(" twenty", 0, 1), ("-one.", 1, 2)]

    assert sentences(5, segment("twenty-one.", 0, 2, *words)) == [("twenty-one.", 0, 2)]


def test_an_opening_quote_that_is_a_word_of_its_own_joins_the_next_segment() -> None:
    found = sentences(
        5,
        segment("He said '", 0, 2, ("He said ", 0, 1), ("'", 1, 2)),
        segment("go now.'", 2, 4, ("go", 2, 3), (" now.'", 3, 4)),
    )

    assert [text for text, _, _ in found] == ["He said 'go now.'"]


def test_a_closing_quote_that_is_a_word_of_its_own_ends_the_quotation() -> None:
    found = sentences(
        5,
        segment("He said 'go'", 0, 2, ("He said 'go", 0, 1), ("'", 1, 2)),
        segment("then left.", 2, 4, ("then left.", 2, 4)),
    )

    assert [text for text, _, _ in found] == ["He said 'go' then left."]


# Round 7: punctuation that is a segment of its own.


def one_word(text: str, start: float, end: float) -> TranscriptSegment:
    return segment(text.strip(), start, end, (text, start, end))


@pytest.mark.parametrize("dot_end", [2.1, 2.0])  # punctuation may take no time at all
def test_a_dot_in_its_own_segment_still_ends_the_sentence(dot_end: float) -> None:
    result = sentences(
        10, one_word(" Hello", 0, 2), one_word(".", 2, dot_end), one_word(" Next.", 2.2, 4)
    )

    assert result == [("Hello.", 0, dot_end), ("Next.", 2.2, 4)]


def test_an_opening_quote_in_its_own_segment_is_kept() -> None:
    result = sentences(
        10, one_word(" He said", 0, 1), one_word(" '", 1, 1.1), one_word("hello.'", 1.1, 3)
    )

    assert result == [("He said 'hello.'", 0, 3)]


def test_a_closing_quote_in_its_own_segment_joins_the_sentence_before() -> None:
    result = sentences(10, one_word(" He left.", 0, 2), one_word('"', 2, 2.1))

    assert result == [('He left."', 0, 2.1)]


def test_punctuation_alone_after_a_pause_is_not_a_sentence() -> None:
    result = sentences(
        20, one_word(" Hello.", 0, 2), one_word(" ...", 6, 7), one_word(" Next.", 10, 12)
    )

    assert result == [("Hello.", 0, 2), ("Next.", 10, 12)]


@pytest.mark.parametrize("segments", [[one_word(" ...", 0, 2)], [segment("...", 0, 2)]])
def test_a_transcript_of_punctuation_only_has_no_sentence(
    segments: list[TranscriptSegment],
) -> None:
    assert sentences(10, *segments) == []


def test_what_a_label_leaves_behind_is_still_dropped() -> None:
    result = sentences(10, one_word(" Hello", 0, 2), one_word(" [music].", 2, 3))

    assert result == [("Hello", 0, 2)]


def test_punctuation_does_not_join_a_segment_without_words() -> None:
    result = sentences(10, segment("Hello", 0, 2), one_word(".", 2, 2.1))

    assert result == [("Hello", 0, 2)]


def test_punctuation_with_impossible_word_times_is_dropped() -> None:
    nan = float("nan")
    result = sentences(10, one_word(" Hello.", 0, 2), segment("...", 5, 6, (" ...", nan, nan)))

    assert result == [("Hello.", 0, 2)]


# Round 8: a lone quote with no speech right before it can only open.


@pytest.mark.parametrize("quote", ['"', "'", "’"])
def test_a_lone_quote_opens_the_transcript(quote: str) -> None:
    result = sentences(10, one_word(quote, 0, 0.1), one_word("Hello.", 0.1, 2))

    assert result == [(f"{quote}Hello.", 0, 2)]


def test_a_lone_quote_after_a_pause_opens_the_next_sentence() -> None:
    result = sentences(
        10, one_word(" He left.", 0, 2), one_word('"', 4, 4.1), one_word("Hello.", 4.1, 6)
    )

    assert result == [("He left.", 0, 2), ('"Hello.', 4, 6)]


def test_a_lone_quote_after_a_short_sentence_and_a_pause_opens_the_next() -> None:
    # Since the review of PR #52 a short sentence is not merged across a pause.
    result = sentences(
        10, one_word(" Hi.", 0, 0.5), one_word('"', 2, 2.1), one_word("Hello.", 2.1, 4)
    )

    assert result == [("Hi.", 0, 0.5), ('"Hello.', 2, 4)]


def test_a_lone_quote_after_a_segment_without_words_opens() -> None:
    result = sentences(10, segment("Hi.", 0, 1), one_word('"', 1, 1.1), one_word("Hello.", 1.1, 3))

    assert result == [("Hi.", 0, 1), ('"Hello.', 1, 3)]


def test_a_suffix_after_a_pause_still_belongs_to_its_word() -> None:
    result = sentences(10, one_word(" It", 0, 1), one_word("'s", 2, 2.2), one_word(" me.", 2.2, 4))

    # No space is put before 's. The pause still splits the word: a known limit, as
    # a short piece is not merged across a pause (review of PR #52).
    assert result == [("It", 0, 1), ("'s me.", 2, 4)]


def test_a_lone_quote_after_a_pause_inside_unfinished_speech_opens() -> None:
    result = sentences(
        10, one_word(" He said", 0, 2), one_word('"', 4, 4.1), one_word("Hello.", 4.1, 6)
    )

    assert result == [("He said", 0, 2), ('"Hello.', 4, 6)]


def test_a_lone_quote_right_after_speech_still_closes() -> None:
    result = sentences(
        10, one_word(" It is 'so", 0, 1), one_word("'", 1, 1.1), one_word(" cool.", 1.1, 3)
    )

    assert result == [("It is 'so' cool.", 0, 3)]
