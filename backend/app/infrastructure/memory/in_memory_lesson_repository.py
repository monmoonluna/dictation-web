"""In-memory LessonRepository.

Hand this to C and D: the worker pipeline and the scoring work can be tested
without a database, which is the point of the Repository pattern.
"""

from copy import deepcopy
from uuid import UUID

from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.repositories.lesson_repository import (
    LessonPage,
    LessonQuery,
    LessonRepository,
)


class InMemoryLessonRepository(LessonRepository):
    def __init__(self, lessons: list[Lesson] | None = None) -> None:
        self._lessons: dict[UUID, Lesson] = {lesson.id: lesson for lesson in (lessons or [])}

    async def find_by_id(self, entity_id: UUID) -> Lesson | None:
        lesson = self._lessons.get(entity_id)
        # Copy on the way out, so a caller mutating the result cannot change
        # stored state without calling `update`. A SQLAlchemy session does not
        # hand out live rows across transactions either, so the two behave alike.
        return deepcopy(lesson) if lesson else None

    async def find_all(self) -> list[Lesson]:
        return [deepcopy(lesson) for lesson in self._lessons.values()]

    async def find_by_owner(self, owner_id: UUID) -> list[Lesson]:
        return [
            deepcopy(lesson) for lesson in self._lessons.values() if lesson.owner_id == owner_id
        ]

    async def search(self, query: LessonQuery) -> LessonPage:
        """Same filters as the SQLAlchemy version, so tests mean something."""
        found = [
            lesson
            for lesson in self._lessons.values()
            if (query.owner_id is None or lesson.owner_id == query.owner_id)
            and (query.visibility is None or lesson.visibility is query.visibility)
            and (query.status is None or lesson.status is query.status)
            and (query.level is None or lesson.level is query.level)
            and all(tag in lesson.tags for tag in query.tags)
            and (query.search is None or query.search.lower() in lesson.title.lower())
        ]
        found.sort(key=lambda lesson: lesson.created_at, reverse=True)
        window = found[query.offset : query.offset + query.limit]

        return LessonPage(
            items=[deepcopy(lesson) for lesson in window],
            total=len(found),
            limit=query.limit,
            offset=query.offset,
        )

    async def save(self, entity: Lesson) -> Lesson:
        # Insert, not upsert: the SQLAlchemy adapter uses `session.add`, so a
        # duplicate id raises there. Overwriting here instead would let a
        # test pass in memory and fail against PostgreSQL.
        if entity.id in self._lessons:
            raise ValueError(f"Lesson {entity.id} already exists; use update()")
        self._lessons[entity.id] = deepcopy(entity)
        return deepcopy(entity)

    async def update(self, entity_id: UUID, changes: dict[str, object]) -> Lesson:
        lesson = self._lessons[entity_id]
        for field, value in changes.items():
            if not hasattr(lesson, field):
                raise KeyError(f"Unknown field for Lesson: {field}")
            setattr(lesson, field, value)
        return deepcopy(lesson)

    async def replace_sentences(self, lesson_id: UUID, sentences: list[Sentence]) -> Lesson:
        lesson = self._lessons[lesson_id]
        lesson.sentences = deepcopy(sentences)
        return deepcopy(lesson)

    async def lock(self, lesson_id: UUID) -> Lesson | None:
        return await self.find_by_id(lesson_id)

    async def delete(self, entity_id: UUID) -> None:
        self._lessons.pop(entity_id, None)
