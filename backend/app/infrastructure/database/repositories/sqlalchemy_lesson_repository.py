"""SQLAlchemy LessonRepository.

The only place in the project that knows the lessons/sentences table layout.
Everything above it sees `Lesson` and `Sentence`.
"""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.repositories.lesson_repository import (
    LessonPage,
    LessonQuery,
    LessonRepository,
)
from app.domain.value_objects.lesson_level import LessonLevel
from app.domain.value_objects.lesson_status import LessonStatus
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.infrastructure.database.models.lesson_model import LessonModel
from app.infrastructure.database.models.sentence_model import SentenceModel


class SqlAlchemyLessonRepository(LessonRepository):
    # Entity field name -> column name. Keeps DB column names out of the
    # application layer, the same way the user repository does.
    COLUMN_BY_FIELD = {
        "title": "title",
        "status": "status",
        "media_path": "media_path",
        "language": "language",
        "duration_seconds": "duration_seconds",
        "error_message": "error_message",
        "visibility": "visibility",
        "level": "level",
        "tags": "tags",
    }

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, entity_id: UUID) -> Lesson | None:
        model = await self._session.get(LessonModel, entity_id)
        return self._to_entity(model) if model else None

    async def find_all(self) -> list[Lesson]:
        result = await self._session.execute(
            select(LessonModel).order_by(LessonModel.created_at.desc())
        )
        return [self._to_entity(model) for model in result.scalars()]

    async def find_by_owner(self, owner_id: UUID) -> list[Lesson]:
        result = await self._session.execute(
            select(LessonModel)
            .where(LessonModel.owner_id == owner_id)
            .order_by(LessonModel.created_at.desc())
        )
        return [self._to_entity(model) for model in result.scalars()]

    async def search(self, query: LessonQuery) -> LessonPage:
        conditions = []
        if query.owner_id is not None:
            conditions.append(LessonModel.owner_id == query.owner_id)
        if query.visibility is not None:
            conditions.append(LessonModel.visibility == query.visibility.value)
        if query.status is not None:
            conditions.append(LessonModel.status == query.status.value)
        if query.level is not None:
            conditions.append(LessonModel.level == query.level.value)
        if query.tags:
            # `@>` means "contains all of", so several tags narrow the result.
            conditions.append(LessonModel.tags.contains(list(query.tags)))
        if query.search:
            # `ilike` with an escaped pattern: a title containing % or _ must
            # not turn into a wildcard.
            escaped = query.search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            conditions.append(LessonModel.title.ilike(f"%{escaped}%", escape="\\"))

        total = await self._session.scalar(
            select(func.count()).select_from(LessonModel).where(*conditions)
        )

        result = await self._session.execute(
            select(LessonModel)
            .where(*conditions)
            .order_by(LessonModel.created_at.desc())
            .limit(query.limit)
            .offset(query.offset)
        )

        return LessonPage(
            items=[self._to_entity(model) for model in result.scalars()],
            total=total or 0,
            limit=query.limit,
            offset=query.offset,
        )

    async def save(self, entity: Lesson) -> Lesson:
        model = LessonModel(
            id=entity.id,
            owner_id=entity.owner_id,
            title=entity.title,
            status=entity.status.value,
            source_type=entity.source_type.value,
            media_path=entity.media_path,
            language=entity.language,
            duration_seconds=entity.duration_seconds,
            error_message=entity.error_message,
            visibility=entity.visibility.value,
            level=entity.level.value if entity.level else None,
            tags=list(entity.tags),
            sentences=[self._to_sentence_model(s) for s in entity.sentences],
        )
        self._session.add(model)
        await self._session.flush()
        await self._session.refresh(model)
        return self._to_entity(model)

    async def update(self, entity_id: UUID, changes: dict[str, object]) -> Lesson:
        model = await self._session.get(LessonModel, entity_id)
        if model is None:
            raise KeyError(entity_id)

        for field, value in changes.items():
            column = self.COLUMN_BY_FIELD.get(field)
            if column is None:
                raise KeyError(f"Unknown field for Lesson: {field}")
            setattr(model, column, self._to_column_value(value))

        await self._session.flush()
        # `updated_at` has `onupdate`, so the flush expires it. Without this
        # refresh, reading it below raises MissingGreenlet.
        await self._session.refresh(model)
        return self._to_entity(model)

    async def replace_sentences(self, lesson_id: UUID, sentences: list[Sentence]) -> Lesson:
        model = await self._session.get(LessonModel, lesson_id)
        if model is None:
            raise KeyError(lesson_id)

        # Assigning the whole list lets `delete-orphan` remove the old rows,
        # so a re-transcription cannot leave stale sentences behind.
        model.sentences = [self._to_sentence_model(s) for s in sentences]
        await self._session.flush()
        await self._session.refresh(model)
        return self._to_entity(model)

    async def lock(self, lesson_id: UUID) -> Lesson | None:
        result = await self._session.execute(
            select(LessonModel)
            .where(LessonModel.id == lesson_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        model = result.scalar_one_or_none()
        return self._to_entity(model) if model else None

    async def delete(self, entity_id: UUID) -> None:
        model = await self._session.get(LessonModel, entity_id)
        if model is not None:
            await self._session.delete(model)
            await self._session.flush()

    @staticmethod
    def _to_column_value(value: object) -> object:
        if isinstance(value, LessonStatus | LessonVisibility | LessonLevel):
            return value.value
        return list(value) if isinstance(value, tuple) else value

    @staticmethod
    def _to_sentence_model(sentence: Sentence) -> SentenceModel:
        return SentenceModel(
            index=sentence.index,
            text=sentence.text,
            start_seconds=sentence.start_seconds,
            end_seconds=sentence.end_seconds,
        )

    @staticmethod
    def _to_entity(model: LessonModel) -> Lesson:
        return Lesson(
            id=model.id,
            owner_id=model.owner_id,
            title=model.title,
            # Pass the raw value: Lesson.__post_init__ coerces it and raises
            # InvalidLessonError. Calling SourceType(...) here would leak ValueError (500).
            source_type=model.source_type,
            media_path=model.media_path,
            language=model.language,
            duration_seconds=model.duration_seconds,
            status=LessonStatus(model.status),
            error_message=model.error_message,
            visibility=LessonVisibility(model.visibility),
            level=LessonLevel(model.level) if model.level else None,
            tags=list(model.tags or []),
            sentences=[
                Sentence(
                    index=row.index,
                    text=row.text,
                    start_seconds=row.start_seconds,
                    end_seconds=row.end_seconds,
                )
                for row in model.sentences
            ],
            created_at=model.created_at,
            updated_at=model.updated_at,
        )
