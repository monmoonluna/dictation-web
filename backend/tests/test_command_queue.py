"""CommandQueue port and its fake: the "mailbox" between the API and the worker."""

import inspect
import uuid
from abc import ABC

import pytest

from app.application.commands.process_media import ProcessMediaCommand
from app.application.ports.command_queue import CommandQueue
from app.domain.exceptions import QueueUnavailableError
from app.infrastructure.messaging.fake_command_queue import FakeCommandQueue


def a_command(attempt: int = 1) -> ProcessMediaCommand:
    return ProcessMediaCommand(job_id=uuid.uuid4(), attempt=attempt)


def test_the_port_is_an_abstraction_nobody_can_instantiate() -> None:
    assert issubclass(CommandQueue, ABC)
    assert CommandQueue.__abstractmethods__
    with pytest.raises(TypeError):
        CommandQueue()  # type: ignore[abstract]
    assert inspect.iscoroutinefunction(CommandQueue.publish)


async def test_the_fake_keeps_published_commands_in_order() -> None:
    queue = FakeCommandQueue()
    first, second = a_command(), a_command()

    await queue.publish(first)
    await queue.publish(second)

    assert queue.published == [first, second]


async def test_a_simulated_outage_raises_and_keeps_nothing() -> None:
    queue = FakeCommandQueue()
    queue.go_down()

    with pytest.raises(QueueUnavailableError):
        await queue.publish(a_command())

    assert queue.published == []


async def test_the_fake_accepts_commands_again_after_the_outage() -> None:
    queue = FakeCommandQueue()
    queue.go_down()
    queue.come_back()
    command = a_command()

    await queue.publish(command)

    assert queue.published == [command]


# --- the receiving side -----------------------------------------------------


def test_the_port_also_declares_how_to_receive() -> None:
    assert "receive" in CommandQueue.__abstractmethods__
    assert inspect.iscoroutinefunction(CommandQueue.receive)


async def test_the_fake_hands_commands_out_oldest_first() -> None:
    queue = FakeCommandQueue()
    first, second = a_command(), a_command()
    await queue.publish(first)
    await queue.publish(second)

    assert await queue.receive(timeout_seconds=0) == first
    assert await queue.receive(timeout_seconds=0) == second


async def test_receiving_from_an_empty_queue_returns_none() -> None:
    assert await FakeCommandQueue().receive(timeout_seconds=0) is None


async def test_a_received_command_is_gone_from_the_queue_but_still_recorded() -> None:
    queue = FakeCommandQueue()
    command = a_command()
    await queue.publish(command)

    await queue.receive(timeout_seconds=0)

    assert await queue.receive(timeout_seconds=0) is None
    assert queue.published == [command]  # the history is kept for assertions


async def test_receiving_during_an_outage_raises() -> None:
    queue = FakeCommandQueue()
    queue.go_down()

    with pytest.raises(QueueUnavailableError):
        await queue.receive(timeout_seconds=0)


@pytest.mark.parametrize(
    "raw",
    [
        '{"job_id": "%s", "attempt": true}',
        '{"job_id": "%s", "attempt": 2.5}',
        '{"job_id": "%s", "attempt": "3"}',
        '{"job_id": "%s", "attempt": 0}',
    ],
)
def test_the_redis_decoder_drops_a_message_whose_attempt_is_not_a_real_integer(raw: str) -> None:
    # No server needed: decoding is plain JSON. int() would have turned these into 1, 2, 3.
    from app.infrastructure.messaging.redis_command_queue import _decode

    assert _decode(raw % uuid.uuid4()) is None


@pytest.mark.parametrize("job_id", ["123", "1.5", "true", "null", "[]", "{}"])
def test_the_redis_decoder_drops_a_message_whose_job_id_is_not_a_string(job_id: str) -> None:
    # UUID(123) raises AttributeError, which the decoder did not catch: one such
    # message would crash the worker loop instead of being dropped.
    from app.infrastructure.messaging.redis_command_queue import _decode

    assert _decode('{"job_id": ' + job_id + ', "attempt": 1}') is None


