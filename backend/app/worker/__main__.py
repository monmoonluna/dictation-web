"""Worker entry point: `python -m app.worker`.

Builds the real worker (Redis queue, database) and runs it until SIGINT/SIGTERM.
Each state change opens its own short DB session and transaction, so no lock is
held while media is prepared, transcribed or split into sentences. A job is claimed,
its media prepared (B's ingestion through `IngestionMediaPreparer`) and transcribed,
split into sentences and saved (DONE). WORKER_DEMO_MODE=true runs the demo pair
instead (fake media + fake transcriber); see `choose_preparer` and `build_worker`.
"""

import asyncio
import logging
import signal
from pathlib import Path

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.handlers.process_media_handler import ProcessMediaHandler
from app.application.ports.media_preparer import MediaPreparer
from app.application.use_cases.sweep_jobs import SweepJobs
from app.container import (
    get_audio_processor,
    get_caption_port,
    get_downloader,
    get_media_ingestion,
    get_media_source_factory,
    get_media_storage,
)
from app.domain.ports.transcriber import TranscriberPort
from app.infrastructure.ai.cached_transcriber import CachedTranscriber
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.ai.transcriber_factory import build_base_transcriber
from app.infrastructure.cache.redis_cache import RedisCache
from app.infrastructure.config.settings import Settings, get_settings
from app.infrastructure.database.job_transactions import SqlAlchemyJobTransactions
from app.infrastructure.database.session import get_engine, get_session_factory
from app.infrastructure.media.fake_media_preparer import FakeMediaPreparer
from app.infrastructure.media.ingestion_media_preparer import IngestionMediaPreparer
from app.infrastructure.messaging.queue_client import get_queue_client
from app.infrastructure.messaging.redis_command_queue import DEFAULT_QUEUE_NAME, RedisCommandQueue
from app.infrastructure.messaging.redis_job_progress import RedisJobProgressStore
from app.worker.loop import WorkerLoop
from app.worker.sweeper import run_sweeper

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
    chosen as a pair. `FakeMediaPreparer` yields placeholder bytes, not real audio;
    giving those to Whisper failed every job PERMANENTLY. So without a real preparer
    (none, or a `FakeMediaPreparer`: `main()` passes the latter when
    WORKER_DEMO_MODE=true) the worker runs the fake pair (demo mode), refusing any
    given transcriber but a `FakeTranscriber`, whatever TRANSCRIBER_PROVIDER says, and
    never calls `build_base_transcriber`, so an unknown provider value is not
    noticed here. With a real preparer (`IngestionMediaPreparer`, the default of
    `main()`) and no `transcriber`, the transcriber follows TRANSCRIBER_PROVIDER and
    an unknown value raises ValueError in this call. A given `transcriber` is used
    directly; the setting is not read.

    A transcriber built here sits behind A's cache decorator, as in the API, so the
    Decorator pattern runs in the real path. One passed in is never wrapped here.
    With a real preparer the caller may wrap it first; in demo mode only a bare
    `FakeTranscriber` is accepted, so for a cached fake leave `transcriber` as None.
    Caching the fake is safe: the key
    carries the transcriber's fingerprint (`fake:v1` vs `whisper:...`, PR #25),
    and a cache that fails to read or write no longer fails the job (PR #30).
    """
    demo = preparer is None or isinstance(preparer, FakeMediaPreparer)
    if demo and transcriber is not None and not isinstance(transcriber, FakeTranscriber):
        # Fake media is placeholder bytes: a real engine would fail every job as bad
        # media. By type, not fingerprint; a wrapped fake is refused too (not unwrapped).
        raise ValueError("this transcriber needs a real media preparer")
    if transcriber is None:
        settings = get_settings()
        if demo:
            base: TranscriberPort = FakeTranscriber()
        else:
            base = build_base_transcriber(settings)  # TRANSCRIBER_PROVIDER: whisper or fake
        transcriber = CachedTranscriber(
            base, RedisCache(redis), ttl_seconds=settings.transcript_cache_ttl_seconds
        )
    if preparer is None:
        logger.warning("no media preparer configured: demo mode (fake media + fake transcriber)")
        preparer = FakeMediaPreparer()
    handler = ProcessMediaHandler(
        SqlAlchemyJobTransactions(session_factory),
        preparer,
        transcriber,
        progress=RedisJobProgressStore(redis),
    )
    return WorkerLoop(
        queue=RedisCommandQueue(redis, queue_name),
        handler=handler,
        poll_seconds=poll_seconds,
    )


def choose_preparer(settings: Settings) -> MediaPreparer:
    """B's real ingestion behind the port, or the fake one for demo mode (WORKER_DEMO_MODE).

    Demo mode returns a `FakeMediaPreparer` on purpose: `build_worker` then runs the
    fake pair without its "no media preparer configured" warning, which is for the
    accident, not for an operator's choice. The pieces come from the same functions
    the API uses (`app.container`), so both processes read the same limits; only the
    media folder must be the shared volume.

    The folder is checked here, at startup. `IngestionMediaPreparer` treats a missing
    file as PERMANENT, so a worker started without the volume (or with a mistyped
    path) would fail every job for good instead of failing once, loudly. An empty
    folder (volume mounted but nothing uploaded) is not caught here, by design.
    """
    if settings.worker_demo_mode:
        logger.info("WORKER_DEMO_MODE=true: fake media + fake transcriber, no real media is read")
        return FakeMediaPreparer()
    media_root = Path(settings.media_storage_path).resolve()
    if not media_root.is_dir():
        raise RuntimeError(
            f"MEDIA_STORAGE_PATH {media_root} is not an existing folder. Mount the volume the "
            "API uploads into, or fix the path (set WORKER_DEMO_MODE=true to run without media)."
        )
    logger.info("media root: %s (must be the folder the API uploads into)", media_root)
    return IngestionMediaPreparer(
        get_media_source_factory(settings, get_downloader(settings), get_caption_port()),
        get_media_ingestion(settings, get_audio_processor(settings)),
        media_root,
        storage=get_media_storage(settings),
        # The same bound the download already obeyed, so keeping the bytes
        # cannot store a file the system would have refused to fetch.
        max_stored_bytes=settings.max_upload_size_mb * 1024 * 1024,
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
    preparer = choose_preparer(settings)  # before any connection: a bad setting stops here
    redis = get_queue_client()
    worker = build_worker(get_session_factory(), redis, preparer=preparer)

    stop = asyncio.Event()
    install_stop_handlers(asyncio.get_running_loop(), stop)

    sweep = SweepJobs(
        SqlAlchemyJobTransactions(get_session_factory()),
        RedisCommandQueue(redis),
        progress=RedisJobProgressStore(redis),
    )
    sweeper = asyncio.create_task(run_sweeper(sweep, stop))
    logger.info("worker started")
    try:
        await worker.run(stop)
    finally:
        # A pass may be waiting on a database lock: do not let it delay the shutdown.
        sweeper.cancel()
        await asyncio.gather(sweeper, return_exceptions=True)
        await redis.aclose()
        await get_engine().dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("worker stopped")
