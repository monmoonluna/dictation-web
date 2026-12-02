"""ProcessMediaCommand: a request to process one job, packed as an object.

Command pattern. Think of an order slip: the API writes it, the queue carries
it, and the worker (the handler) acts on it later. The command holds data
only. The knowledge of *how* to process lives in the handler, and the rules of
*when* a job may move on live in `Job`.

It carries the `job_id` and the `attempt` number, not the whole `Job`. By the
time a worker picks it up the job may have changed, so the worker reads the
fresh state itself and uses `attempt` to ignore slips left over from an
earlier try.
"""

from dataclasses import dataclass
from uuid import UUID

from app.domain.entities.job import Job
from app.domain.exceptions import InvalidJobError


@dataclass(frozen=True)
class ProcessMediaCommand:
    job_id: UUID
    attempt: int

    def __post_init__(self) -> None:
        # Same rule as `Job`: refuse bad types with a domain error instead of letting a
        # TypeError escape, and do not read a bool or a float as a count.
        if not isinstance(self.job_id, UUID):
            raise InvalidJobError(f"A command needs a UUID job id, got {self.job_id!r}")
        if isinstance(self.attempt, bool) or not isinstance(self.attempt, int):
            raise InvalidJobError(f"The attempt number must be an integer, got {self.attempt!r}")
        if self.attempt < 1:
            raise InvalidJobError("The attempt number of a command starts at 1")

    @classmethod
    def for_job(cls, job: Job) -> "ProcessMediaCommand":
        """Build the slip for the job's current attempt."""
        return cls(job_id=job.id, attempt=job.attempt)
