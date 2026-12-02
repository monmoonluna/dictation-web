"""Whether a failed job is worth running again.

TRANSIENT: the environment misbehaved (network, Redis, timeout); retrying may work.
PERMANENT: the input is the problem (corrupt or too long media); retrying cannot help.
"""

from enum import StrEnum


class JobErrorKind(StrEnum):
    TRANSIENT = "TRANSIENT"
    PERMANENT = "PERMANENT"
