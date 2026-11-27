"""Tests for LessonFacade."""

from uuid import uuid4

from app.application.facades.lesson_facade import LessonFacade
from app.application.facades.practice_facade import PracticeFacade
from app.domain.value_objects.reference_sentence import ReferenceSentence
from tests.fakes.in_memory_practice import (
    InMemoryAttemptRepository,
    InMemoryPracticeSessionRepository,
    InMemorySentenceReader,
)


async def test_lesson_facade_get_result() -> None:
    user_id = uuid4()
    lesson_id = uuid4()
    s1 = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                id=s1, lesson_id=lesson_id, text="Hi", start_seconds=0.0, end_seconds=1.0
            )
        ]
    )
    practice = PracticeFacade(session_repo, attempt_repo, reader)
    lesson_facade = LessonFacade(session_repo, attempt_repo, reader)

    started = await practice.start(user_id, lesson_id)
    await practice.submit(user_id, started.session_id, s1, "hi")
    await practice.finish(user_id, started.session_id)

    result = await lesson_facade.get_result(user_id, started.session_id)
    assert result.total_score == 1.0
    assert result.total_score_percent == 100
