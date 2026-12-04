"""ValidateTimestamps, and the whole chain from segments to sentences."""

import math

import pytest

from app.application.pipeline import build_segmenting_pipeline
from app.application.pipeline.context import Piece, PipelineContext, Word
from app.application.pipeline.validate_timestamps import ValidateTimestamps
from app.domain.entities.sentence import Sentence
from app.domain.ports.transcriber import TranscriptSegment


def validate(*pieces: Piece, duration: float = 4.52) -> PipelineContext:
    context = PipelineContext(duration, list(pieces))
    ValidateTimestamps().handle(context)
    return context


def test_valid_pieces_become_sentences_numbered_from_zero() -> None:
    assert validate(Piece("A.", 0, 1), Piece("B.", 1, 4.52)).sentences == [
        Sentence(0, "A.", 0, 1),
        Sentence(1, "B.", 1, 4.52),
    ]


def test_an_end_after_the_audio_is_cut_to_its_length() -> None:
    # Seen with real Whisper: end 5.00 s for 4.52 s of audio.
    assert validate(Piece("A.", 0, 5.0)).sentences == [Sentence(0, "A.", 0, 4.52)]


def test_a_start_before_the_audio_is_moved_to_zero() -> None:
    assert validate(Piece("A.", -0.2, 1)).sentences == [Sentence(0, "A.", 0, 1)]


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (2, 1),
        (4.52, 5),  # nothing left inside the audio
        (6, 7),
        (-2, -1),
        (math.nan, 1),
        (0, math.nan),
        (0, math.inf),
        (-math.inf, 1),
    ],
)
def test_an_unusable_piece_is_dropped_and_the_rest_renumbered(start: float, end: float) -> None:
    context = validate(Piece("Bad.", start, end), Piece("Good.", 1, 2))

    assert context.sentences == [Sentence(0, "Good.", 1, 2)]
    assert len(context.warnings) == 1
    assert "Bad" not in context.warnings[0]  # the log never carries the user's text


def test_sentences_are_ordered_by_start_and_overlaps_are_kept() -> None:
    context = validate(Piece("B.", 1, 3), Piece("A.", 0, 2))

    assert context.sentences == [Sentence(0, "A.", 0, 2), Sentence(1, "B.", 1, 3)]


def test_an_empty_span_is_stretched_to_the_next_start() -> None:
    # Review PR #52: a cue with in == out used to be dropped with its text.
    context = validate(Piece("Hello.", 1, 1), Piece("Next.", 1.6, 3))

    assert context.sentences == [Sentence(0, "Hello.", 1, 1.6), Sentence(1, "Next.", 1.6, 3)]


def test_an_empty_span_is_stretched_by_at_most_one_second() -> None:
    assert validate(Piece("Hello.", 1, 1), Piece("Late.", 3, 4)).sentences[0] == Sentence(
        0, "Hello.", 1, 2
    )


def test_an_empty_span_is_not_stretched_past_the_audio() -> None:
    assert validate(Piece("A.", 4.2, 4.2)).sentences == [Sentence(0, "A.", 4.2, 4.52)]


def test_a_piece_starting_at_the_same_time_is_not_the_next_start() -> None:
    # Only a later start bounds the stretch; an equal one is ignored.
    context = validate(Piece("A.", 1, 1), Piece("B.", 1, 2))

    assert context.sentences == [Sentence(0, "A.", 1, 2), Sentence(1, "B.", 1, 2)]


def test_an_empty_span_at_the_end_of_the_audio_is_dropped() -> None:
    assert validate(Piece("A.", 4.52, 4.52)).sentences == []


def test_a_piece_squeezed_to_nothing_by_the_audio_is_not_stretched() -> None:
    # Wholly before the audio: stretching would place speech where it never was.
    assert validate(Piece("A.", -1, 0)).sentences == []


def test_the_whole_chain_keeps_a_one_word_segment_of_no_time() -> None:
    word = Word(" Hello.", 1.0, 1.0)
    context = run_chain(TranscriptSegment(" Hello.", 1.0, 1.0, (word,)), duration=10.0)

    assert [s.text for s in context.sentences] == ["Hello."]


def test_a_stretched_span_is_never_too_short_to_hear() -> None:
    context = validate(Piece("Hello there.", 1, 1), Piece("Next.", 1.001, 3))

    assert context.sentences[0] == Sentence(0, "Hello there.", 1, 1.5)


def test_a_dropped_piece_does_not_bound_the_stretch() -> None:
    context = validate(Piece("A.", 1, 1), Piece("Bad.", 1.6, 0.5), Piece("Nan.", 1.7, math.nan))

    assert context.sentences == [Sentence(0, "A.", 1, 2)]


def test_the_next_start_is_found_among_unordered_pieces() -> None:
    context = validate(Piece("A.", 1, 1), Piece("C.", 3, 4), Piece("B.", 1.6, 2))

    assert context.sentences[0] == Sentence(0, "A.", 1, 1.6)


def test_an_empty_span_before_the_audio_is_not_moved_into_it() -> None:
    assert validate(Piece("A.", -5, -5)).sentences == []


def test_audio_of_zero_length_gives_no_sentence() -> None:
    assert validate(Piece("A.", 0, 1), duration=0).sentences == []


# --- the whole chain --------------------------------------------------------------


def run_chain(*segments: TranscriptSegment, duration: float = 4.52) -> PipelineContext:
    context = PipelineContext.from_segments(segments, duration)
    build_segmenting_pipeline().handle(context)
    return context


def test_segments_without_words_become_one_sentence_each() -> None:
    context = run_chain(
        TranscriptSegment("[music]", 0, 1),
        TranscriptSegment(" Hello.\x00  You. ", 1, 2),
        TranscriptSegment("Bye.", 2, 5.0),
    )

    assert context.sentences == [Sentence(0, "Hello. You.", 1, 2), Sentence(1, "Bye.", 2, 4.52)]


@pytest.mark.parametrize("segments", [(), (TranscriptSegment(" ", 0, 1),)])
def test_empty_input_gives_no_sentence(segments: tuple[TranscriptSegment, ...]) -> None:
    assert run_chain(*segments).sentences == []


def test_words_give_exact_sentence_times() -> None:
    words = (
        Word(" One", 0.2, 1.0),
        Word(" two.", 1.0, 2.0),
        Word(" Three", 2.1, 3.0),
        Word(" four.", 3.0, 5.0),
    )
    context = PipelineContext(4.52, [Piece("One two. Three four.", 0, 5, words)])

    build_segmenting_pipeline().handle(context)

    assert context.sentences == [
        Sentence(0, "One two.", 0.2, 2.0),
        Sentence(1, "Three four.", 2.1, 4.52),
    ]


def test_one_chain_can_serve_many_jobs() -> None:
    chain = build_segmenting_pipeline()
    for text in ("First.", "Second."):
        context = PipelineContext.from_segments([TranscriptSegment(text, 0, 1)], 2.0)
        chain.handle(context)
        assert [s.text for s in context.sentences] == [text]


def test_the_chain_also_merges_short_sentences() -> None:
    words = (Word(" Yes.", 0, 0.5), Word(" I", 0.5, 1), Word(" agree.", 1, 2))
    context = PipelineContext(4.52, [Piece("Yes. I agree.", 0, 2, words)])

    build_segmenting_pipeline().handle(context)

    assert context.sentences == [Sentence(0, "Yes. I agree.", 0, 2)]
