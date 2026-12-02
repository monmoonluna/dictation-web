"""JobTransactions port: short, separate transactions for the worker.

Unit of Work, in the shape the worker needs. `SessionPerCommandHandler` used to
wrap a whole command in one transaction, which was fine while the handler only
claimed. Now a command also prepares media and transcribes, which can take
minutes; inside one transaction the claim's row lock would block a cancel or a
retry for all that time. So the handler opens one short transaction per state
change and does the slow work between them, outside any transaction (agreed
with A, PART_C_DESIGN.md: "Worker dùng session riêng").

`begin()` commits when the block ends normally and rolls back if it raises.
"""

from abc import ABC, abstractmethod
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

from app.domain.repositories.job_repository import JobRepository
from app.domain.repositories.lesson_repository import LessonRepository


@dataclass(frozen=True)
class JobStore:
    """The repositories of one transaction."""

    jobs: JobRepository
    lessons: LessonRepository


class JobTransactions(ABC):
    @abstractmethod
    def begin(self) -> AbstractAsyncContextManager[JobStore]:
        """Open one transaction; commit on normal exit, roll back on an exception."""
