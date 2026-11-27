"""Unit tests for SkipSentence use case."""

from uuid import uuid4

from app.application.use_cases.practice.skip_sentence import SkipSentence
from app.application.use_cases.practice.start_session import StartSession
from app.domain.entities.attempt import AttemptStatus
from app.domain.value_objects.reference_sentence import ReferenceSentence
from tests.fakes.in_memory_practice import (
    InMemoryAttemptRepository,
    InMemoryPracticeSessionRepository,
    InMemorySentenceReader,
)


async def test_skip_sentence_records_zero_score() -> None:
    user_id = uuid4()
    lesson_id = uuid4()
    sentence_id = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                id=sentence_id,
                lesson_id=lesson_id,
                text="Hello",
                start_seconds=0.0,
                end_seconds=1.0,
            )
        ]
    )

    started = await StartSession(session_repo, reader).execute(user_id, lesson_id)
    skipped = await SkipSentence(session_repo, attempt_repo, reader).execute(
        user_id, started.session_id, sentence_id
    )

    assert skipped.score == 0.0
    assert skipped.status == AttemptStatus.SKIPPED
