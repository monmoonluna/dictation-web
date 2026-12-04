"""Integration test: RedisRateLimiter against a real Redis.

The Lua script is the whole adapter, and a stand-in client cannot run it.
Skipped unless TEST_REDIS_URL points at a disposable Redis.
"""

import os
import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from redis.asyncio import Redis

from app.infrastructure.rate_limit.redis_rate_limiter import RedisRateLimiter

TEST_REDIS_URL = os.getenv("TEST_REDIS_URL")

pytestmark = pytest.mark.skipif(not TEST_REDIS_URL, reason="TEST_REDIS_URL is not set")


@pytest_asyncio.fixture
async def redis_client() -> AsyncIterator[Redis]:
    client = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    yield client
    await client.aclose()


@pytest_asyncio.fixture
async def key(redis_client: Redis) -> AsyncIterator[str]:
    name = f"test:ratelimit:{uuid.uuid4()}"  # a private counter per test
    yield name
    await redis_client.delete(name)


async def test_the_limit_is_enforced_and_the_time_left_is_reported(
    redis_client: Redis, key: str
) -> None:
    limiter = RedisRateLimiter(redis_client)

    decisions = [await limiter.hit(key, limit=2, window_seconds=30) for _ in range(3)]

    assert [d.allowed for d in decisions] == [True, True, False]
    assert 1 <= decisions[2].retry_after_seconds <= 30


async def test_the_counter_expires_with_the_window(redis_client: Redis, key: str) -> None:
    await RedisRateLimiter(redis_client).hit(key, limit=2, window_seconds=30)

    assert 0 < await redis_client.ttl(key) <= 30


async def test_refused_calls_do_not_extend_the_window(redis_client: Redis, key: str) -> None:
    limiter = RedisRateLimiter(redis_client)
    await limiter.hit(key, limit=1, window_seconds=30)
    await redis_client.expire(key, 5)  # as if 25 seconds had passed

    refused = await limiter.hit(key, limit=1, window_seconds=30)

    assert refused.allowed is False
    assert refused.retry_after_seconds <= 5


async def test_a_counter_left_without_a_ttl_is_given_one(redis_client: Redis, key: str) -> None:
    """A key that never expires would refuse its subject for ever."""
    await redis_client.set(key, 7)

    await RedisRateLimiter(redis_client).hit(key, limit=1, window_seconds=30)

    assert 0 < await redis_client.ttl(key) <= 30
