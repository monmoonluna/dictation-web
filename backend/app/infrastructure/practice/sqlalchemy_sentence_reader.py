"""SQLAlchemy SentenceReader backed by lessons and sentences tables."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.exceptions.errors import LessonNotFoundError
from app.domain.ports.sentence_reader import ReferenceSentence, SentenceReader
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.infrastructure.database.models.lesson_model import LessonModel
from app.infrastructure.database.models.sentence_model import SentenceModel


class SqlAlchemySentenceReader(SentenceReader):
    """Read-only SentenceReader querying `lessons` and `sentences` tables."""

    def __init__(self, session: AsyncSession) -> None:
        self._db = session

    async def ensure_lesson_readable(self, lesson_id: UUID, user_id: UUID) -> None:
        row = await self._db.get(LessonModel, lesson_id)
        if row is None or (
            row.owner_id != user_id and row.visibility != LessonVisibility.PUBLIC.value
        ):
            raise LessonNotFoundError(f"Lesson {lesson_id} not found.")

    async def get_sentence(self, lesson_id: UUID, index: int) -> ReferenceSentence | None:
        stmt = select(SentenceModel).where(
            SentenceModel.lesson_id == lesson_id,
            SentenceModel.index == index,
        )
        row = (await self._db.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return ReferenceSentence(
            lesson_id=row.lesson_id,
            index=row.index,
            text=row.text,
            start_seconds=row.start_seconds,
            end_seconds=row.end_seconds,
        )

    async def list_by_lesson(self, lesson_id: UUID) -> list[ReferenceSentence]:
        stmt = (
            select(SentenceModel)
            .where(SentenceModel.lesson_id == lesson_id)
            .order_by(SentenceModel.index.asc())
        )
        rows = (await self._db.execute(stmt)).scalars().all()
        return [
            ReferenceSentence(
                lesson_id=row.lesson_id,
                index=row.index,
                text=row.text,
                start_seconds=row.start_seconds,
                end_seconds=row.end_seconds,
            )
            for row in rows
        ]
