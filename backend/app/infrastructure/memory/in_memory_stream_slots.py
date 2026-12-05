"""StreamSlots without Redis, for tests. Counts within one process only."""

import time
import uuid
from collections.abc import Callable

from app.application.ports.stream_slots import StreamSlots


class InMemoryStreamSlots(StreamSlots):
    def __init__(
        self, ttl_seconds: float = 30.0, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.ttl_seconds = ttl_seconds
        self._clock = clock
        self._expiry: dict[str, dict[str, float]] = {}

    async def acquire(self, owner: str, limit: int) -> str | None:
        held = self._live(owner)
        if len(held) >= limit:
            return None
        slot = uuid.uuid4().hex
        held[slot] = self._clock() + self.ttl_seconds
        return slot

    async def renew(self, owner: str, slot: str) -> bool:
        held = self._live(owner)
        if slot not in held:
            return False
        held[slot] = self._clock() + self.ttl_seconds
        return True

    async def release(self, owner: str, slot: str) -> None:
        self._expiry.get(owner, {}).pop(slot, None)

    def _live(self, owner: str) -> dict[str, float]:
        now = self._clock()
        held = {s: until for s, until in self._expiry.get(owner, {}).items() if until > now}
        self._expiry[owner] = held
        return held
