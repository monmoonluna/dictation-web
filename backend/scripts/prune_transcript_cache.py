"""Remove transcript cache entries written under an older key version.

Every bump of `CACHE_KEY_PREFIX` leaves a generation of entries that nothing
can read. With the default TTL they expire within a day and nobody notices.
With `TRANSCRIPT_CACHE_TTL_SECONDS=0`, which `.env.example` documents as
"never expire", they stay for ever: the bump from v2 to v3 would be a
permanent leak rather than one cold cache.

So the bump has a companion:

    python -m scripts.prune_transcript_cache            # list what would go
    python -m scripts.prune_transcript_cache --delete   # actually remove it

It only ever touches keys that start with `transcript:` and whose version is
*older* than the current one, so a wrong `--delete` cannot reach a job, a
queue, anything else in the same Redis, or the generation a newer deployment
sharing that Redis is using.

`SCAN` rather than `KEYS`: `KEYS transcript:*` blocks the whole server while it
walks the keyspace, which on a shared Redis stalls every other project on the
machine. `UNLINK` rather than `DEL` for the same reason -- it frees the value
on a background thread.
"""

import argparse
import asyncio
import os
import re
import sys

# Importing the app reads Settings, which requires DATABASE_URL. Nothing here
# connects to Postgres, so a placeholder keeps the script runnable anywhere.
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://unused:unused@localhost:5432/unused")
os.environ.setdefault("SECRET_KEY", "unused-for-pruning")

from app.infrastructure.ai.cached_transcriber import CACHE_KEY_PREFIX  # noqa: E402
from app.infrastructure.messaging.queue_client import get_queue_client  # noqa: E402

# `transcript:v3` -> family `transcript`, version `v3`, generation 3
FAMILY, _, CURRENT_VERSION = CACHE_KEY_PREFIX.rpartition(":")
CURRENT_GENERATION = int(CURRENT_VERSION[1:])
SCAN_PATTERN = f"{FAMILY}:*"
VERSIONED = re.compile(rf"^{re.escape(FAMILY)}:v(\d+):")


def is_stale(key: str) -> bool:
    """True for a transcript key of a version *older* than this one.

    Older, not merely different. Two code versions can share one Redis -- a
    rolling deploy, or a dev box on an old branch next to a staging box on the
    new one -- and in that window a `--delete` run from the older side would
    otherwise unlink the generation the newer side is actively reading and
    writing. The newer side would survive it (a miss costs a recomputation),
    but minutes of Whisper output would go for nothing, and the operator ran a
    cleanup script, not a cache flush.

    The reverse leak is the cheaper one: a newer generation left behind after a
    rollback expires with its TTL, and under `TTL=0` it can be removed by hand
    or by this script once the newer code is deployed again.

    A key that does not match the versioned shape is left alone: it is not ours
    to judge, and deleting it would be exactly the overreach this script is
    written to avoid.
    """
    match = VERSIONED.match(key)
    return match is not None and int(match.group(1)) < CURRENT_GENERATION


async def run(delete: bool) -> int:
    client = get_queue_client()
    stale: list[str] = []
    kept = 0

    try:
        async for key in client.scan_iter(match=SCAN_PATTERN, count=500):
            name = key if isinstance(key, str) else key.decode()
            if is_stale(name):
                stale.append(name)
            else:
                kept += 1

        print(f"current prefix : {CACHE_KEY_PREFIX}")
        print(f"kept           : {kept}")
        print(f"stale          : {len(stale)}")

        for name in stale[:20]:
            print(f"  {name}")
        if len(stale) > 20:
            print(f"  ... and {len(stale) - 20} more")

        if not stale:
            print("nothing to do")
            return 0

        if not delete:
            print("\ndry run; pass --delete to remove them")
            return 0

        # Unlink in batches: one round trip per key would be slow on a large
        # keyspace, and one giant command would block the server.
        removed = 0
        for start in range(0, len(stale), 500):
            removed += await client.unlink(*stale[start : start + 500])
        print(f"\nremoved        : {removed}")
        return 0
    finally:
        await client.aclose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--delete",
        action="store_true",
        help="remove the stale keys instead of only listing them",
    )
    return asyncio.run(run(parser.parse_args().delete))


if __name__ == "__main__":
    sys.exit(main())
