"""Lesson persistence contract.

Extends the shared BaseRepository port, so there is exactly one CRUD
contract in the project.
"""

from abc import abstractmethod
from dataclasses import dataclass
from uuid import UUID

from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.ports.repository import BaseRepository
from app.domain.value_objects.lesson_level import LessonLevel
from app.domain.value_objects.lesson_status import LessonStatus
from app.domain.value_objects.lesson_visibility import LessonVisibility

DEFAULT_LIMIT = 20
MAX_LIMIT = 100


@dataclass(frozen=True)
class LessonQuery:
    """Filters for a lesson listing.

    `limit` is capped in `__post_init__` rather than at the API layer, so a
    caller that forgets to validate cannot ask for 100 000 rows.
    """

    owner_id: UUID | None = None
    visibility: LessonVisibility | None = None
    status: LessonStatus | None = None
    level: LessonLevel | None = None
    tags: tuple[str, ...] = ()
    search: str | None = None
    limit: int = DEFAULT_LIMIT
    offset: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "limit", max(1, min(self.limit, MAX_LIMIT)))
        object.__setattr__(self, "offset", max(0, self.offset))


@dataclass(frozen=True)
class LessonPage:
    items: list[Lesson]
    total: int
    limit: int
    offset: int


class LessonRepository(BaseRepository[Lesson, UUID]):
    @abstractmethod
    async def find_by_owner(self, owner_id: UUID) -> list[Lesson]:
        """Every lesson belonging to this user, newest first."""

    @abstractmethod
    async def search(self, query: LessonQuery) -> LessonPage:
        """Filtered, paginated listing. `total` ignores limit/offset."""

    @abstractmethod
    async def replace_sentences(self, lesson_id: UUID, sentences: list[Sentence]) -> Lesson:
        """Swap the whole transcript in one go, after a re-transcription."""

    @abstractmethod
    async def lock(self, lesson_id: UUID) -> Lesson | None:
        """Load and lock the lesson for update in the current transaction, or None if missing."""
