"""JobProgressStore on Redis: `job:progress:{id}` (JSON) and `job:seq:{id}` (a counter).

Both expire a day after their last write, so a deleted or unwatched job leaves nothing
behind. A counter cannot expire during a stream (a stream lasts at most ten minutes and
counts on every event), and the client drops its `(version, seq)` on each new connection,
so a counter that restarts at 1 a day later is harmless.

A worker whose job was failed by the sweeper may still be transcribing after the user
retried. A Lua script compares attempts and writes in one step, so such a late report
cannot replace the newer attempt's record.
"""

import json
import logging
from datetime import UTC, datetime
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.application.ports.job_progress import JobProgress, JobProgressStore
from app.domain.value_objects.job_status import JobStatus

logger = logging.getLogger(__name__)

TTL_SECONDS = 24 * 60 * 60
MAX_MESSAGE = 200  # a status line, not a log

# KEYS[1] record; ARGV[1] new record, ARGV[2] its attempt, ARGV[3] TTL.
_SAVE_UNLESS_OLDER = """
local current = redis.call('GET', KEYS[1])
if current then
  local ok, data = pcall(cjson.decode, current)
  if ok and type(data) == 'table' and type(data.attempt) == 'number'
      and data.attempt > tonumber(ARGV[2]) then
    return 0
  end
end
redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[3])
return 1
"""


class RedisJobProgressStore(JobProgressStore):
    def __init__(self, client: Redis) -> None:
        self._client = client

    async def save(self, job_id: UUID, progress: JobProgress) -> None:
        record = {
            "attempt": progress.attempt,
            "status": progress.status.value,
            "percent": progress.percent,
            "message": progress.message,
            "reported_at": (progress.reported_at or datetime.now(UTC)).isoformat(),
        }
        try:
            await self._client.eval(
                _SAVE_UNLESS_OLDER,
                1,
                _progress_key(job_id),
                json.dumps(record),
                progress.attempt,
                TTL_SECONDS,
            )
        except RedisError as error:
            logger.warning("job %s: could not store its progress: %s", job_id, error)

    async def load(self, job_id: UUID) -> JobProgress | None:
        try:
            raw = await self._client.get(_progress_key(job_id))
        except RedisError as error:
            logger.warning("job %s: could not read its progress: %s", job_id, error)
            return None
        except UnicodeDecodeError:
            return None
        return None if raw is None else _decode(raw)

    async def next_seq(self, job_id: UUID) -> int | None:
        try:
            async with self._client.pipeline(transaction=True) as pipe:
                pipe.incr(_seq_key(job_id))
                pipe.expire(_seq_key(job_id), TTL_SECONDS)
                seq, _ = await pipe.execute()
            return seq
        except RedisError as error:
            logger.warning("job %s: could not number an event: %s", job_id, error)
            return None


def _progress_key(job_id: UUID) -> str:
    return f"job:progress:{job_id}"


def _seq_key(job_id: UUID) -> str:
    return f"job:seq:{job_id}"


def _decode(raw: str) -> JobProgress | None:
    try:
        data = json.loads(raw)
        attempt, percent = data["attempt"], data["percent"]
        # `type(...) is int`: a bool is an int in Python, and would pass isinstance.
        if type(attempt) is not int or type(percent) is not int or not 0 <= percent <= 100:
            return None
        message = data.get("message")  # absent in records written before it existed
        if message is not None and (type(message) is not str or len(message) > MAX_MESSAGE):
            return None
        reported_at = _decode_time(data.get("reported_at"))
        return JobProgress(attempt, JobStatus(data["status"]), percent, message, reported_at)
    except (ValueError, KeyError, TypeError, RecursionError):
        return None


def _decode_time(value: object) -> datetime | None:
    """None when absent or odd: the rest of the record is still good for display.
    A time without a zone is odd too, since it cannot be compared with ours."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo else None
