"""A user may hold only so many progress streams at once (review of PR #67)."""

import uuid

from app.application.ports.stream_slots import StreamLease
from app.infrastructure.memory.in_memory_stream_slots import InMemoryStreamSlots
from app.infrastructure.messaging.redis_stream_slots import RedisStreamSlots


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


async def test_no_more_slots_than_the_limit_per_owner() -> None:
    slots = InMemoryStreamSlots()

    assert await slots.acquire("a", 2)
    assert await slots.acquire("a", 2)
    assert await slots.acquire("a", 2) is None
    assert await slots.acquire("b", 2)  # another user has their own


async def test_a_released_slot_can_be_taken_again() -> None:
    slots = InMemoryStreamSlots()
    held = await slots.acquire("a", 1)
    assert held

    await slots.release("a", held)

    assert await slots.acquire("a", 1)


async def test_a_slot_nobody_renews_expires() -> None:
    # A process that died could not release it.
    clock = Clock()
    slots = InMemoryStreamSlots(ttl_seconds=30, clock=clock)
    held = await slots.acquire("a", 1)
    assert held

    clock.now = 30.0

    assert await slots.renew("a", held) is False
    assert await slots.acquire("a", 1)


async def test_a_lease_keeps_its_slot_while_it_is_asked() -> None:
    clock = Clock()
    slots = InMemoryStreamSlots(ttl_seconds=30, clock=clock)
    held = await slots.acquire("a", 1)
    assert held
    lease = StreamLease(slots, "a", held, renew_every_seconds=10, clock=clock)

    for second in range(1, 101):
        clock.now = float(second)
        assert await lease.keep()

    assert await slots.acquire("a", 1) is None


async def test_a_lease_that_was_not_asked_in_time_is_lost() -> None:
    # A client that stopped reading: its slot may already belong to a newer stream.
    clock = Clock()
    slots = InMemoryStreamSlots(ttl_seconds=30, clock=clock)
    held = await slots.acquire("a", 1)
    assert held
    lease = StreamLease(slots, "a", held, renew_every_seconds=10, clock=clock)

    clock.now = 40.0

    assert await lease.keep() is False


async def test_slots_do_not_block_anyone_when_redis_is_down() -> None:
    # Same rule as the rate limiter: a broken counter must not take the page down.
    from redis.exceptions import ConnectionError as RedisConnectionError

    class Down:
        async def eval(self, *_):  # type: ignore[no-untyped-def]
            raise RedisConnectionError("gone")

        async def zrem(self, *_):  # type: ignore[no-untyped-def]
            raise RedisConnectionError("gone")

    slots = RedisStreamSlots(Down())  # type: ignore[arg-type]
    owner = str(uuid.uuid4())
    held = await slots.acquire(owner, 1)
    assert held
    assert await slots.renew(owner, held)
    await slots.release(owner, held)
