"""Dependency wiring for processing jobs.

`SubmitMediaJob` needs four collaborators and they must all sit on the **same**
database session, or its `UnitOfWork.commit()` would make the job durable while
the lesson's status change stayed in another transaction. `get_db` yields one
session per request, and FastAPI caches a dependency per request, so every
provider below receives that same session.
"""

from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.transcription import LessonRepositoryDep
from app.application.decorators import timed
from app.application.ports.command_queue import CommandQueue
from app.application.ports.unit_of_work import UnitOfWork
from app.application.use_cases.submit_media_job import SubmitMediaJob
from app.domain.repositories.job_repository import JobRepository
from app.infrastructure.database.repositories.sqlalchemy_job_repository import (
    SqlAlchemyJobRepository,
)
from app.infrastructure.database.session import get_db
from app.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from app.infrastructure.messaging.queue_client import get_queue_client
from app.infrastructure.messaging.redis_command_queue import RedisCommandQueue


def get_job_repository(session: Annotated[AsyncSession, Depends(get_db)]) -> JobRepository:
    return SqlAlchemyJobRepository(session)


def get_unit_of_work(session: Annotated[AsyncSession, Depends(get_db)]) -> UnitOfWork:
    return SqlAlchemyUnitOfWork(session)


def get_command_queue(client: Annotated[Redis, Depends(get_queue_client)]) -> CommandQueue:
    return RedisCommandQueue(client)


def get_submit_media_job(
    lessons: LessonRepositoryDep,
    jobs: Annotated[JobRepository, Depends(get_job_repository)],
    queue: Annotated[CommandQueue, Depends(get_command_queue)],
    uow: Annotated[UnitOfWork, Depends(get_unit_of_work)],
) -> SubmitMediaJob:
    return timed(SubmitMediaJob(lessons=lessons, jobs=jobs, queue=queue, uow=uow))


JobRepositoryDep = Annotated[JobRepository, Depends(get_job_repository)]
CommandQueueDep = Annotated[CommandQueue, Depends(get_command_queue)]
UnitOfWorkDep = Annotated[UnitOfWork, Depends(get_unit_of_work)]
SubmitMediaJobDep = Annotated[SubmitMediaJob, Depends(get_submit_media_job)]
