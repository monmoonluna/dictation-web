"""Port for a key/value cache with a TTL.

Named `CachePort` to match `TranscriberPort`: the suffix makes it obvious at
the import site that this is an abstraction, not a Redis client.

Values are `str` because the only thing cached today is JSON, and the shared
Redis client is created with `decode_responses=True`. A binary payload would
need a second client, so keep that decision visible here rather than hiding a
silent `bytes`/`str` mismatch inside the adapter.
"""

from abc import ABC, abstractmethod


class CachePort(ABC):
    """Implemented by Redis in production and by a dict in tests."""

    @abstractmethod
    async def get(self, key: str) -> str | None:
        """Return the cached value, or None on a miss."""

    @abstractmethod
    async def set(self, key: str, value: str, ttl_seconds: int | None = None) -> None:
        """Store the value. Without a TTL the entry never expires."""

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Remove the key. Must not raise when it is already gone."""
