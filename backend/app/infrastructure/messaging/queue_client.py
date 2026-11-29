"""Redis connection shared by the API and the worker.

One client per process, resolved through dependency injection rather than a
module-level global, so a test can drop it with `get_queue_client.cache_clear()`.
"""

from functools import lru_cache

from redis.asyncio import Redis

from app.infrastructure.config.settings import get_settings


@lru_cache(maxsize=1)
def get_queue_client() -> Redis:
    settings = get_settings()
    return Redis.from_url(settings.redis_url, decode_responses=True)


async def ping_queue() -> bool:
    """Used by the readiness check and by the worker on start-up."""
    return bool(await get_queue_client().ping())
