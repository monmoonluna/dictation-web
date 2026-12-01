"""SessionPerCommandHandler: one database session and one short transaction per command.

Agreed with A (PART_C_DESIGN.md): the worker takes its own sessions from
`get_session_factory()`, never the API's `get_db()` (that one is tied to an
HTTP request), and each state change is a short transaction committed at once,
so a cancel or a retry is never blocked behind minutes of transcription.
"""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.commands.process_media import ProcessMediaCommand
from app.application.handlers.process_media_handler import ProcessMediaHandler
from app.domain.entities.job import Job
from app.infrastructure.database.repositories.sqlalchemy_job_repository import (
    SqlAlchemyJobRepository,
)


class SessionPerCommandHandler:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def handle(self, command: ProcessMediaCommand) -> Job | None:
        # `session.begin()` commits when the block ends and rolls back if it raises,
        # so the claim is visible to every other session as soon as handle() returns.
        async with self._session_factory() as session, session.begin():
            handler = ProcessMediaHandler(SqlAlchemyJobRepository(session))
            return await handler.handle(command)
