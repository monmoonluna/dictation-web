"""StreamSlots port: how many progress streams one user may hold at the same time.

Every open stream reads the database once a second, so the number open at once is what
has to be capped; limiting how often one is opened does not do that. A slot is a lease:
it is given back when the stream closes, and expires on its own if nobody renews it (a
process that died). An adapter that cannot reach its store lets the stream through, like
the rate limiter: a broken counter must not take the page down.
"""

import time
from abc import ABC, abstractmethod
from collections.abc import Callable


class StreamSlots(ABC):
    ttl_seconds: float

    @abstractmethod
    async def acquire(self, owner: str, limit: int) -> str | None:
        """Take a slot if `owner` holds fewer than `limit`; None otherwise. One step, so
        streams opening together cannot all pass the check."""

    @abstractmethod
    async def renew(self, owner: str, slot: str) -> bool:
        """Keep the slot for another TTL. False when it has already expired: the room may
        be taken by a newer stream, so this one has to end."""

    @abstractmethod
    async def release(self, owner: str, slot: str) -> None: ...


class StreamLease:
    """One held slot, renewed as the stream asks, at most every `renew_every_seconds`."""

    def __init__(
        self,
        slots: StreamSlots,
        owner: str,
        slot: str,
        *,
        renew_every_seconds: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._slots = slots
        self._owner = owner
        self._slot = slot
        self._every = renew_every_seconds or slots.ttl_seconds / 3
        self._clock = clock
        self._renewed_at = clock()

    async def keep(self) -> bool:
        if self._clock() - self._renewed_at < self._every:
            return True
        self._renewed_at = self._clock()
        return await self._slots.renew(self._owner, self._slot)

    async def release(self) -> None:
        await self._slots.release(self._owner, self._slot)
