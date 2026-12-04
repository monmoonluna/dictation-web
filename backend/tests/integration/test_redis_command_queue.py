"""Integration test: RedisCommandQueue against a real Redis.

An in-memory fake cannot show how Redis really behaves (ordering, blocking,
what `timeout 0` means), so the adapter is exercised on the real thing.

Most tests are skipped unless TEST_REDIS_URL points at a disposable Redis.
The "cannot reach Redis" tests need no server and always run.
"""

import asyncio
import contextlib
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


@needs_redis
async def test_publishing_a_command_that_is_still_waiting_adds_no_copy(
    queue: RedisCommandQueue, redis_client: Redis
) -> None:
    # The sweeper sends a PENDING job again every pass; while the worker is busy the
    # first copy is still in the list, so the list must not grow.
    command = a_command()

    for _ in range(3):
        await queue.publish(command)

    assert await redis_client.llen(queue.queue_name) == 1


@needs_redis
async def test_a_command_the_worker_took_can_be_published_again(
    queue: RedisCommandQueue,
) -> None:
    # The worker may die after taking the command and before claiming the job:
    # the sweeper must still be able to send it again.
    command = a_command()
    await queue.publish(command)
    assert await queue.receive(timeout_seconds=1) == command

    await queue.publish(command)

    assert await queue.receive(timeout_seconds=1) == command


@needs_redis
async def test_a_new_attempt_of_the_same_job_is_its_own_command(
    queue: RedisCommandQueue, redis_client: Redis
) -> None:
    first = a_command(attempt=1)
    await queue.publish(first)
    await queue.publish(ProcessMediaCommand(job_id=first.job_id, attempt=2))

    assert await redis_client.llen(queue.queue_name) == 2


@needs_redis
async def test_the_waiting_mark_expires_on_its_own(
    queue: RedisCommandQueue, redis_client: Redis
) -> None:
    # If the list is lost but the mark is not, the job is only blocked until the
    # mark expires; then the sweeper can send it again.
    from app.infrastructure.messaging.redis_command_queue import WAITING_TTL_SECONDS

    command = a_command()
    await queue.publish(command)

    marks = [key async for key in redis_client.scan_iter(f"{queue.queue_name}:waiting:*")]
    assert len(marks) == 1
    assert 0 < await redis_client.ttl(marks[0]) <= WAITING_TTL_SECONDS
    await redis_client.delete(*marks)


@needs_redis
async def test_a_command_put_back_while_its_mark_exists_is_not_lost(
    queue: RedisCommandQueue, redis_client: Redis
) -> None:
    # publish would see a mark and push nothing; put_back must push anyway, because
    # the worker holds the only copy.
    command = a_command()
    await redis_client.set(queue._mark(command), "1", ex=60)

    await queue.put_back(command)

    assert await queue.receive(timeout_seconds=1) == command


@needs_redis
async def test_a_command_put_back_is_waiting_so_the_sweeper_adds_no_copy(
    queue: RedisCommandQueue, redis_client: Redis
) -> None:
    command = a_command()
    await queue.publish(command)
    await queue.receive(timeout_seconds=1)

    await queue.put_back(command)
    await queue.publish(command)  # the sweeper, while it waits again

    assert await redis_client.llen(queue.queue_name) == 1


class DiesOnDelete(Redis):
    """A real Redis whose caller dies the moment it sends a separate DEL."""

    async def delete(self, *names):  # type: ignore[no-untyped-def,override]
        raise asyncio.CancelledError


@needs_redis
async def test_a_worker_dying_while_taking_a_command_leaves_it_recoverable() -> None:
    # Review: the pop and the mark removal were two calls. Death between them left an
    # empty list and a mark, so the sweeper's resend was dropped for an hour. Whenever
    # the command has left the list, publishing it again must add it.
    client = DiesOnDelete.from_url(TEST_REDIS_URL, decode_responses=True)
    queue = RedisCommandQueue(client, queue_name=f"test:media-commands:{uuid.uuid4()}")
    command = a_command()
    try:
        await queue.publish(command)
        with contextlib.suppress(asyncio.CancelledError):
            await queue.receive(timeout_seconds=1)
        assert await client.llen(queue.queue_name) == 0

        await queue.publish(command)  # the sweeper

        assert await client.llen(queue.queue_name) == 1
    finally:
        await Redis.delete(client, queue.queue_name, queue._mark(command))
        await client.aclose()


@needs_redis
async def test_a_message_that_is_not_utf8_leaves_the_real_queue(
    queue: RedisCommandQueue, redis_client: Redis
) -> None:
    command = a_command()
    await redis_client.lpush(queue.queue_name, b"\xff")
    await queue.publish(command)

    assert await queue.receive(timeout_seconds=1) is None
    assert await queue.receive(timeout_seconds=1) == command
