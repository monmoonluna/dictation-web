"""JobProgressStore without Redis, for tests."""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

from app.application.ports.job_progress import JobProgress, JobProgressStore


class InMemoryJobProgressStore(JobProgressStore):
    def __init__(self) -> None:
        self.records: dict[UUID, JobProgress] = {}
        self.seqs: dict[UUID, int] = {}

    async def save(self, job_id: UUID, progress: JobProgress) -> None:
        current = self.records.get(job_id)
        if current is not None and current.attempt > progress.attempt:
            return  # a late report from an older attempt: same as the Redis adapter
        stamp = progress.reported_at or datetime.now(UTC)
        self.records[job_id] = replace(progress, reported_at=stamp)

    async def load(self, job_id: UUID) -> JobProgress | None:
        return self.records.get(job_id)

    async def next_seq(self, job_id: UUID) -> int | None:
        self.seqs[job_id] = self.seqs.get(job_id, 0) + 1
        return self.seqs[job_id]
