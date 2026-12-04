"""RateLimiter port (task 7.6): count calls per subject, per time window.

In the application layer next to `CommandQueue`: it is a rule about how the
application may be used, not about the dictation domain. Redis is one adapter
behind it and a dict is another.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    # Seconds until the window ends. Meaningful when `allowed` is False.
    retry_after_seconds: int = 0


class RateLimiter(ABC):
    @abstractmethod
    async def hit(self, key: str, limit: int, window_seconds: int) -> RateLimitDecision:
        """Count one call against `key` and say whether it is within `limit`.

        The window is fixed: it opens at the first call and closes
        `window_seconds` later, whatever happens in between. A refused call is
        counted too, so hammering a closed door does not reopen it sooner but
        does not keep it shut longer either.

        An adapter that cannot reach its store answers `allowed`. A limiter
        that is down must not take login down with it.
        """
