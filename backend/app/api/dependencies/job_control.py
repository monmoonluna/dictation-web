"""Wiring for retry, cancel and the progress stream."""

from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis

from app.api.dependencies.jobs import CommandQueueDep, JobRepositoryDep, UnitOfWorkDep
from app.api.dependencies.transcription import LessonRepositoryDep
from app.application.ports.job_progress import JobProgressStore
from app.application.ports.job_transactions import JobTransactions
from app.application.use_cases.cancel_media_job import CancelMediaJob
from app.application.use_cases.retry_media_job import RetryMediaJob
from app.application.use_cases.watch_job import WatchJob
from app.infrastructure.database.job_transactions import SqlAlchemyJobTransactions
from app.infrastructure.database.session import get_session_factory
from app.infrastructure.messaging.queue_client import get_queue_client
from app.infrastructure.messaging.redis_job_progress import RedisJobProgressStore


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


RetryMediaJobDep = Annotated[RetryMediaJob, Depends(get_retry_media_job)]
CancelMediaJobDep = Annotated[CancelMediaJob, Depends(get_cancel_media_job)]
WatchJobDep = Annotated[WatchJob, Depends(get_watch_job)]
