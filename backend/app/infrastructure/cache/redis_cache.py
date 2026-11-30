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
        await self._client.set(key, value, ex=ttl_seconds)

    async def delete(self, key: str) -> None:
        await self._client.delete(key)
