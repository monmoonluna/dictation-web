"""JobTransactions over the in-memory repositories.

There is nothing to commit in memory; it hands out the same repositories and
counts transactions, so a test can check that slow work runs between them.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from app.application.ports.job_transactions import JobStore, JobTransactions
from app.infrastructure.memory.in_memory_job_repository import InMemoryJobRepository
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository


class InMemoryJobTransactions(JobTransactions):
    def __init__(self, jobs: InMemoryJobRepository, lessons: InMemoryLessonRepository) -> None:
        self._store = JobStore(jobs=jobs, lessons=lessons)
        self.begun = 0  # transactions opened so far
        self.open = 0  # transactions open right now

    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[JobStore]:
        self.begun += 1
        self.open += 1
        try:
            yield self._store
        finally:
            self.open -= 1

    def begin(self):  # type: ignore[no-untyped-def]
        return self._transaction()
