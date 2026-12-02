"""Worker entry point: `python -m app.worker`.

Builds the real worker (Redis queue, one DB session per command) and runs it
until SIGINT/SIGTERM. Wave 3: claim, prepare media, transcribe, stop at
SEGMENTING (sentence splitting is wave 4). Media still comes from
`FakeMediaPreparer` until B's ingestion is wired in, so the worker runs in demo
mode (fake media + fake transcriber); see `build_worker`.
"""

import asyncio
import logging
import signal

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.handlers.process_media_handler import ProcessMediaHandler
from app.application.ports.media_preparer import MediaPreparer
from app.domain.ports.transcriber import TranscriberPort
from app.infrastructure.ai.cached_transcriber import CachedTranscriber
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.ai.transcriber_factory import build_base_transcriber
from app.infrastructure.cache.redis_cache import RedisCache
from app.infrastructure.config.settings import get_settings
from app.infrastructure.database.job_transactions import SqlAlchemyJobTransactions
from app.infrastructure.database.session import get_engine, get_session_factory
from app.infrastructure.media.fake_media_preparer import FakeMediaPreparer
from app.infrastructure.messaging.queue_client import get_queue_client
from app.infrastructure.messaging.redis_command_queue import DEFAULT_QUEUE_NAME, RedisCommandQueue
from app.worker.loop import WorkerLoop

logger = logging.getLogger(__name__)


def build_worker(
    session_factory: async_sessionmaker[AsyncSession],
    redis: Redis,
    queue_name: str = DEFAULT_QUEUE_NAME,
    poll_seconds: float = 4.0,
    *,
    preparer: MediaPreparer | None = None,
    transcriber: TranscriberPort | None = None,
) -> WorkerLoop:
    """Composition root of the worker process: real queue, real sessions.

    The one place that decides which preparer and transcriber run, and they are
    chosen as a pair. Until B's ingestion is wired in (`IngestionMediaPreparer`)
    there is no real audio, only `FakeMediaPreparer`'s placeholder bytes; giving
    those to Whisper failed every job PERMANENTLY. So without a real preparer the
    worker runs the fake pair (demo mode) whatever TRANSCRIBER_PROVIDER says. With
    a real preparer, the transcriber follows TRANSCRIBER_PROVIDER.

    The real transcriber sits behind A's cache decorator, as in the API. The demo
    pair does not, for now: CachedTranscriber lets a refused cache write (or
    TRANSCRIPT_CACHE_TTL_SECONDS=0, sent as SET EX 0) fail a job whose
    transcription succeeded, and the demo is the only path that runs today. Put
    it back behind the cache once A makes cache writes best-effort (PART_C_DESIGN.md).
    """
    if transcriber is None:
        if preparer is None:
            transcriber = FakeTranscriber()
        else:
            settings = get_settings()
            transcriber = CachedTranscriber(
                build_base_transcriber(settings),  # TRANSCRIBER_PROVIDER: whisper or fake
                RedisCache(redis),
                ttl_seconds=settings.transcript_cache_ttl_seconds,
            )
    if preparer is None:
        logger.warning("no media preparer configured: demo mode (fake media + fake transcriber)")
        preparer = FakeMediaPreparer()
    handler = ProcessMediaHandler(
        SqlAlchemyJobTransactions(session_factory),
        preparer,
        transcriber,
    )
    return WorkerLoop(
        queue=RedisCommandQueue(redis, queue_name),
        handler=handler,
        poll_seconds=poll_seconds,
    )


def install_stop_handlers(loop: asyncio.AbstractEventLoop, stop: asyncio.Event) -> None:
    """SIGINT/SIGTERM set `stop` (`docker compose stop` sends SIGTERM).

    Windows' event loop has no add_signal_handler (NotImplementedError), and the
    README runs the worker locally, so fall back to signal.signal there.
    """
    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signum, stop.set)
        except NotImplementedError:
            signal.signal(signum, lambda *_: loop.call_soon_threadsafe(stop.set))


async def main() -> None:
    settings = get_settings()
    # basicConfig, not the API's configure_logging: the worker must not depend on app.api.
    logging.basicConfig(level=settings.log_level.upper())
    redis = get_queue_client()
    worker = build_worker(get_session_factory(), redis)

    stop = asyncio.Event()
    install_stop_handlers(asyncio.get_running_loop(), stop)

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
