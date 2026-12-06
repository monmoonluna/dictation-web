"""CommandQueue backed by a Redis list.

`LPUSH` puts a message at the head and a Lua script takes one from the tail, so
messages leave in the order they arrived. On an empty list the adapter waits with
`BLMOVE queue queue RIGHT RIGHT`, which blocks without removing anything. Reuses
the Redis client the project already shares (`get_queue_client`).

Two things this adapter hides so the rest of the code does not have to know
about Redis:
- Redis errors become `QueueUnavailableError`, the port's own error.
- A message nobody can read is dropped, not raised. One poisoned message must
  not stop the worker from serving the commands behind it.
- A command that is still waiting is not added twice. The sweeper sends a PENDING
  job again on every pass; without this, a busy worker would find one copy per pass.
  Each waiting command has a mark `<queue>:waiting:<job_id>:<attempt>`. One Lua
  script sets the mark (only if absent) and pushes, and another pops and removes
  the mark, so the list and the mark cannot split, even if the worker dies. The mark
  also expires on its own: a mark left behind (a lost list) blocks a resend for at
  most WAITING_TTL_SECONDS, and a command waiting longer than that may get one
  more copy per period, which `claim` ignores. The expiry is not refreshed on a
  resend, or a left-behind mark would never go away.
- `put_back` (the worker returning a command it could not finish) always pushes
  and sets the mark again: the worker holds the only copy, so no mark may stop it.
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
# blocking command that long fails with TimeoutError (it would look like an outage).
# Block a little less; an empty queue just returns None and the worker asks again.
MAX_BLOCK_SECONDS = 4.0
# Redis truncates a blocking timeout to whole milliseconds, and 0 means "block
# forever". Scheduler jitter can leave a tiny positive remainder, so never send less.
MIN_BLOCK_SECONDS = 0.01
MAX_STORED_ATTEMPT = 2**31 - 1  # PostgreSQL INTEGER, the type of jobs.attempt
PUBLIC_UNAVAILABLE_MESSAGE = "The job queue is temporarily unavailable"
WAITING_TTL_SECONDS = 3600  # longer than the sweeper's 5 min, short if a mark is left behind

# KEYS[1] queue, KEYS[2] mark; ARGV[1] message, ARGV[2] mark TTL. Push only if no copy waits.
_PUBLISH_ONCE = """
if redis.call('SET', KEYS[2], '1', 'NX', 'EX', ARGV[2]) then
  redis.call('LPUSH', KEYS[1], ARGV[1])
  return 1
end
return 0
"""
# Same keys and arguments. Always push; the mark only stops the sweeper adding a copy.
_PUT_BACK = """
redis.call('SET', KEYS[2], '1', 'EX', ARGV[2])
redis.call('LPUSH', KEYS[1], ARGV[1])
return 1
"""
# KEYS[1] queue; ARGV[1] mark prefix. Pop and remove the mark in one step. The mark's
# name comes from the message, so it is built here (fine on one Redis, not a cluster).
# A message that cannot be read is still popped; Python decides what to log.
_TAKE = """
local raw = redis.call('RPOP', KEYS[1])
if not raw then return false end
local ok, data = pcall(cjson.decode, raw)
if ok and type(data) == 'table' and type(data.job_id) == 'string'
    and type(data.attempt) == 'number' then
  redis.call('DEL', ARGV[1] .. data.job_id .. ':' .. string.format('%.0f', data.attempt))
end
return raw
"""


class RedisCommandQueue(CommandQueue):
    def __init__(self, client: Redis, queue_name: str = DEFAULT_QUEUE_NAME) -> None:
        self._client = client
        self.queue_name = queue_name

    async def publish(self, command: ProcessMediaCommand) -> None:
        await self._push(_PUBLISH_ONCE, command)

    async def put_back(self, command: ProcessMediaCommand) -> None:
        await self._push(_PUT_BACK, command)

    async def _push(self, script: str, command: ProcessMediaCommand) -> None:
        try:
            await self._client.eval(
                script,
                2,
                self.queue_name,
                self._mark(command),
                _encode(command),
                WAITING_TTL_SECONDS,
            )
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

    def _mark(self, command: ProcessMediaCommand) -> str:
        return f"{self._mark_prefix()}{command.job_id}:{command.attempt}"

    def _mark_prefix(self) -> str:
        return f"{self.queue_name}:waiting:"

    async def _pop(self, timeout_seconds: float) -> str | None:
        deadline = time.monotonic() + timeout_seconds
        raw = await self._take()
        while raw is None:
            remaining = deadline - time.monotonic()
            # A wait below the floor cannot be sent: Redis would read it as 0, "forever".
            if remaining < MIN_BLOCK_SECONDS:
                break
            if await self._wait_for_a_message(min(remaining, MAX_BLOCK_SECONDS)):
                raw = await self._take()  # None if another worker was quicker
        return raw

    async def _take(self) -> str | None:
        return await self._client.eval(_TAKE, 1, self.queue_name, self._mark_prefix())

    async def _wait_for_a_message(self, seconds: float) -> bool:
        """Block until the list has a message. Moves the tail onto itself: nothing leaves."""
        try:
            waiting = await self._client.blmove(
                self.queue_name, self.queue_name, seconds, "RIGHT", "RIGHT"
            )
        except UnicodeDecodeError:
            return True  # something is there; `_take` pops it and `receive` drops it
        return waiting is not None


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
