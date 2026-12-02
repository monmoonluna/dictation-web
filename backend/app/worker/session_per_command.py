"""SessionPerCommandHandler: one database session and one short transaction per command.

Agreed with A (PART_C_DESIGN.md): the worker takes its own sessions from
`get_session_factory()`, never the API's `get_db()` (that one is tied to an
HTTP request), and each state change is a short transaction committed at once,
so a cancel or a retry is never blocked behind minutes of transcription.
"""

import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.commands.process_media import ProcessMediaCommand
from app.application.handlers.process_media_handler import ProcessMediaHandler
from app.domain.entities.job import Job
from app.infrastructure.database.repositories.sqlalchemy_job_repository import (
    CorruptJobDataError,
    SqlAlchemyJobRepository,
)

logger = logging.getLogger(__name__)


class SessionPerCommandHandler:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def handle(self, command: ProcessMediaCommand) -> Job | None:
        # `session.begin()` commits when the block ends and rolls back if it raises,
        # so the claim is visible to every other session as soon as handle() returns.
        try:
            async with self._session_factory() as session, session.begin():
                handler = ProcessMediaHandler(SqlAlchemyJobRepository(session))
                return await handler.handle(command)
        except CorruptJobDataError:
            # Waiting never repairs a corrupt row, so do not let the loop put the
            # command back forever: drop it, with one clear error for a human to act on.
            logger.error("dropping the command for job %s: its row is corrupt", command.job_id)
            return None
