"""Process-local CachePort, for tests and for running without Redis.

TTL is honoured so a test can prove expiry without waiting on Redis.
"""

import time

from app.domain.ports.cache import CachePort


class _Entry:
    __slots__ = ("expires_at", "value")

    def __init__(self, value: str, expires_at: float | None) -> None:
        self.value = value
        self.expires_at = expires_at


class InMemoryCache(CachePort):
    def __init__(self) -> None:
        self._entries: dict[str, _Entry] = {}

    async def get(self, key: str) -> str | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        if entry.expires_at is not None and entry.expires_at <= time.monotonic():
            del self._entries[key]
            return None
        return entry.value

    async def set(self, key: str, value: str, ttl_seconds: int | None = None) -> None:
        # A falsy TTL -- None or 0 -- means "never expire", the same meaning
        # `RedisCache` gives it. Keep the two in step: tests run against this
        # adapter, so a divergence here hides a production bug.
        expires_at = time.monotonic() + ttl_seconds if ttl_seconds else None
        self._entries[key] = _Entry(value, expires_at)

    async def delete(self, key: str) -> None:
        self._entries.pop(key, None)
