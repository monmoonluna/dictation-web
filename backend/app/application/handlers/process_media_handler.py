"""ProcessMediaHandler: the receiver of `ProcessMediaCommand`.

Command pattern, receiver side. The worker takes a command off the queue and
hands it here. A command may arrive twice, late, or for a job that was
cancelled in the meantime, so the first thing the handler does is *claim* the
attempt. Only one caller wins the claim; everyone else gets None and simply
drops the command.

Scope of this step: claiming only. Transcribing and segmenting plug in after
the claim in later steps, so the handler stays a thin coordinator and the
rules stay in `Job` and in the repository.
"""

from app.application.commands.process_media import ProcessMediaCommand
from app.domain.entities.job import Job
from app.domain.repositories.job_repository import JobRepository


class ProcessMediaHandler:
    def __init__(self, jobs: JobRepository) -> None:
        self._jobs = jobs

    async def handle(self, command: ProcessMediaCommand) -> Job | None:
        """Return the started job, or None when this command must be ignored."""
        return await self._jobs.claim(command.job_id, command.attempt)
