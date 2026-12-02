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
        (1, 1),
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
