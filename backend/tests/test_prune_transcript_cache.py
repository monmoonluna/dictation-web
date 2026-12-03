"""The prune script must only ever touch stale transcript keys.

It is a `--delete` against a shared Redis, so the test that matters is not
"does it remove the old ones" but "what does it refuse to touch". The dev
Redis also holds `media:commands` and whatever other projects on the machine
have put there.
"""

import pytest

from app.infrastructure.ai.cached_transcriber import CACHE_KEY_PREFIX
from scripts.prune_transcript_cache import (
    CURRENT_GENERATION,
    CURRENT_VERSION,
    FAMILY,
    SCAN_PATTERN,
    is_stale,
)


def test_it_reads_the_version_from_the_decorator() -> None:
    """Hard-coding the version here would let the two drift apart."""
    assert f"{FAMILY}:{CURRENT_VERSION}" == CACHE_KEY_PREFIX
    assert f"v{CURRENT_GENERATION}" == CURRENT_VERSION


def test_the_scan_pattern_stays_inside_the_transcript_family() -> None:
    assert f"{FAMILY}:*" == SCAN_PATTERN
    assert not SCAN_PATTERN.startswith("*")


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_an_older_version_is_stale(version: str) -> None:
    assert is_stale(f"{FAMILY}:{version}:fake:v1:abc123:detect:nots")


def test_the_current_version_is_kept() -> None:
    assert not is_stale(f"{CACHE_KEY_PREFIX}:fake:v1:abc123:detect:nots")


def test_a_newer_version_is_kept() -> None:
    """A --delete from the old side of a rolling deploy must not flush the new
    generation out from under the box that is still serving from it. A newer
    generation left behind after a rollback expires with its TTL instead."""
    assert not is_stale(f"{FAMILY}:v99:fake:v1:abc123:detect:nots")


def test_every_generation_below_the_current_one_is_stale() -> None:
    """Not just the one immediately before it: v3 cleans up after v1 as well,
    for a Redis that was never pruned at the earlier bump."""
    assert all(
        is_stale(f"{FAMILY}:v{generation}:fake:v1:abc123:detect:nots")
        for generation in range(1, CURRENT_GENERATION)
    )


def test_a_multi_digit_version_is_compared_as_a_number() -> None:
    """The comparison is numeric, not textual: "v10" sorts before "v9" as a
    string, which would mark the tenth generation stale from the ninth."""
    assert not is_stale(f"{FAMILY}:v10:fake:v1:abc123:detect:nots")
    assert is_stale(f"{FAMILY}:v01:fake:v1:abc123:detect:nots")


@pytest.mark.parametrize(
    "key",
    [
        "media:commands",
        "job:progress:0f2b1c54",
        "job:heartbeat:0f2b1c54",
        "rl:login:abcdef",
        "celery-task-meta-123",
        "some-other-project:cache:v1:x",
    ],
)
def test_it_never_claims_a_key_outside_the_family(key: str) -> None:
    """A wrong --delete must not be able to reach the queue or anyone else."""
    assert not is_stale(key)


@pytest.mark.parametrize(
    "key",
    [
        "transcript",
        "transcript:",
        "transcript:notaversion:x",
        "transcript:v:x",
        "transcript:3:x",
    ],
)
def test_a_transcript_key_of_an_unknown_shape_is_left_alone(key: str) -> None:
    """Not ours to judge. Deleting it would be the overreach the script avoids."""
    assert not is_stale(key)
