"""MediaPreparer port (C's view of B's ingestion) and its fake.

The handler only needs normalized audio, its duration and, when the source has
them, timed captions. These tests pin that contract without FFmpeg or B's code.
"""

import uuid

import pytest

from app.application.ports.media_preparer import MediaPreparer, PreparedMedia
from app.domain.entities.lesson import Lesson
from app.domain.exceptions import DomainError, MediaPreparationError
from app.domain.ports.media_source import MediaFile
from app.domain.ports.transcriber import TranscriptSegment
from app.infrastructure.media.fake_media_preparer import FakeMediaPreparer

AUDIO = MediaFile(buffer=b"RIFF....WAVE", mime_type="audio/wav", filename="a.wav")


def make_lesson() -> Lesson:
    return Lesson.create(
        owner_id=uuid.uuid4(),
        title="Demo",
        source_type="local_file",
        media_path="uploads/a.mp3",
        language="en",
    )


def test_prepared_media_without_captions_means_transcription_is_needed():
    prepared = PreparedMedia(audio=AUDIO, duration_seconds=12.5)
    assert prepared.captions is None
    assert prepared.has_timed_captions is False


def test_prepared_media_with_captions_can_skip_transcription():
    captions = (TranscriptSegment("Hello there.", 0.0, 1.5),)
    prepared = PreparedMedia(audio=AUDIO, duration_seconds=12.5, captions=captions)
    assert prepared.has_timed_captions is True


def test_empty_caption_list_does_not_count_as_timed_captions():
    prepared = PreparedMedia(audio=AUDIO, duration_seconds=12.5, captions=())
    assert prepared.has_timed_captions is False


@pytest.mark.parametrize(
    "duration", [0, 0.0, -1.0, float("nan"), float("inf"), None, "42.5", True, 10**400]
)
def test_prepared_media_rejects_impossible_duration(duration):
    with pytest.raises(MediaPreparationError) as caught:
        PreparedMedia(audio=AUDIO, duration_seconds=duration)
    assert caught.value.permanent is True


@pytest.mark.parametrize("duration", [None, "42.5", -1.0])
def test_an_impossible_duration_is_logged_but_not_shown_to_the_user(duration, caplog):
    with pytest.raises(MediaPreparationError) as caught:
        PreparedMedia(audio=AUDIO, duration_seconds=duration)
    assert str(caught.value) == "Impossible media duration"
    assert repr(duration) in caplog.text
    assert type(duration).__name__ in caplog.text


def test_a_long_impossible_duration_is_cut_in_the_log(caplog):
    with pytest.raises(MediaPreparationError):
        PreparedMedia(audio=AUDIO, duration_seconds="x" * 1000)  # type: ignore[arg-type]
    assert "x" * 50 in caplog.text
    assert "x" * 100 not in caplog.text


def test_an_impossible_duration_without_a_repr_is_logged_by_type(caplog):
    # repr() of an int over 4300 digits raises ValueError; the log must not fail on it.
    with pytest.raises(MediaPreparationError):
        PreparedMedia(audio=AUDIO, duration_seconds=10**5000)
    assert "impossible media duration: int <no repr>" in caplog.messages


async def test_fake_returns_configured_media_and_keeps_no_history():
    # The demo worker holds one fake for its whole life: a list of every lesson
    # would grow with each job. Recording calls is the tests' job (a spy).
    lesson = make_lesson()
    fake = FakeMediaPreparer(PreparedMedia(audio=AUDIO, duration_seconds=3.0))

    for _ in range(3):
        result = await fake.prepare(lesson)

    assert isinstance(fake, MediaPreparer)
    assert result.audio == AUDIO
    assert not hasattr(fake, "prepared_lessons")


async def test_fake_default_gives_short_audio_without_captions():
    result = await FakeMediaPreparer().prepare(make_lesson())
    assert result.duration_seconds > 0
    assert result.has_timed_captions is False


async def test_fake_can_fail_like_a_broken_file():
    fake = FakeMediaPreparer(error=MediaPreparationError("corrupt file", permanent=True))
    with pytest.raises(MediaPreparationError) as caught:
        await fake.prepare(make_lesson())
    assert caught.value.permanent is True


def test_preparation_error_is_a_domain_error_and_transient_by_default():
    error = MediaPreparationError("storage timed out")
    assert isinstance(error, DomainError)
    assert error.permanent is False
    assert error.code == "MEDIA_PREPARATION_FAILED"
