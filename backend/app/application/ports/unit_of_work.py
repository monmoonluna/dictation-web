"""UnitOfWork: the port a use case uses to say "make what I saved so far durable".

Unit of Work pattern, reduced to the one thing this project needs. A use case
saves through repositories and then calls `commit()` at the moment the work must
become visible to other processes, without knowing what a database session is.

Why SubmitMediaJob needs it: Redis and PostgreSQL are separate systems. If the
command reached Redis before the job was committed, a fast worker reading the
job in its own session would not find it, and the job would stay PENDING.
"""

from abc import ABC, abstractmethod


class UnitOfWork(ABC):
    @abstractmethod
    async def commit(self) -> None:
        """Make everything written so far durable and visible to other sessions."""

    @abstractmethod
    async def rollback(self) -> None:
        """Discard uncommitted changes in the current transaction."""
