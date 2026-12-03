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


class JobNotFoundError(DomainError):
    code = "JOB_NOT_FOUND"


class JobAlreadyRunningError(DomainError):
    """The lesson already has a job in progress (api-contract.md: 409)."""

    code = "JOB_ALREADY_RUNNING"


class QueueUnavailableError(DomainError):
    """The queue cannot be reached: a server-side failure, shown as 503 by the API."""

    code = "QUEUE_UNAVAILABLE"


class TranscriptionFailedError(DomainError):
    code = "TRANSCRIPTION_FAILED"


class MediaPreparationError(DomainError):
    """The worker could not turn a lesson's media into audio it can process.

    Raised behind the `MediaPreparer` port, so the handler never sees B's own
    errors. `permanent` decides how the job fails: a corrupt or too-long file
    will fail again (PERMANENT, no retry), a storage timeout may not (TRANSIENT).
    """

    code = "MEDIA_PREPARATION_FAILED"

    def __init__(self, message: str, *, permanent: bool = False) -> None:
        super().__init__(message)
        self.permanent = permanent
