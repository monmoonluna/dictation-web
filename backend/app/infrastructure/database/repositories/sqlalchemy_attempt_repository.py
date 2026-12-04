"""SQLAlchemy implementation of AttemptRepository."""

import uuid
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.attempt import Attempt, AttemptStatus
from app.domain.ports.attempt_repository import AttemptRepository
from app.domain.value_objects.word_diff import WordDiffItem, WordOp
from app.infrastructure.database.models.attempt_model import AttemptModel
from app.infrastructure.database.models.attempt_word_error_model import AttemptWordErrorModel


def attempt_model_to_entity(model: AttemptModel) -> Attempt:
    """Map AttemptModel to Attempt domain entity."""
    diff = [
        WordDiffItem(
            op=WordOp(item["op"]),
            expected=item.get("expected"),
            actual=item.get("actual"),
            position=int(item["position"]),
        )
        for item in (model.word_diff or [])
    ]
    return Attempt(
        id=model.id,
        session_id=model.session_id,
        lesson_id=model.lesson_id,
        user_id=model.user_id,
        sentence_index=model.sentence_index,
        reference_text=model.reference_text,
        typed_text=model.typed_text,
        score=model.score,
        strategy_name=model.strategy_name,
        status=AttemptStatus(model.status),
        hints_used=model.hints_used,
        word_diff=diff,
        cloze_indexes=[int(i) for i in (model.cloze_indexes or [])],
        created_at=model.created_at,
    )


def attempt_entity_to_model(entity: Attempt) -> AttemptModel:
    """Map Attempt domain entity to AttemptModel."""
    diff_json: list[dict[str, Any]] = [
        {
            "op": item.op.value,
            "expected": item.expected,
            "actual": item.actual,
            "position": item.position,
        }
        for item in entity.word_diff
    ]
    return AttemptModel(
        id=entity.id,
        session_id=entity.session_id,
        lesson_id=entity.lesson_id,
        user_id=entity.user_id,
        sentence_index=entity.sentence_index,
        reference_text=entity.reference_text,
        typed_text=entity.typed_text,
        score=entity.score,
        strategy_name=entity.strategy_name,
        status=entity.status.value,
        hints_used=entity.hints_used,
        word_diff=diff_json,
        cloze_indexes=list(entity.cloze_indexes),
        created_at=entity.created_at,
    )


MAX_WORD_ERROR_LEN = 128


def _truncate_word(word: str | None) -> str | None:
    if word is None:
        return None
    return word[:MAX_WORD_ERROR_LEN]


def extract_word_errors(entity: Attempt) -> list[AttemptWordErrorModel]:
    """Create AttemptWordErrorModel rows for every non-correct item in word_diff."""
    return [
        AttemptWordErrorModel(
            id=uuid.uuid4(),
            attempt_id=entity.id,
            expected_word=_truncate_word(item.expected),
            typed_word=_truncate_word(item.actual),
            error_type=item.op.value,
        )
        for item in entity.word_diff
        if item.op != WordOp.CORRECT
    ]


class SqlAlchemyAttemptRepository(AttemptRepository):
    """Async SQLAlchemy repository for Attempt entities."""

    def __init__(self, session: AsyncSession) -> None:
        self._db = session

    async def find_by_id(self, entity_id: UUID) -> Attempt | None:
        row = await self._db.get(AttemptModel, entity_id)
        return attempt_model_to_entity(row) if row is not None else None

    async def find_all(self) -> list[Attempt]:
        result = await self._db.execute(select(AttemptModel))
        return [attempt_model_to_entity(row) for row in result.scalars().all()]

    async def save(self, entity: Attempt) -> Attempt:
        model = attempt_entity_to_model(entity)
        self._db.add(model)
        for err in extract_word_errors(entity):
            self._db.add(err)
        await self._db.flush()
        return attempt_model_to_entity(model)

    async def update(self, entity_id: UUID, changes: dict[str, object]) -> Attempt:
        row = await self._db.get(AttemptModel, entity_id)
        if row is None:
            raise ValueError(f"Attempt {entity_id} not found")
        for key, value in changes.items():
            setattr(row, key, value)
        await self._db.flush()
        return attempt_model_to_entity(row)

    async def delete(self, entity_id: UUID) -> None:
        await self._db.execute(delete(AttemptModel).where(AttemptModel.id == entity_id))
        await self._db.flush()

    async def list_by_lesson(
        self,
        user_id: UUID,
        lesson_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Attempt], int]:
        where_clause = (
            AttemptModel.user_id == user_id,
            AttemptModel.lesson_id == lesson_id,
        )
        total = int(
            (await self._db.execute(select(func.count()).where(*where_clause))).scalar_one()
        )
        stmt = (
            select(AttemptModel)
            .where(*where_clause)
            .order_by(AttemptModel.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self._db.execute(stmt)
        return [attempt_model_to_entity(row) for row in result.scalars().all()], total

    async def list_by_session(self, session_id: UUID) -> list[Attempt]:
        stmt = (
            select(AttemptModel)
            .where(AttemptModel.session_id == session_id)
            .order_by(AttemptModel.created_at.asc())
        )
        result = await self._db.execute(stmt)
        return [attempt_model_to_entity(row) for row in result.scalars().all()]

    async def find_latest_by_session_and_sentence(
        self,
        session_id: UUID,
        sentence_index: int,
    ) -> Attempt | None:
        stmt = (
            select(AttemptModel)
            .where(
                AttemptModel.session_id == session_id,
                AttemptModel.sentence_index == sentence_index,
            )
            .order_by(AttemptModel.created_at.desc())
            .limit(1)
        )
        row = (await self._db.execute(stmt)).scalar_one_or_none()
        return attempt_model_to_entity(row) if row is not None else None
