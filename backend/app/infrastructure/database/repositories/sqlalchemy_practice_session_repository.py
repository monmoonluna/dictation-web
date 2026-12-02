"""SQLAlchemy implementation of PracticeSessionRepository."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.practice_session import PracticeMode, PracticeSession
from app.domain.ports.practice_session_repository import PracticeSessionRepository
from app.infrastructure.database.models.practice_session_model import PracticeSessionModel


def session_model_to_entity(model: PracticeSessionModel) -> PracticeSession:
    """Map PracticeSessionModel to PracticeSession domain entity."""
    hint_counts = {int(k): int(v) for k, v in (model.hint_counts or {}).items()}
    return PracticeSession(
        id=model.id,
        user_id=model.user_id,
        lesson_id=model.lesson_id,
        mode=PracticeMode(model.mode),
        strategy_name=model.strategy_name,
        difficulty=model.difficulty,
        hint_counts=hint_counts,
        started_at=model.started_at,
        finished_at=model.finished_at,
        total_score=model.total_score,
    )


def session_entity_to_model(entity: PracticeSession) -> PracticeSessionModel:
    """Map PracticeSession domain entity to PracticeSessionModel."""
    return PracticeSessionModel(
        id=entity.id,
        user_id=entity.user_id,
        lesson_id=entity.lesson_id,
        mode=entity.mode.value,
        strategy_name=entity.strategy_name,
        difficulty=entity.difficulty,
        hint_counts={str(k): v for k, v in entity.hint_counts.items()},
        started_at=entity.started_at,
        finished_at=entity.finished_at,
        total_score=entity.total_score,
    )


class SqlAlchemyPracticeSessionRepository(PracticeSessionRepository):
    """Async SQLAlchemy repository for PracticeSession entities."""

    def __init__(self, session: AsyncSession) -> None:
        self._db = session

    async def find_by_id(self, entity_id: UUID) -> PracticeSession | None:
        row = await self._db.get(PracticeSessionModel, entity_id)
        return session_model_to_entity(row) if row is not None else None

    async def find_all(self) -> list[PracticeSession]:
        result = await self._db.execute(select(PracticeSessionModel))
        return [session_model_to_entity(row) for row in result.scalars().all()]

    async def save(self, entity: PracticeSession) -> PracticeSession:
        model = session_entity_to_model(entity)
        self._db.add(model)
        await self._db.flush()
        return session_model_to_entity(model)

    async def update(self, entity_id: UUID, changes: dict[str, object]) -> PracticeSession:
        row = await self._db.get(PracticeSessionModel, entity_id)
        if row is None:
            raise ValueError(f"PracticeSession {entity_id} not found")
        for key, value in changes.items():
            if key == "hint_counts" and isinstance(value, dict):
                row.hint_counts = {str(k): int(v) for k, v in value.items()}
            elif key == "mode" and isinstance(value, PracticeMode):
                row.mode = value.value
            elif key == "finished_at" and isinstance(value, datetime | None):
                row.finished_at = value
            else:
                setattr(row, key, value)
        await self._db.flush()
        return session_model_to_entity(row)

    async def delete(self, entity_id: UUID) -> None:
        await self._db.execute(
            delete(PracticeSessionModel).where(PracticeSessionModel.id == entity_id)
        )
        await self._db.flush()

    async def finish_if_active(
        self,
        session_id: UUID,
        finished_at: datetime,
        total_score: float,
    ) -> PracticeSession | None:
        stmt = (
            update(PracticeSessionModel)
            .where(
                PracticeSessionModel.id == session_id,
                PracticeSessionModel.finished_at.is_(None),
            )
            .values(finished_at=finished_at, total_score=total_score)
            .returning(PracticeSessionModel)
        )
        row = (await self._db.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        await self._db.flush()
        return session_model_to_entity(row)

    async def increment_hint(self, session_id: UUID, sentence_index: int) -> int:
        stmt = (
            select(PracticeSessionModel)
            .where(PracticeSessionModel.id == session_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        row = (await self._db.execute(stmt)).scalar_one_or_none()
        if row is None:
            raise ValueError(f"PracticeSession {session_id} not found")
        counts = dict(row.hint_counts or {})
        key = str(sentence_index)
        new_count = int(counts.get(key, 0)) + 1
        counts[key] = new_count
        row.hint_counts = counts
        await self._db.flush()
        return new_count
