"""Integration test: RedisJobProgressStore against a real Redis.

The ordering rule between attempts lives in a Lua script, so a fake cannot show it.
Skipped unless TEST_REDIS_URL points at a disposable Redis.
"""

import os
import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from redis.asyncio import Redis

from app.application.ports.job_progress import JobProgress
from app.domain.value_objects.job_status import JobStatus
from app.infrastructure.messaging.redis_job_progress import TTL_SECONDS, RedisJobProgressStore

TEST_REDIS_URL = os.getenv("TEST_REDIS_URL")
pytestmark = pytest.mark.skipif(not TEST_REDIS_URL, reason="TEST_REDIS_URL is not set")

OLD = JobProgress(1, JobStatus.TRANSCRIBING, 60, "Transcribing segment 9")
NEW = JobProgress(2, JobStatus.TRANSCRIBING, 20, "Transcribing segment 1")


@pytest_asyncio.fixture
async def redis_client() -> AsyncIterator[Redis]:
    client = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    yield client
    await client.aclose()


@pytest_asyncio.fixture
async def job_id(redis_client: Redis) -> AsyncIterator[uuid.UUID]:
    value = uuid.uuid4()
    yield value
    await redis_client.delete(f"job:progress:{value}")


async def test_an_old_attempt_cannot_overwrite_a_newer_one(
    redis_client: Redis, job_id: uuid.UUID
) -> None:
    # The sweeper failed attempt 1, the user retried, and the old worker is still
    # transcribing: its late reports must not replace attempt 2's.
    store = RedisJobProgressStore(redis_client)
    await store.save(job_id, NEW)

    await store.save(job_id, OLD)

    assert await store.load(job_id) == NEW


async def test_a_newer_or_same_attempt_replaces_the_record(
    redis_client: Redis, job_id: uuid.UUID
) -> None:
    store = RedisJobProgressStore(redis_client)
    await store.save(job_id, OLD)
    await store.save(job_id, NEW)
    later = JobProgress(2, JobStatus.SEGMENTING, 70)

    await store.save(job_id, later)

    assert await store.load(job_id) == later
    assert 0 < await redis_client.ttl(f"job:progress:{job_id}") <= TTL_SECONDS


@pytest.mark.parametrize("junk", ["not json", "[]", "5", '{"attempt": "9"}', "null"])
async def test_an_unreadable_record_is_replaced(
    redis_client: Redis, job_id: uuid.UUID, junk: str
) -> None:
    store = RedisJobProgressStore(redis_client)
    await redis_client.set(f"job:progress:{job_id}", junk)

    await store.save(job_id, OLD)

    assert await store.load(job_id) == OLD
