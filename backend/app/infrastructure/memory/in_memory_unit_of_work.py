"""In-memory UnitOfWork: in-memory repositories write at once, so there is
nothing to commit. It counts calls so tests can check *when* a use case commits."""

from app.application.ports.unit_of_work import UnitOfWork


class InMemoryUnitOfWork(UnitOfWork):
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1
