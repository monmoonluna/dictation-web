"""MergeShortCaptions: a caption cue that stops mid-sentence and is too short to hear
joins its neighbour. Cues with word times are the business of MergeShortOrSplitLong."""

from app.application.pipeline import build_segmenting_pipeline
from app.application.pipeline.context import Piece, PipelineContext, Word
from app.application.pipeline.merge_short_captions import MergeShortCaptions
from app.domain.entities.sentence import Sentence
from app.domain.ports.transcriber import TranscriptSegment


def run(*pieces: Piece) -> PipelineContext:
    context = PipelineContext(600.0, list(pieces))
    MergeShortCaptions().handle(context)
    return context


def spans(context: PipelineContext) -> list[tuple[str, float, float]]:
    return [(p.text, p.start_seconds, p.end_seconds) for p in context.pieces]


def test_a_tiny_cue_without_an_ending_joins_the_next_one() -> None:
    context = run(
        Piece("rain is wet droplets that fall from the", 14.11, 14.12),
        Piece("clouds in the", 14.12, 16.03),
    )

    assert spans(context) == [
        ("rain is wet droplets that fall from the clouds in the", 14.11, 16.03)
    ]


def test_a_short_cue_keeps_joining_until_it_is_long_enough() -> None:
    context = run(
        Piece("one", 0, 0.4),
        Piece("two", 0.4, 0.8),
        Piece("three", 0.8, 1.2),
        Piece("four", 1.2, 1.8),
        Piece("five and more words", 1.8, 4.0),
    )

    assert spans(context) == [("one two three four", 0, 1.8), ("five and more words", 1.8, 4.0)]


def test_a_short_cue_that_ends_a_sentence_stays_alone() -> None:
    # "Yes." is a whole sentence: short is fine, joining it would make two sentences one.
    context = run(Piece("Yes.", 0, 0.5), Piece("It is late and dark.", 0.5, 3.0))

    assert [p.text for p in context.pieces] == ["Yes.", "It is late and dark."]


def test_a_cue_that_is_long_enough_stays_alone() -> None:
    context = run(Piece("sky when it rains", 0, 2.0), Piece("we can hear the", 2.0, 4.0))

    assert len(context.pieces) == 2


def test_a_pause_between_the_cues_stops_the_merge() -> None:
    context = run(Piece("from the", 0, 0.3), Piece("clouds in the sky", 5.0, 7.0))

    assert len(context.pieces) == 2


def test_the_merge_never_makes_a_cue_too_long() -> None:
    long_cue = Piece("word " * 20, 0.5, 15.2)  # 14.7 s: one more second would pass 15 s
    context = run(Piece("from the", 0, 0.5), long_cue)

    assert len(context.pieces) == 2


def test_a_short_cue_at_the_end_joins_the_one_before() -> None:
    context = run(Piece("sky when it rains we can hear", 0, 3.0), Piece("the", 3.0, 3.1))

    assert spans(context) == [("sky when it rains we can hear the", 0, 3.1)]


def test_cues_with_word_times_are_left_to_the_word_based_step() -> None:
    words = (Word(" from", 0, 0.1), Word(" the", 0.1, 0.2))
    piece = Piece("from the", 0, 0.2, words)
    context = run(piece, Piece("clouds in the sky", 0.2, 2.5))

    assert context.pieces[0] is piece
    assert len(context.pieces) == 2


def test_no_pieces_is_not_an_error() -> None:
    assert run().pieces == []


def test_the_whole_chain_leaves_no_clip_too_short_to_hear_for_auto_captions() -> None:
    segments = (
        TranscriptSegment("rain is wet droplets that fall from the", 14.11, 14.12),
        TranscriptSegment("clouds in the", 14.12, 16.029),
        TranscriptSegment("sky when it rains we can hear the", 16.039, 18.67),
    )
    context = PipelineContext.from_segments(segments, 60.0)
    build_segmenting_pipeline().handle(context)

    assert [s.text for s in context.sentences] == [
        "rain is wet droplets that fall from the clouds in the",
        "sky when it rains we can hear the",
    ]
    assert context.sentences[0] == Sentence(
        0, "rain is wet droplets that fall from the clouds in the", 14.11, 16.029
    )
