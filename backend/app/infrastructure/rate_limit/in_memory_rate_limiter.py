"""In-memory rate limiter with the same fixed-window rule as the Redis one.

For tests, and for running the API without Redis. It lives in one process, so
it is not a substitute for the Redis adapter once there is more than one.
"""

import math
import time
from collections.abc import Callable

from app.application.ports.rate_limiter import RateLimitDecision, RateLimiter


class InMemoryRateLimiter(RateLimiter):
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        # key -> (calls so far, when the window closes)
        self._windows: dict[str, tuple[int, float]] = {}

    async def hit(self, key: str, limit: int, window_seconds: int) -> RateLimitDecision:
        now = self._clock()
        count, closes_at = self._windows.get(key, (0, 0.0))
        if count == 0 or now >= closes_at:
            count, closes_at = 0, now + window_seconds

        count += 1
        self._windows[key] = (count, closes_at)

        if count <= limit:
            return RateLimitDecision(allowed=True)
        return RateLimitDecision(
            allowed=False, retry_after_seconds=max(1, math.ceil(closes_at - now))
        )
