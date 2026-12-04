"""Fixed-window rate limiter on the shared Redis client (task 7.6).

No new library: one counter key per subject, created with a TTL equal to the
window. The increment and the TTL are set in one Lua script, because doing them
as two commands leaves a key with no expiry if the process dies in between,
and that subject would then be refused for ever.
"""

import logging

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.application.ports.rate_limiter import RateLimitDecision, RateLimiter

logger = logging.getLogger(__name__)

# Returns {count, seconds left}. The TTL check repairs a key that has none,
# however it came to be that way.
_HIT = """
local count = redis.call('INCR', KEYS[1])
local ttl = redis.call('TTL', KEYS[1])
if count == 1 or ttl < 0 then
  redis.call('EXPIRE', KEYS[1], ARGV[1])
  ttl = tonumber(ARGV[1])
end
return {count, ttl}
"""


class RedisRateLimiter(RateLimiter):
    def __init__(self, client: Redis) -> None:
        self._client = client

    async def hit(self, key: str, limit: int, window_seconds: int) -> RateLimitDecision:
        try:
            count, ttl = await self._client.eval(_HIT, 1, key, window_seconds)
        except (RedisError, OSError) as exc:
            # Fail open, and say so: with Redis down nobody is limited.
            logger.warning("rate limiter unavailable, allowing the call: %s", type(exc).__name__)
            return RateLimitDecision(allowed=True)

        if int(count) <= limit:
            return RateLimitDecision(allowed=True)
        return RateLimitDecision(allowed=False, retry_after_seconds=max(1, int(ttl)))
