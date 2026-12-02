"""CommandQueue backed by a Redis list.

`LPUSH` puts a message at the head, `BRPOP` takes one from the tail and waits
when the list is empty, so messages leave in the order they arrived. Reuses
the Redis client the project already shares (`get_queue_client`).

Two things this adapter hides so the rest of the code does not have to know
about Redis:
- Redis errors become `QueueUnavailableError`, the port's own error.
- A message nobody can read is dropped, not raised. One poisoned message must
  not stop the worker from serving the commands behind it.
"""

import json
import logging
import time
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.application.commands.process_media import ProcessMediaCommand
from app.application.ports.command_queue import CommandQueue
from app.domain.exceptions import InvalidJobError, QueueUnavailableError

logger = logging.getLogger(__name__)

DEFAULT_QUEUE_NAME = "media:commands"

# redis-py 8 gives every connection a 5 s socket read timeout by default, and a
# BRPOP blocking that long fails with TimeoutError (it would look like an outage).
# Block a little less; an empty queue just returns None and the worker asks again.
MAX_BLOCK_SECONDS = 4.0
# Redis truncates a blocking timeout to whole milliseconds, and 0 means "block
# forever". Scheduler jitter can leave a tiny positive remainder, so never send less.
MIN_BLOCK_SECONDS = 0.01
MAX_STORED_ATTEMPT = 2**31 - 1
PUBLIC_UNAVAILABLE_MESSAGE = (
    "The job queue is temporarily unavailable"  # PostgreSQL INTEGER, the type of jobs.attempt
)


class RedisCommandQueue(CommandQueue):
    def __init__(self, client: Redis, queue_name: str = DEFAULT_QUEUE_NAME) -> None:
        self._client = client
        self.queue_name = queue_name

    async def publish(self, command: ProcessMediaCommand) -> None:
        try:
            await self._client.lpush(self.queue_name, _encode(command))
        except RedisError as error:
            # The message reaches clients (503) and is stored on the job and lesson:
            # a fixed public text. The Redis detail (host, port) goes to the log only.
            logger.error("could not publish to the job queue: %s", error)
            raise QueueUnavailableError(PUBLIC_UNAVAILABLE_MESSAGE) from error

    async def receive(self, timeout_seconds: float) -> ProcessMediaCommand | None:
        try:
            raw = await self._pop(timeout_seconds)
        except UnicodeDecodeError:
            # The shared client decodes replies as UTF-8, so a non-UTF-8 payload fails
            # inside redis-py after the item was already popped: drop it like any
            # other unreadable message instead of looking like an outage.
            logger.warning("dropping a queue message that is not valid UTF-8")
            return None
        except RedisError as error:
            logger.error("could not read the job queue: %s", error)
            raise QueueUnavailableError(PUBLIC_UNAVAILABLE_MESSAGE) from error
        return None if raw is None else _decode(raw)

    async def _pop(self, timeout_seconds: float) -> str | None:
        if timeout_seconds < MIN_BLOCK_SECONDS:
            # BRPOP with 0 would wait forever; our contract says 0 = do not wait. A wait
            # below the floor cannot be sent to BRPOP either: read once without blocking.
            return await self._client.rpop(self.queue_name)
        deadline = time.monotonic() + timeout_seconds
        while True:
            remaining = deadline - time.monotonic()
            if remaining < MIN_BLOCK_SECONDS:
                return None
            popped = await self._client.brpop(
                [self.queue_name], timeout=min(remaining, MAX_BLOCK_SECONDS)
            )
            if popped is not None:
                return popped[1]


def _encode(command: ProcessMediaCommand) -> str:
    return json.dumps({"job_id": str(command.job_id), "attempt": command.attempt})


def _decode(raw: str) -> ProcessMediaCommand | None:
    try:
        data = json.loads(raw)
        job_id = data["job_id"]
        # UUID() raises AttributeError (not caught below) for a number, bool, list or
        # object, so check the JSON type first. No int() on attempt either: it would
        # read true, 2.5 or "3" as a count; the command checks the type.
        if not isinstance(job_id, str):
            raise TypeError(f"job_id must be a string, got {job_id!r}")
        attempt = data["attempt"]
        # jobs.attempt is INTEGER: a bigger number fails inside claim() on every try,
        # and the worker would keep putting it back. Bad message, drop it here.
        if isinstance(attempt, int) and attempt > MAX_STORED_ATTEMPT:
            raise ValueError(f"attempt {attempt} does not fit the jobs table")
        return ProcessMediaCommand(job_id=UUID(job_id), attempt=data["attempt"])
    except (ValueError, KeyError, TypeError, RecursionError, InvalidJobError):
        # RecursionError: json.loads on absurdly deep nesting; still just a bad message.
        logger.warning("dropping an unreadable queue message: %r", raw[:200])
        return None
