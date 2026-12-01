"""Worker entry point: `python -m app.worker`.

Builds the real worker (Redis queue, one DB session per command) and runs it
until SIGINT/SIGTERM. Only claiming exists so far: media download,
transcription and segmenting plug into the handler in waves 3 and 4.
"""

import asyncio
import logging
import signal

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infrastructure.config.settings import get_settings
from app.infrastructure.database.session import get_engine, get_session_factory
from app.infrastructure.messaging.queue_client import get_queue_client
from app.infrastructure.messaging.redis_command_queue import DEFAULT_QUEUE_NAME, RedisCommandQueue
from app.worker.loop import WorkerLoop
from app.worker.session_per_command import SessionPerCommandHandler

logger = logging.getLogger(__name__)


def build_worker(
    session_factory: async_sessionmaker[AsyncSession],
    redis: Redis,
    queue_name: str = DEFAULT_QUEUE_NAME,
    poll_seconds: float = 4.0,
) -> WorkerLoop:
    """Composition root of the worker process: real queue, real sessions."""
    return WorkerLoop(
        queue=RedisCommandQueue(redis, queue_name),
        handler=SessionPerCommandHandler(session_factory),
        poll_seconds=poll_seconds,
    )


async def main() -> None:
    settings = get_settings()
    # basicConfig, not the API's configure_logging: the worker must not depend on app.api.
    logging.basicConfig(level=settings.log_level.upper())
    redis = get_queue_client()
    worker = build_worker(get_session_factory(), redis)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, stop.set)  # `docker compose stop` sends SIGTERM

    logger.info("worker started")
    try:
        await worker.run(stop)
    finally:
        await redis.aclose()
        await get_engine().dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("worker stopped")
