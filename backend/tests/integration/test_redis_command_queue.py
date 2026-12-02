"""Integration test: RedisCommandQueue against a real Redis.

An in-memory fake cannot show how Redis really behaves (ordering, blocking,
what `timeout 0` means), so the adapter is exercised on the real thing.

Most tests are skipped unless TEST_REDIS_URL points at a disposable Redis.
The "cannot reach Redis" tests need no server and always run.
"""

import asyncio
import os
import time
import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from redis.asyncio import Redis

from app.application.commands.process_media import ProcessMediaCommand
from app.application.ports.command_queue import CommandQueue
from app.domain.exceptions import QueueUnavailableError
from app.infrastructure.messaging.redis_command_queue import RedisCommandQueue

TEST_REDIS_URL = os.getenv("TEST_REDIS_URL")
needs_redis = pytest.mark.skipif(not TEST_REDIS_URL, reason="TEST_REDIS_URL is not set")


def a_command(attempt: int = 1) -> ProcessMediaCommand:
    return ProcessMediaCommand(job_id=uuid.uuid4(), attempt=attempt)


@pytest_asyncio.fixture
async def redis_client() -> AsyncIterator[Redis]:
    client = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    yield client
    await client.aclose()


@pytest_asyncio.fixture
async def queue(redis_client: Redis) -> AsyncIterator[RedisCommandQueue]:
    name = f"test:media-commands:{uuid.uuid4()}"  # a private list per test
    yield RedisCommandQueue(redis_client, queue_name=name)
    await redis_client.delete(name)


def test_the_adapter_implements_the_port() -> None:
    assert issubclass(RedisCommandQueue, CommandQueue)


@needs_redis
async def test_a_published_command_comes_out_identical(queue: RedisCommandQueue) -> None:
    command = a_command(attempt=2)

    await queue.publish(command)

    assert await queue.receive(timeout_seconds=1) == command


@needs_redis
async def test_commands_come_out_in_the_order_they_went_in(queue: RedisCommandQueue) -> None:
    commands = [a_command() for _ in range(3)]
    for command in commands:
        await queue.publish(command)

    received = [await queue.receive(timeout_seconds=1) for _ in commands]

    assert received == commands


@needs_redis
async def test_receiving_waits_for_the_timeout_then_gives_up(queue: RedisCommandQueue) -> None:
    started = time.monotonic()

    result = await queue.receive(timeout_seconds=0.3)

    assert result is None
    assert 0.2 <= time.monotonic() - started < 2.0


@needs_redis
async def test_a_zero_timeout_does_not_block_forever(queue: RedisCommandQueue) -> None:
    # In Redis, BRPOP with 0 waits forever. The port says 0 means "do not wait".
    result = await asyncio.wait_for(queue.receive(timeout_seconds=0), timeout=2)

    assert result is None


@needs_redis
async def test_a_command_published_while_waiting_is_received(queue: RedisCommandQueue) -> None:
    command = a_command()

    async def publish_soon() -> None:
        await asyncio.sleep(0.2)
        await queue.publish(command)

    publisher = asyncio.create_task(publish_soon())
    received = await queue.receive(timeout_seconds=2)
    await publisher

    assert received == command


@needs_redis
async def test_a_garbage_message_is_dropped_and_does_not_stop_the_queue(
    queue: RedisCommandQueue, redis_client: Redis
) -> None:
    command = a_command()
    await redis_client.lpush(queue.queue_name, "this is not json")
    await redis_client.lpush(queue.queue_name, '{"job_id": "not-a-uuid", "attempt": 1}')
    await queue.publish(command)

    assert await queue.receive(timeout_seconds=1) is None  # garbage dropped
    assert await queue.receive(timeout_seconds=1) is None  # bad id dropped
    assert await queue.receive(timeout_seconds=1) == command  # the queue still works


# --- no server needed -------------------------------------------------------


@pytest_asyncio.fixture
async def unreachable_queue() -> AsyncIterator[RedisCommandQueue]:
    client = Redis.from_url("redis://127.0.0.1:1/0", decode_responses=True)  # nothing listens here
    yield RedisCommandQueue(client, queue_name="test:unreachable")
    await client.aclose()


async def test_publishing_to_an_unreachable_redis_raises_queue_unavailable(
    unreachable_queue: RedisCommandQueue,
) -> None:
    with pytest.raises(QueueUnavailableError):
        await unreachable_queue.publish(a_command())


async def test_receiving_from_an_unreachable_redis_raises_queue_unavailable(
    unreachable_queue: RedisCommandQueue,
) -> None:
    with pytest.raises(QueueUnavailableError):
        await unreachable_queue.receive(timeout_seconds=0.1)


@needs_redis
async def test_a_long_poll_on_an_empty_queue_is_not_an_outage(queue: RedisCommandQueue) -> None:
    # redis-py 8 gives every connection a 5 s socket read timeout by default. A BRPOP
    # that blocks that long fails with TimeoutError, which used to surface as
    # QueueUnavailableError: an idle worker looked like a dead queue every time.
    assert await queue.receive(timeout_seconds=6) is None
