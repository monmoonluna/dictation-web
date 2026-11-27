"""Unit tests for GetHint use case."""

from uuid import uuid4

from app.application.use_cases.practice.get_hint import GetHint
from app.application.use_cases.practice.start_session import StartSession
from app.application.use_cases.practice.submit_attempt import SubmitAttempt
from app.domain.value_objects.reference_sentence import ReferenceSentence
from tests.fakes.in_memory_practice import (
    InMemoryAttemptRepository,
    InMemoryPracticeSessionRepository,
    InMemorySentenceReader,
)


async def test_get_hint_increments_counter_and_persists_into_attempt() -> None:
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
                text="She sells sea shells by the sea shore.",
                start_seconds=0.0,
                end_seconds=3.5,
            )
        ]
    )

    started = await StartSession(session_repo, reader).execute(user_id, lesson_id)
    hint_uc = GetHint(session_repo, attempt_repo, reader)

    h1 = await hint_uc.execute(user_id, started.session_id, sentence_id, level=1)
    assert h1.text == "8 words"
    assert h1.hints_used == 1

    h2 = await hint_uc.execute(user_id, started.session_id, sentence_id, level=2)
    assert h2.hints_used == 2

    attempt = await SubmitAttempt(session_repo, attempt_repo, reader).execute(
        user_id, started.session_id, sentence_id, "she sell"
    )
    assert attempt.hints_used == 2
