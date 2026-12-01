"""In-memory fake implementations of practice ports for unit and API tests."""

from copy import deepcopy
from datetime import datetime
from uuid import UUID

from app.domain.entities.attempt import Attempt
from app.domain.entities.practice_session import PracticeSession
from app.domain.exceptions.errors import LessonNotFoundError
from app.domain.ports.attempt_repository import AttemptRepository
from app.domain.ports.practice_session_repository import PracticeSessionRepository
from app.domain.ports.sentence_reader import SentenceReader
from app.domain.value_objects.reference_sentence import ReferenceSentence


class InMemoryPracticeSessionRepository(PracticeSessionRepository):
    """In-memory repository for PracticeSession entities."""

    def __init__(self) -> None:
        self._rows: dict[UUID, PracticeSession] = {}

    async def find_by_id(self, entity_id: UUID) -> PracticeSession | None:
        session = self._rows.get(entity_id)
        return deepcopy(session) if session is not None else None

    async def find_all(self) -> list[PracticeSession]:
        return [deepcopy(s) for s in self._rows.values()]

    async def save(self, entity: PracticeSession) -> PracticeSession:
        self._rows[entity.id] = deepcopy(entity)
        return deepcopy(entity)

    async def update(self, entity_id: UUID, changes: dict[str, object]) -> PracticeSession:
        session = self._rows[entity_id]
        for key, value in changes.items():
            setattr(session, key, value)
        return deepcopy(session)

    async def delete(self, entity_id: UUID) -> None:
        self._rows.pop(entity_id, None)

    async def finish_if_active(
        self,
        session_id: UUID,
        finished_at: datetime,
        total_score: float,
    ) -> PracticeSession | None:
        session = self._rows.get(session_id)
        if session is None or session.finished_at is not None:
            return None
        session.finished_at = finished_at
        session.total_score = total_score
        return deepcopy(session)

    async def increment_hint(self, session_id: UUID, sentence_index: int) -> int:
        session = self._rows[session_id]
        new_count = session.hint_counts.get(sentence_index, 0) + 1
        session.hint_counts[sentence_index] = new_count
        return new_count


class InMemoryAttemptRepository(AttemptRepository):
    """In-memory repository for Attempt entities."""

    def __init__(self) -> None:
        self._rows: dict[UUID, Attempt] = {}

    async def find_by_id(self, entity_id: UUID) -> Attempt | None:
        attempt = self._rows.get(entity_id)
        return deepcopy(attempt) if attempt is not None else None

    async def find_all(self) -> list[Attempt]:
        return [deepcopy(a) for a in self._rows.values()]

    async def save(self, entity: Attempt) -> Attempt:
        self._rows[entity.id] = deepcopy(entity)
        return deepcopy(entity)

    async def update(self, entity_id: UUID, changes: dict[str, object]) -> Attempt:
        attempt = self._rows[entity_id]
        for key, value in changes.items():
            setattr(attempt, key, value)
        return deepcopy(attempt)

    async def delete(self, entity_id: UUID) -> None:
        self._rows.pop(entity_id, None)

    async def finish_if_active(
        self,
        session_id: UUID,
        finished_at: datetime,
        total_score: float,
    ) -> PracticeSession | None:
        session = self._rows.get(session_id)
        if session is None or session.finished_at is not None:
            return None
        session.finished_at = finished_at
        session.total_score = total_score
        return deepcopy(session)

    async def increment_hint(self, session_id: UUID, sentence_index: int) -> int:
        session = self._rows[session_id]
        new_count = session.hint_counts.get(sentence_index, 0) + 1
        session.hint_counts[sentence_index] = new_count
        return new_count

    async def list_by_lesson(
        self,
        user_id: UUID,
        lesson_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Attempt], int]:
        matched = [
            deepcopy(a)
            for a in self._rows.values()
            if a.user_id == user_id and a.lesson_id == lesson_id
        ]
        matched.sort(key=lambda a: a.created_at, reverse=True)
        return matched[offset : offset + limit], len(matched)

    async def list_by_session(self, session_id: UUID) -> list[Attempt]:
        matched = [deepcopy(a) for a in self._rows.values() if a.session_id == session_id]
        return sorted(matched, key=lambda a: a.created_at)

    async def find_latest_by_session_and_sentence(
        self,
        session_id: UUID,
        sentence_index: int,
    ) -> Attempt | None:
        matched = [
            a
            for a in self._rows.values()
            if a.session_id == session_id and a.sentence_index == sentence_index
        ]
        if not matched:
            return None
        latest = max(
            enumerate(matched),
            key=lambda pair: (pair[1].created_at, pair[0]),
        )[1]
        return deepcopy(latest)


class InMemorySentenceReader(SentenceReader):
    """In-memory SentenceReader backed by a list of ReferenceSentence."""

    def __init__(
        self,
        sentences: list[ReferenceSentence] | None = None,
        lesson_owners: dict[UUID, UUID] | None = None,
        public_lessons: set[UUID] | None = None,
        known_lessons: set[UUID] | None = None,
    ) -> None:
        self._by_key: dict[tuple[UUID, int], ReferenceSentence] = {}
        self._by_lesson: dict[UUID, list[ReferenceSentence]] = {}
        self._lesson_owners = lesson_owners
        self._public_lessons = public_lessons or set()
        self._known_lessons = set(known_lessons or set())
        for sentence in sentences or []:
            self._by_key[(sentence.lesson_id, sentence.index)] = sentence
            self._by_lesson.setdefault(sentence.lesson_id, []).append(sentence)
            self._known_lessons.add(sentence.lesson_id)

    async def ensure_lesson_readable(self, lesson_id: UUID, user_id: UUID) -> None:
        if self._lesson_owners is not None:
            if lesson_id not in self._known_lessons:
                raise LessonNotFoundError(f"Lesson {lesson_id} not found.")
            owner = self._lesson_owners.get(lesson_id)
            if owner != user_id and lesson_id not in self._public_lessons:
                raise LessonNotFoundError(f"Lesson {lesson_id} not found.")

    async def get_sentence(self, lesson_id: UUID, index: int) -> ReferenceSentence | None:
        return self._by_key.get((lesson_id, index))

    async def list_by_lesson(self, lesson_id: UUID) -> list[ReferenceSentence]:
        return list(self._by_lesson.get(lesson_id, []))
