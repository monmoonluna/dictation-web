"""JobTransactions on SQLAlchemy: a new session and transaction per `begin()`.

The worker never uses the API's request-scoped `get_db()`; it takes sessions
from its own factory (agreed with A). `session.begin()` commits on a normal
exit and rolls back on an exception, so each state change is visible to the API
and to other workers as soon as its block ends.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.ports.job_transactions import JobStore, JobTransactions
from app.infrastructure.database.repositories.sqlalchemy_job_repository import (
    SqlAlchemyJobRepository,
)
from app.infrastructure.database.repositories.sqlalchemy_lesson_repository import (
    SqlAlchemyLessonRepository,
)


class SqlAlchemyJobTransactions(JobTransactions):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[JobStore]:
        async with self._session_factory() as session, session.begin():
            yield JobStore(
                jobs=SqlAlchemyJobRepository(session),
                lessons=SqlAlchemyLessonRepository(session),
            )

    def begin(self):  # type: ignore[no-untyped-def]
        return self._transaction()
