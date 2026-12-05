"""Integration test: RedisStreamSlots against a real Redis (the rules live in Lua).

Skipped unless TEST_REDIS_URL points at a disposable Redis.
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from redis.asyncio import Redis

from app.infrastructure.messaging.redis_stream_slots import RedisStreamSlots

TEST_REDIS_URL = os.getenv("TEST_REDIS_URL")
pytestmark = pytest.mark.skipif(not TEST_REDIS_URL, reason="TEST_REDIS_URL is not set")


@pytest_asyncio.fixture
async def client() -> AsyncIterator[Redis]:
    redis = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    yield redis
    await redis.aclose()


@pytest_asyncio.fixture
async def owner(client: Redis) -> AsyncIterator[str]:
    value = f"test-{uuid.uuid4()}"
    yield value
    await client.delete(f"stream_slots:{value}")


async def test_streams_opening_together_cannot_pass_the_limit(client: Redis, owner: str) -> None:
    slots = RedisStreamSlots(client)

    got = await asyncio.gather(*(slots.acquire(owner, 5) for _ in range(20)))

    assert len([slot for slot in got if slot]) == 5


async def test_release_frees_a_slot_and_the_key_expires(client: Redis, owner: str) -> None:
    slots = RedisStreamSlots(client, ttl_seconds=30)
    held = await slots.acquire(owner, 1)
    assert held and await slots.acquire(owner, 1) is None
    assert 0 < await client.ttl(f"stream_slots:{owner}") <= 30

    await slots.release(owner, held)

    assert await slots.acquire(owner, 1)


async def test_an_expired_slot_is_gone_and_a_renewed_one_stays(client: Redis, owner: str) -> None:
    slots = RedisStreamSlots(client, ttl_seconds=0.4)
    kept, dropped = await slots.acquire(owner, 2), await slots.acquire(owner, 2)
    assert kept and dropped
    for _ in range(4):
        await asyncio.sleep(0.15)
        assert await slots.renew(owner, kept)

    assert await slots.renew(owner, dropped) is False
    assert await slots.acquire(owner, 2)
    assert await slots.acquire(owner, 2) is None
