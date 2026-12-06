"""Wiring for retry, cancel and the progress stream."""

from typing import Annotated

from fastapi import Depends, HTTPException, status
from redis.asyncio import Redis

from app.api.dependencies.jobs import CommandQueueDep, JobRepositoryDep, UnitOfWorkDep
from app.api.dependencies.transcription import LessonRepositoryDep
from app.application.ports.job_progress import JobProgressStore
from app.application.ports.job_transactions import JobTransactions
from app.application.ports.stream_slots import StreamLease, StreamSlots
from app.application.use_cases.cancel_media_job import CancelMediaJob
from app.application.use_cases.retry_media_job import RetryMediaJob
from app.application.use_cases.watch_job import WatchJob
from app.infrastructure.config.settings import Settings, get_settings
from app.infrastructure.database.job_transactions import SqlAlchemyJobTransactions
from app.infrastructure.database.session import get_session_factory
from app.infrastructure.messaging.queue_client import get_queue_client
from app.infrastructure.messaging.redis_job_progress import RedisJobProgressStore
from app.infrastructure.messaging.redis_stream_slots import RedisStreamSlots


def get_job_transactions() -> JobTransactions:
    return SqlAlchemyJobTransactions(get_session_factory())


def get_job_progress_store(
    client: Annotated[Redis, Depends(get_queue_client)],
) -> JobProgressStore:
    return RedisJobProgressStore(client)


def get_retry_media_job(
    lessons: LessonRepositoryDep,
    jobs: JobRepositoryDep,
    queue: CommandQueueDep,
    uow: UnitOfWorkDep,
) -> RetryMediaJob:
    return RetryMediaJob(lessons, jobs, queue, uow)


def get_cancel_media_job(
    lessons: LessonRepositoryDep, jobs: JobRepositoryDep, uow: UnitOfWorkDep
) -> CancelMediaJob:
    return CancelMediaJob(lessons, jobs, uow)


def get_watch_job(
    transactions: Annotated[JobTransactions, Depends(get_job_transactions)],
    progress: Annotated[JobProgressStore, Depends(get_job_progress_store)],
) -> WatchJob:
    return WatchJob(transactions, progress)


def get_stream_slots(client: Annotated[Redis, Depends(get_queue_client)]) -> StreamSlots:
    return RedisStreamSlots(client)


class StreamCap:
    """At most `limit` progress streams open at once per user; 0 turns the cap off."""

    def __init__(self, slots: StreamSlots, limit: int) -> None:
        self._slots = slots
        self._limit = limit

    async def open(self, owner: str) -> StreamLease | None:
        """A lease to renew and release (None when the cap is off), or 429."""
        if self._limit <= 0:
            return None
        slot = await self._slots.acquire(owner, self._limit)
        if slot is None:
            # A slot comes back when a stream closes; the TTL is the longest wait for
            # one that nobody is using any more.
            wait = int(self._slots.ttl_seconds)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "code": "TOO_MANY_REQUESTS",
                    "message": "Too many progress streams are open. Close one and try again",
                },
                headers={"Retry-After": str(wait)},
            )
        return StreamLease(self._slots, owner, slot)


def get_stream_cap(
    slots: Annotated[StreamSlots, Depends(get_stream_slots)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> StreamCap:
    return StreamCap(slots, settings.rate_limit_job_streams_concurrent)


StreamCapDep = Annotated[StreamCap, Depends(get_stream_cap)]
RetryMediaJobDep = Annotated[RetryMediaJob, Depends(get_retry_media_job)]
CancelMediaJobDep = Annotated[CancelMediaJob, Depends(get_cancel_media_job)]
WatchJobDep = Annotated[WatchJob, Depends(get_watch_job)]
