"""Hint value object for practice sessions."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Hint:
    """Represents a generated hint for a sentence."""

    level: int
    text: str
