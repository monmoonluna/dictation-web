"""StreamSlots on Redis: one sorted set per user, `stream_slots:{owner}`.

Each member is a slot, scored with the time it expires. Lua scripts drop the expired
ones, count and add in one step, so API processes share one count. Time is Redis's own,
so their clocks do not have to agree. The key expires with its newest slot.
"""

import logging
import uuid

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.application.ports.stream_slots import StreamSlots

logger = logging.getLogger(__name__)

_NOW_MS = """
local t = redis.call('TIME')
local now = t[1] * 1000 + math.floor(t[2] / 1000)
"""
# KEYS[1] slots; ARGV[1] slot, ARGV[2] TTL in ms, ARGV[3] limit.
_ACQUIRE = (
    _NOW_MS
    + """
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[3]) then return 0 end
redis.call('ZADD', KEYS[1], now + ARGV[2], ARGV[1])
redis.call('PEXPIRE', KEYS[1], ARGV[2])
return 1
"""
)
# KEYS[1] slots; ARGV[1] slot, ARGV[2] TTL in ms.
_RENEW = (
    _NOW_MS
    + """
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
if not redis.call('ZSCORE', KEYS[1], ARGV[1]) then return 0 end
redis.call('ZADD', KEYS[1], now + ARGV[2], ARGV[1])
redis.call('PEXPIRE', KEYS[1], ARGV[2])
return 1
"""
)


class RedisStreamSlots(StreamSlots):
    def __init__(self, client: Redis, ttl_seconds: float = 30.0) -> None:
        self._client = client
        self.ttl_seconds = ttl_seconds

    async def acquire(self, owner: str, limit: int) -> str | None:
        slot = uuid.uuid4().hex
        try:
            taken = await self._client.eval(_ACQUIRE, 1, _key(owner), slot, self._ttl_ms(), limit)
        except RedisError as error:
            logger.warning("stream slots unavailable, letting the stream open: %s", error)
            return slot
        return slot if taken else None

    async def renew(self, owner: str, slot: str) -> bool:
        try:
            return bool(await self._client.eval(_RENEW, 1, _key(owner), slot, self._ttl_ms()))
        except RedisError as error:
            logger.warning("stream slots unavailable, keeping the stream: %s", error)
            return True

    async def release(self, owner: str, slot: str) -> None:
        try:
            await self._client.zrem(_key(owner), slot)
        except RedisError as error:
            logger.warning("could not release a stream slot, it will expire: %s", error)

    def _ttl_ms(self) -> int:
        return int(self.ttl_seconds * 1000)


def _key(owner: str) -> str:
    return f"stream_slots:{owner}"
