"""JobTransactions on SQLAlchemy: a new session and transaction per `begin()`.

The worker never uses the API's request-scoped `get_db()`; it takes sessions
from its own factory (agreed with A). `session.begin()` commits on a normal
exit and rolls back on an exception, so each state change is visible to the API
and to other workers as soon as its block ends.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.ports.job_transactions import (
    JobStore,
    JobTransactions,
    StoredLessonUnreadableError,
)
from app.domain.entities.lesson import Lesson
from app.domain.exceptions import DomainError
from app.infrastructure.database.models.lesson_model import LessonModel
from app.infrastructure.database.repositories.sqlalchemy_job_repository import (
    SqlAlchemyJobRepository,
)
from app.infrastructure.database.repositories.sqlalchemy_lesson_repository import (
    SqlAlchemyLessonRepository,
)


class WorkerLessonRepository(SqlAlchemyLessonRepository):
    """A's lesson repository, with a corrupt row reported as StoredLessonUnreadableError.

    Only the mapping from row to entity is wrapped, so a lost connection (raised
    by the query, not here) stays an ordinary error that the loop retries. What
    the mapping raises on bad data: a Lesson rule (DomainError) or an unknown
    enum value (ValueError).
    """

    @staticmethod
    def _to_entity(model: LessonModel) -> Lesson:
        try:
            return SqlAlchemyLessonRepository._to_entity(model)
        except (DomainError, ValueError) as error:
            raise StoredLessonUnreadableError(
                f"Lesson {model.id} is stored in an invalid state"
            ) from error


class SqlAlchemyJobTransactions(JobTransactions):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[JobStore]:
        async with self._session_factory() as session, session.begin():
            yield JobStore(
                jobs=SqlAlchemyJobRepository(session),
                lessons=WorkerLessonRepository(session),
            )

    def begin(self):  # type: ignore[no-untyped-def]
        return self._transaction()
