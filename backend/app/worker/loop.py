"""WorkerLoop: the inbound adapter that feeds the handler from the queue.

It knows two ports/objects only: the `CommandQueue` it reads from and the
`CommandHandler` it hands each command to. Nothing here mentions Redis or a
database session.

A worker is a long-running process, so it must survive trouble instead of
dying on it: an unreachable queue, or an unexpected error while reading it, is
logged and waited out. An unexpected error in the handler (e.g. PostgreSQL
restarting) puts the command back at the end of the queue and backs off, so
the command is not lost; if the queue refuses it too, it is held (bounded)
and retried. A job row that can never load (corrupt data) is dropped earlier,
by ProcessMediaHandler (StoredJobUnreadableError), since waiting would never fix it.
"""

import asyncio
import contextlib
import logging
from enum import Enum, auto
from typing import Protocol

from app.application.commands.process_media import ProcessMediaCommand
from app.application.ports.command_queue import CommandQueue
from app.domain.entities.job import Job
from app.domain.exceptions import QueueUnavailableError

logger = logging.getLogger(__name__)

# How long a stopping worker may spend on its last try to put a held command back.
SHUTDOWN_PUT_BACK_SECONDS = 2.0
# How many refused commands a worker may hold before it stops taking new ones.
MAX_HELD_COMMANDS = 10


class CommandHandler(Protocol):
    """What the loop needs: something that handles one command. In production that is
    `ProcessMediaHandler` over `SqlAlchemyJobTransactions` (a short transaction per
    state change); in the loop's own tests, a handler that only claims."""

    async def handle(self, command: ProcessMediaCommand) -> Job | None: ...


class _Step(Enum):
    WORKED = auto()  # a command was taken off the queue
    IDLE = auto()  # the queue was reachable but empty
    QUEUE_DOWN = auto()  # the queue could not be reached
    HANDLER_FAILED = auto()  # a command was taken, failed, and was put back


class WorkerLoop:
    def __init__(
        self,
        queue: CommandQueue,
        handler: CommandHandler,
        poll_seconds: float = 4.0,
        retry_delay_seconds: float = 5.0,
        max_held: int = MAX_HELD_COMMANDS,
    ) -> None:
        self._queue = queue
        self._handler = handler
        self._poll_seconds = poll_seconds
        self._retry_delay_seconds = retry_delay_seconds
        # Failed commands the queue refused to take back. Held here (not dropped) and
        # retried before each receive, so a Redis blip cannot lose them. Holding does
        # not stop the worker reading: Redis can refuse writes (LPUSH is
        # flagged denyoom, so maxmemory + noeviction refuses it) while a waiting command
        # can still be taken, and the other jobs must not wait for that.
        # Bounded, so memory cannot grow forever.
        self._held: list[ProcessMediaCommand] = []
        self._max_held = max_held

    async def run_once(self) -> bool:
        """Handle at most one command. True when a command was taken off the queue."""
        return await self._step() in (_Step.WORKED, _Step.HANDLER_FAILED)

    async def _step(self) -> _Step:
        await self._flush_held()
        if len(self._held) >= self._max_held:
            return _Step.QUEUE_DOWN  # full: take nothing more, back off, try again
        try:
            command = await self._queue.receive(self._poll_seconds)
        except QueueUnavailableError as error:
            logger.warning("queue unavailable: %s", error)
            return _Step.QUEUE_DOWN
        except Exception:
            # A bug in an adapter must not end a long-running worker: log it with the
            # traceback and back off as for an outage, then try again.
            logger.exception("unexpected error while reading the queue")
            return _Step.QUEUE_DOWN
        if command is None:
            return _Step.IDLE

        try:
            handled = await self._handler.handle(command)
        except Exception:
            # The queue already removed the command. Dropping it would leave
            # the job PENDING forever, so put it back and back off, as for an outage.
            logger.exception("handler failed for job %s; putting it back", command.job_id)
            if not await self._put_back(command):
                self._held.append(command)
            return _Step.HANDLER_FAILED

        if handled is None:
            logger.info("ignored command for job %s (attempt %s)", command.job_id, command.attempt)
        else:
            # FAILED and CANCELLED come back here too, so name the status.
            logger.info(
                "handled job %s (attempt %s): now %s",
                handled.id,
                command.attempt,
                handled.status.value,
            )
        return _Step.WORKED

    async def _put_back(self, command: ProcessMediaCommand) -> bool:
        """Return the command to the queue. False if the queue refused it."""
        try:
            await self._queue.put_back(command)
        except QueueUnavailableError:
            # Expected and retried every step while Redis refuses writes; the adapter
            # already logged the Redis detail, so no traceback here.
            logger.warning("could not put job %s back yet; will retry", command.job_id)
            return False
        except Exception:
            logger.exception("could not put job %s back yet; will retry", command.job_id)
            return False
        return True

    async def _flush_held(self) -> None:
        """Put held commands back, oldest first, until the queue refuses one."""
        while self._held and await self._put_back(self._held[0]):
            self._held.pop(0)

    async def run(self, stop: asyncio.Event) -> None:
        """Keep working until `stop` is set."""
        logger.info("worker loop started")
        while not stop.is_set():
            step = await self._step()
            if step in (_Step.QUEUE_DOWN, _Step.HANDLER_FAILED):
                # Back off: asking again at once would only hammer a dead queue. Rest on
                # `stop` so a shutdown request ends the rest at once, not after it.
                await _rest(stop, self._retry_delay_seconds)
            elif step is _Step.IDLE:
                # `receive` already waited `poll_seconds`, so do not wait again;
                # just let other tasks run before asking again.
                await asyncio.sleep(0)
        if self._held:
            # Redis may have come back during the last rest: one short last try.
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._flush_held(), timeout=SHUTDOWN_PUT_BACK_SECONDS)
            for lost in self._held:
                logger.error("stopping with job %s not put back on the queue", lost.job_id)
        logger.info("worker loop stopped")


async def _rest(stop: asyncio.Event, seconds: float) -> None:
    """Sleep `seconds`, or less if `stop` is set meanwhile."""
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), timeout=seconds)