async def test_a_message_with_a_numeric_job_id_does_not_stop_the_worker() -> None:
    # Codex's reproduction, end to end through the real adapter and the loop.
    from app.infrastructure.messaging.redis_command_queue import RedisCommandQueue
    from app.worker.loop import WorkerLoop

    class RedisStub:
        async def delete(self, *_):  # type: ignore[no-untyped-def]
            return 1

        async def rpop(self, name: str) -> str:
            return '{"job_id": 123, "attempt": 1}'

    loop = WorkerLoop(RedisCommandQueue(RedisStub()), None, poll_seconds=0)  # type: ignore[arg-type]

    assert await loop.run_once() is False  # the message is dropped, nothing raised


async def test_a_message_that_is_not_utf8_is_dropped_not_raised() -> None:
    # The shared client decodes replies as UTF-8 (decode_responses=True), so a
    # non-UTF-8 payload fails inside redis-py, before our decoder sees it.
    from app.infrastructure.messaging.redis_command_queue import RedisCommandQueue

    class RedisStub:
        async def eval(self, *_) -> str:  # type: ignore[no-untyped-def]
            return b"\xff".decode("utf-8")  # raises UnicodeDecodeError, like redis-py

    assert await RedisCommandQueue(RedisStub()).receive(0) is None  # type: ignore[arg-type]


def test_the_redis_decoder_drops_json_nested_too_deep_to_parse() -> None:
    # json.loads raises RecursionError on very deep nesting: still just a bad message.
    from app.infrastructure.messaging.redis_command_queue import _decode

    assert _decode("[" * 100_000 + "]" * 100_000) is None


async def test_the_fake_waits_like_the_real_queue_when_given_a_timeout() -> None:
    # The worker loop relies on receive() blocking up to the timeout (BRPOP does);
    # a fake that returns at once would hide timing bugs.
    import asyncio

    queue = FakeCommandQueue()
    command = ProcessMediaCommand(job_id=uuid.uuid4(), attempt=1)

    async def publish_soon() -> None:
        await asyncio.sleep(0.01)
        await queue.publish(command)

    publisher = asyncio.create_task(publish_soon())
    received = await queue.receive(timeout_seconds=0.5)
    await publisher

    assert received == command


async def test_the_fake_does_not_wait_when_the_timeout_is_zero() -> None:
    assert await FakeCommandQueue().receive(timeout_seconds=0) is None


