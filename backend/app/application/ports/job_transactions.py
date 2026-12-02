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


class StoredLessonUnreadableError(Exception):
    """The job's stored lesson breaks a Lesson rule and cannot be loaded.

    The lesson twin of `StoredJobUnreadableError`, declared on C's port so the
    lesson repository (A's) does not change: the worker's adapter translates the
    mapping error. Waiting never repairs the row, so the handler fails the job
    PERMANENT instead of letting the loop put the command back forever. Not a
    DomainError, which the API would show as a 400.
    """


@dataclass(frozen=True)
class JobStore:
    """The repositories of one transaction."""

    jobs: JobRepository
    lessons: LessonRepository


class JobTransactions(ABC):
    @abstractmethod
    def begin(self) -> AbstractAsyncContextManager[JobStore]:
        """Open one transaction; commit on normal exit, roll back on an exception."""
