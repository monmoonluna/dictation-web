"""Redis-backed CachePort.

Reuses the single Redis client from `messaging.queue_client` (the Singleton
already in the project) instead of opening a second connection pool.
"""

from redis.asyncio import Redis

from app.domain.ports.cache import CachePort


class RedisCache(CachePort):
    def __init__(self, client: Redis) -> None:
        self._client = client

    async def get(self, key: str) -> str | None:
        return await self._client.get(key)

    async def set(self, key: str, value: str, ttl_seconds: int | None = None) -> None:
        # `ex=None` means "no expiry", which is what the port documents.
        #
        # `0` has to be folded into `None` here: Redis rejects `SET EX 0` with
        # "invalid expire time", while `.env.example` documents
        # TRANSCRIPT_CACHE_TTL_SECONDS=0 as "never expire" and `InMemoryCache`
        # implements it that way. Two adapters of one port must not disagree,
        # so the Redis side bends to the documented meaning.
        await self._client.set(key, value, ex=ttl_seconds or None)

    async def delete(self, key: str) -> None:
        await self._client.delete(key)