async def test_redis_receive_waits_in_short_slices_until_the_deadline(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import json

    from app.infrastructure.messaging import redis_command_queue as mod
    from app.infrastructure.messaging.redis_command_queue import RedisCommandQueue

    command = a_command()
    timeouts: list[float] = []
    now = [0.0]

    class RedisStub:
        async def eval(self, *_):  # type: ignore[no-untyped-def]
            if len(timeouts) < 2:
                return None  # the list is still empty
            return json.dumps({"job_id": str(command.job_id), "attempt": command.attempt})

        async def blmove(self, source, target, timeout, *_):  # type: ignore[no-untyped-def]
            timeouts.append(timeout)
            now[0] += timeout
            return None if len(timeouts) == 1 else "something arrived"

    monkeypatch.setattr(mod.time, "monotonic", lambda: now[0])

    received = await RedisCommandQueue(RedisStub()).receive(timeout_seconds=6.0)  # type: ignore[arg-type]

    assert received == command
    assert timeouts == [4.0, 2.0]


async def test_redis_receive_never_blocks_for_a_sub_millisecond_timeout(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # Redis turns a timeout below 1 ms into 0, and 0 means "block forever".
    from app.infrastructure.messaging import redis_command_queue as mod
    from app.infrastructure.messaging.redis_command_queue import RedisCommandQueue

    timeouts: list[float] = []
    now = [0.0]

    class RedisStub:
        async def eval(self, *_):  # type: ignore[no-untyped-def]
            return None

        async def blmove(self, source, target, timeout, *_):  # type: ignore[no-untyped-def]
            timeouts.append(timeout)
            if len(timeouts) > 3:
                raise AssertionError(f"still polling: {timeouts}")  # never hang the suite
            # Jitter: the second slice returns 0.4 ms early, leaving 0.0004 s to wait.
            now[0] += timeout - (0.0004 if len(timeouts) == 2 else 0.0)
            return None

    monkeypatch.setattr(mod.time, "monotonic", lambda: now[0])

    received = await RedisCommandQueue(RedisStub()).receive(timeout_seconds=6.0)  # type: ignore[arg-type]

    assert received is None
    assert all(t >= mod.MIN_BLOCK_SECONDS for t in timeouts), timeouts


async def test_redis_receive_with_a_tiny_timeout_still_takes_a_waiting_command() -> None:
    # Below the blocking floor, read without blocking instead of returning None unread.
    import json

    from app.infrastructure.messaging.redis_command_queue import RedisCommandQueue

    command = a_command()

    class RedisStub:
        async def eval(self, *_):  # type: ignore[no-untyped-def]
            return json.dumps({"job_id": str(command.job_id), "attempt": command.attempt})

        async def blmove(self, *_):  # type: ignore[no-untyped-def]
            raise AssertionError("must not block below the floor")

    assert await RedisCommandQueue(RedisStub()).receive(timeout_seconds=0.005) == command  # type: ignore[arg-type]


def test_the_redis_decoder_drops_an_attempt_postgresql_cannot_store() -> None:
    # jobs.attempt is INTEGER (int32). A bigger value would fail inside claim() on
    # every try, so the worker would put it back forever and slow every other job.
    from app.infrastructure.messaging.redis_command_queue import _decode

    raw = '{"job_id": "%s", "attempt": 2147483648}' % uuid.uuid4()  # noqa: UP031
    assert _decode(raw) is None
    assert _decode('{"job_id": "%s", "attempt": 2147483647}' % uuid.uuid4()) is not None  # noqa: UP031


async def test_redis_errors_do_not_leak_the_server_address() -> None:
    # The message reaches clients (503 body) and is stored on the job and lesson, so
    # it must be a fixed public text; the Redis detail stays in the server log.
    from redis.exceptions import ConnectionError as RedisConnectionError

    from app.infrastructure.messaging.redis_command_queue import RedisCommandQueue

    class Unreachable:
        async def eval(self, *_):  # type: ignore[no-untyped-def]
            raise RedisConnectionError("Error 111 connecting to redis-internal:6379.")

    queue = RedisCommandQueue(Unreachable())  # type: ignore[arg-type]
    for call in (lambda: queue.publish(a_command()), lambda: queue.receive(0)):
        with pytest.raises(QueueUnavailableError) as raised:
            await call()
        assert "redis-internal" not in str(raised.value)
        assert "6379" not in str(raised.value)


async def test_the_fake_adds_no_copy_of_a_command_that_is_still_waiting() -> None:
    queue = FakeCommandQueue()
    command = a_command()

    await queue.publish(command)
    await queue.publish(command)

    assert await queue.receive(0) == command
    assert await queue.receive(0) is None


async def test_the_fake_takes_a_command_again_once_it_was_received() -> None:
    queue = FakeCommandQueue()
    command = a_command()
    await queue.publish(command)
    await queue.receive(0)

    await queue.publish(command)

    assert await queue.receive(0) == command


async def test_the_fake_always_takes_a_command_put_back() -> None:
    # put_back adds the command even if one looks like it still waits (Redis: a mark
    # left behind), because the caller holds the only real copy.
    queue = FakeCommandQueue()
    command = a_command()
    await queue.publish(command)

    await queue.put_back(command)

    assert await queue.receive(0) == command
    assert await queue.receive(0) == command
