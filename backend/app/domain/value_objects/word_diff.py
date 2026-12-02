"""Value objects for word-level alignment and diff reporting."""

from dataclasses import dataclass
from enum import StrEnum


class WordOp(StrEnum):
    """Word alignment operation types."""

    CORRECT = "correct"
    WRONG = "wrong"
    MISSING = "missing"
    EXTRA = "extra"


@dataclass(frozen=True)
class WordDiffItem:
    """Single aligned word comparison entry."""

    op: WordOp
    expected: str | None
    actual: str | None
    position: int
