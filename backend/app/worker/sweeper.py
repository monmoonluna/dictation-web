"""Runs `SweepJobs` from time to time beside the worker loop."""

import asyncio
import contextlib
import logging
from typing import Protocol

logger = logging.getLogger(__name__)

# Not shorter than PENDING_AFTER: each pass may queue a still-waiting job once more.
SWEEP_INTERVAL_SECONDS = 300.0


class Sweep(Protocol):
    async def execute(self) -> None: ...


async def run_sweeper(
    sweep: Sweep, stop: asyncio.Event, interval_seconds: float = SWEEP_INTERVAL_SECONDS
) -> None:
    while not stop.is_set():
        try:
            await sweep.execute()
        except Exception:
            # e.g. the database is down: the next pass tries again.
            logger.exception("job sweep failed")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=interval_seconds)
