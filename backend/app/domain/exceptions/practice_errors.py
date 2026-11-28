"""Domain exceptions for practice and scoring."""


class PracticeError(Exception):
    """Base error for practice and scoring domain rules."""

    code: str = "PRACTICE_ERROR"


class UnknownScoringStrategyError(PracticeError):
    """Raised when a requested scoring strategy is not registered."""

    code: str = "UNKNOWN_STRATEGY"


class SessionNotFoundError(PracticeError):
    """Raised when a practice session does not exist or belongs to another user."""

    code: str = "SESSION_NOT_FOUND"


class SentenceNotFoundError(PracticeError):
    """Raised when a sentence does not exist or does not belong to the session lesson."""

    code: str = "SENTENCE_NOT_FOUND"


class SessionAlreadyFinishedError(PracticeError):
    """Raised when attempting to modify an already finished session."""

    code: str = "SESSION_FINISHED"


class LessonEmptyError(PracticeError):
    """Raised when starting a practice session for a lesson with no sentences."""

    code: str = "LESSON_EMPTY"


class ModeNotSupportedError(PracticeError):
    """Raised when an unsupported practice mode is requested."""

    code: str = "MODE_NOT_SUPPORTED"


class IncompleteFeedbackError(PracticeError):
    """Raised when building a FeedbackReport without required fields."""

    code: str = "INCOMPLETE_FEEDBACK"


class InvalidStatsFilterError(PracticeError):
    """Raised when statistics filter parameters violate domain constraints."""

    code: str = "INVALID_STATS_FILTER"
