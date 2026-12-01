"""Domain errors.

These carry no HTTP status: the API layer decides how to present them.
"""


class DomainError(Exception):
    """Base class for every expected business error."""

    code = "DOMAIN_ERROR"


class InvalidEmailError(DomainError):
    code = "INVALID_EMAIL"


class InvalidPasswordHashError(DomainError):
    code = "INVALID_PASSWORD_HASH"


class EmailAlreadyExistsError(DomainError):
    code = "EMAIL_ALREADY_EXISTS"


class InvalidCredentialsError(DomainError):
    code = "INVALID_CREDENTIALS"


class UserNotFoundError(DomainError):
    code = "USER_NOT_FOUND"


class InactiveUserError(DomainError):
    code = "USER_INACTIVE"


class InvalidTokenError(DomainError):
    code = "INVALID_TOKEN"


class InvalidSettingsError(DomainError):
    code = "INVALID_SETTINGS"


class ForbiddenError(DomainError):
    code = "FORBIDDEN"


class LessonNotFoundError(DomainError):
    code = "LESSON_NOT_FOUND"


class InvalidLessonError(DomainError):
    code = "INVALID_LESSON"


class InvalidSentenceError(DomainError):
    code = "INVALID_SENTENCE"


class InvalidJobError(DomainError):
    code = "INVALID_JOB"


class InvalidJobTransitionError(DomainError):
    code = "INVALID_JOB_TRANSITION"


class TranscriptionFailedError(DomainError):
    code = "TRANSCRIPTION_FAILED"
