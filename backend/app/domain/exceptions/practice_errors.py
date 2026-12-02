"""Domain exceptions for practice and scoring."""


class PracticeError(Exception):
    """Base error for practice and scoring domain rules."""

    code: str = "PRACTICE_ERROR"


class UnknownScoringStrategyError(PracticeError):
    """Raised when a requested scoring strategy is not registered."""

    code: str = "UNKNOWN_STRATEGY"


class InputTooLongError(PracticeError):
    """Raised when input text exceeds the maximum allowed token count."""

    code: str = "INPUT_TOO_LONG"
