"""Lesson and Sentence: the rules that must not depend on the database."""

import uuid

import pytest

from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.exceptions import InvalidLessonError, InvalidSentenceError
from app.domain.value_objects.lesson_status import LessonStatus
from app.domain.value_objects.source_type import SourceType


def a_lesson() -> Lesson:
    return Lesson.create(
        owner_id=uuid.uuid4(),
        title="Weather report",
        source_type=SourceType.LOCAL_FILE,
        media_path="storage/media/abc.wav",
        language="en",
    )


def sentences(count: int = 2) -> list[Sentence]:
    return [
        Sentence(index=i, text=f"line {i}", start_seconds=i * 2.0, end_seconds=i * 2.0 + 2.0)
        for i in range(count)
    ]


# --- Sentence --------------------------------------------------------------


def test_a_sentence_cannot_end_before_it_starts() -> None:
    with pytest.raises(InvalidSentenceError):
        Sentence(index=0, text="hi", start_seconds=5.0, end_seconds=1.0)


def test_a_sentence_cannot_be_empty() -> None:
    with pytest.raises(InvalidSentenceError):
        Sentence(index=0, text="   ", start_seconds=0.0, end_seconds=1.0)


def test_a_sentence_cannot_start_before_the_recording() -> None:
    with pytest.raises(InvalidSentenceError):
        Sentence(index=0, text="hi", start_seconds=-1.0, end_seconds=1.0)


def test_duration_is_derived() -> None:
    assert Sentence(index=0, text="hi", start_seconds=1.5, end_seconds=4.0).duration_seconds == 2.5


# --- Lesson ----------------------------------------------------------------


def test_a_new_lesson_is_a_draft() -> None:
    lesson = a_lesson()

    assert lesson.status is LessonStatus.DRAFT
    assert lesson.sentences == []
    assert not lesson.is_ready


def test_a_lesson_needs_a_title() -> None:
    with pytest.raises(InvalidLessonError):
        Lesson.create(
            owner_id=uuid.uuid4(),
            title="  ",
            source_type=SourceType.LOCAL_FILE,
            media_path="x.wav",
            language="en",
        )


def test_an_unknown_source_type_is_rejected() -> None:
    with pytest.raises(InvalidLessonError, match="Unsupported source_type"):
        Lesson.create(
            owner_id=uuid.uuid4(),
            title="Weather report",
            source_type="upload",
            media_path="x.wav",
            language="en",
        )


def test_direct_construction_coerces_or_rejects_source_type() -> None:
    lesson = Lesson(
        id=uuid.uuid4(),
        owner_id=uuid.uuid4(),
        title="Weather report",
        source_type="local_file",
        media_path="x.wav",
        language="en",
    )
    assert lesson.source_type is SourceType.LOCAL_FILE

    with pytest.raises(InvalidLessonError, match="Unsupported source_type"):
        Lesson(
            id=uuid.uuid4(),
            owner_id=uuid.uuid4(),
            title="Weather report",
            source_type="upload",
            media_path="x.wav",
            language="en",
        )


def test_queuing_moves_it_to_processing() -> None:
    lesson = a_lesson()
    lesson.mark_processing()

    assert lesson.status is LessonStatus.PROCESSING


def test_it_cannot_be_queued_twice() -> None:
    """Two jobs for one lesson would transcribe the same audio twice."""
    lesson = a_lesson()
    lesson.mark_processing()

    with pytest.raises(InvalidLessonError):
        lesson.mark_processing()


def test_attaching_sentences_makes_it_ready() -> None:
    lesson = a_lesson()
    lesson.mark_processing()
    lesson.attach_sentences(sentences(3), duration_seconds=6.0)

    assert lesson.is_ready
    assert lesson.duration_seconds == 6.0
    assert [s.index for s in lesson.sentences] == [0, 1, 2]


def test_sentences_are_stored_in_order() -> None:
    lesson = a_lesson()
    lesson.attach_sentences(list(reversed(sentences(3))), duration_seconds=6.0)

    assert [s.index for s in lesson.sentences] == [0, 1, 2]


def test_a_gap_in_the_indexes_is_rejected() -> None:
    """A missing sentence would silently shift the whole dictation exercise."""
    lesson = a_lesson()
    broken = [sentences(1)[0], Sentence(index=2, text="late", start_seconds=4.0, end_seconds=6.0)]

    with pytest.raises(InvalidLessonError):
        lesson.attach_sentences(broken, duration_seconds=6.0)


def test_a_ready_lesson_needs_at_least_one_sentence() -> None:
    lesson = a_lesson()

    with pytest.raises(InvalidLessonError):
        lesson.attach_sentences([], duration_seconds=0.0)


def test_failing_keeps_the_reason() -> None:
    """Without the reason the user only sees a lesson stuck forever."""
    lesson = a_lesson()
    lesson.mark_processing()
    lesson.mark_failed("the model is down")

    assert lesson.status is LessonStatus.FAILED
    assert lesson.error_message == "the model is down"


def test_a_retry_clears_the_old_error() -> None:
    lesson = a_lesson()
    lesson.mark_failed("transient")
    lesson.mark_processing()

    assert lesson.error_message is None
