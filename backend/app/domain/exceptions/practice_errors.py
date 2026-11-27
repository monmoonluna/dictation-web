"""Domain exceptions for practice and scoring."""


class PracticeError(Exception):
    """Base error for practice and scoring domain rules."""

    code: str = "PRACTICE_ERROR"


class UnknownScoringStrategyError(PracticeError):
    """Raised when a requested scoring strategy is not registered."""

    code: str = "UNKNOWN_STRATEGY"
