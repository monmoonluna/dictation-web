"""What `RedisCache` actually sends to Redis.

The existing cache tests all run against `InMemoryCache`, which is why
`TRANSCRIPT_CACHE_TTL_SECONDS=0` reached production: Redis rejects `SET EX 0`
with "invalid expire time", while the dict adapter happily read `0` as "never
expire". These tests pin the wire-level argument, so the two adapters of
`CachePort` cannot drift apart again.

A spy client rather than a real Redis: the bug was in what we pass, so that is
what is worth asserting, and the suite stays runnable without a server.
"""

import pytest

from app.domain.ports.cache import CachePort
from app.infrastructure.cache.in_memory_cache import InMemoryCache
from app.infrastructure.cache.redis_cache import RedisCache


class SpyRedis:
    """Records the `ex` Redis would have received."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, int | None]] = []
        self.store: dict[str, str] = {}

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        if ex is not None and ex <= 0:
            # Exactly what a real server answers; the spy refuses to be more
            # forgiving than the thing it stands in for.
            raise ValueError("invalid expire time in 'set' command")
        self.calls.append((key, value, ex))
        self.store[key] = value

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def delete(self, key: str) -> None:
        self.store.pop(key, None)


def test_the_adapter_implements_the_port() -> None:
    assert isinstance(RedisCache(SpyRedis()), CachePort)


async def test_a_ttl_is_passed_through_as_ex() -> None:
    client = SpyRedis()

    await RedisCache(client).set("k", "v", 60)

    assert client.calls == [("k", "v", 60)]


async def test_no_ttl_means_no_expiry() -> None:
    client = SpyRedis()

    await RedisCache(client).set("k", "v")

    assert client.calls == [("k", "v", None)]


async def test_a_zero_ttl_is_never_expire_not_an_error() -> None:
    """`.env.example` documents `0 = never expire`. Sending it straight through
    made Redis reject the write, so every transcript went uncached."""
    client = SpyRedis()

    await RedisCache(client).set("k", "v", 0)

    assert client.calls == [("k", "v", None)], "0 must become ex=None, not ex=0"


async def test_a_zero_ttl_entry_is_readable_afterwards() -> None:
    cache = RedisCache(SpyRedis())

    await cache.set("k", "v", 0)

    assert await cache.get("k") == "v"


@pytest.mark.parametrize("ttl", [None, 0])
async def test_both_adapters_agree_on_a_falsy_ttl(ttl: int | None) -> None:
    """The divergence this file exists to prevent: one `CachePort`, two
    adapters, one meaning for `0`."""
    redis_cache = RedisCache(SpyRedis())
    memory_cache = InMemoryCache()

    await redis_cache.set("k", "v", ttl)
    await memory_cache.set("k", "v", ttl)

    assert await redis_cache.get("k") == "v"
    assert await memory_cache.get("k") == "v"


async def test_get_and_delete_reach_the_client() -> None:
    client = SpyRedis()
    cache = RedisCache(client)

    await cache.set("k", "v", 60)
    assert await cache.get("k") == "v"

    await cache.delete("k")
    assert await cache.get("k") is None
