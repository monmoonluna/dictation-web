"""Unit tests for entity <-> SQLAlchemy model mappers (no database required)."""

from datetime import UTC, datetime
from uuid import uuid4

from app.domain.entities.attempt import Attempt, AttemptStatus
from app.domain.entities.practice_session import PracticeMode, PracticeSession
from app.domain.value_objects.word_diff import WordDiffItem, WordOp
from app.infrastructure.database.repositories.sqlalchemy_attempt_repository import (
    attempt_entity_to_model,
    attempt_model_to_entity,
    extract_word_errors,
)
from app.infrastructure.database.repositories.sqlalchemy_practice_session_repository import (
    session_entity_to_model,
    session_model_to_entity,
)


def test_practice_session_mapper_round_trip() -> None:
    entity = PracticeSession(
        id=uuid4(),
        user_id=uuid4(),
        lesson_id=uuid4(),
        mode=PracticeMode.FULL,
        strategy_name="word_by_word",
        difficulty=None,
        hint_counts={0: 2},
        started_at=datetime.now(UTC),
        finished_at=None,
        total_score=None,
    )

    model = session_entity_to_model(entity)
    restored = session_model_to_entity(model)

    assert restored == entity


def test_attempt_mapper_round_trip_and_word_error_extraction() -> None:
    diff = [
        WordDiffItem(op=WordOp.CORRECT, expected="she", actual="she", position=0),
        WordDiffItem(op=WordOp.WRONG, expected="sells", actual="sell", position=1),
        WordDiffItem(op=WordOp.MISSING, expected="the", actual=None, position=2),
        WordDiffItem(op=WordOp.EXTRA, expected=None, actual="very", position=3),
    ]
    entity = Attempt(
        id=uuid4(),
        session_id=uuid4(),
        lesson_id=uuid4(),
        user_id=uuid4(),
        sentence_index=0,
        reference_text="She sells the",
        typed_text="she sell very",
        score=0.5,
        strategy_name="word_by_word",
        status=AttemptStatus.SUBMITTED,
        hints_used=1,
        word_diff=diff,
        cloze_indexes=[1],
        created_at=datetime.now(UTC),
    )

    model = attempt_entity_to_model(entity)
    restored = attempt_model_to_entity(model)
    assert restored == entity

    errors = extract_word_errors(entity)
    assert len(errors) == 3
    assert [(e.error_type, e.expected_word, e.typed_word) for e in errors] == [
        ("wrong", "sells", "sell"),
        ("missing", "the", None),
        ("extra", None, "very"),
    ]


def test_extract_word_errors_truncates_overlong_tokens() -> None:
    long_word = "x" * 200
    entity = Attempt(
        id=uuid4(),
        session_id=None,
        lesson_id=uuid4(),
        user_id=uuid4(),
        sentence_index=0,
        reference_text="ok",
        typed_text=long_word,
        score=0.0,
        strategy_name="word_by_word",
        status=AttemptStatus.SUBMITTED,
        hints_used=0,
        word_diff=[WordDiffItem(op=WordOp.WRONG, expected="ok", actual=long_word, position=0)],
        created_at=datetime.now(UTC),
    )

    errors = extract_word_errors(entity)
    assert len(errors) == 1
    assert errors[0].typed_word is not None
    assert len(errors[0].typed_word) == 128
