"""Domain exceptions for media ingestion."""

from app.domain.exceptions.errors import DomainError


class IngestionError(DomainError):
    """Base exception for media ingestion failures."""

    code = "INGESTION_ERROR"


class UnsupportedSourceError(IngestionError):
    """Raised when no media source is registered for the requested kind."""

    code = "UNSUPPORTED_SOURCE"


class InvalidMediaError(IngestionError):
    """Raised when a media input fails validation."""

    code = "INVALID_MEDIA"


class MediaNotFoundError(IngestionError):
    """Raised when a requested local media file does not exist."""

    code = "MEDIA_NOT_FOUND"


class MediaUnreadableError(IngestionError):
    """Raised when an existing media file cannot be read due to a storage/OS error."""

    code = "MEDIA_UNREADABLE"


class MediaNotStoredError(IngestionError):
    """Raised when a lesson's media was never kept on this server.

    A `youtube` or `podcast` lesson holds a remote URL in `media_path`: the
    worker streams it, normalizes it, transcribes it and keeps none of it. The
    lesson is real and readable, it just has no bytes here to serve -- which is
    a conflict with what the caller asked for, not a missing lesson.
    """

    code = "MEDIA_NOT_STORED"


class MediaTooLargeError(InvalidMediaError):
    """Raised when a media file exceeds the maximum allowed size."""

    code = "MEDIA_TOO_LARGE"


class UnsupportedMediaFormatError(InvalidMediaError):
    """Raised when a media file format or signature is not supported."""

    code = "UNSUPPORTED_MEDIA_FORMAT"


class MediaDurationExceededError(InvalidMediaError):
    """Raised when a media file exceeds the maximum allowed duration."""

    code = "MEDIA_DURATION_EXCEEDED"


class MediaUndecodableError(InvalidMediaError):
    """Raised when media input cannot be decoded or probed by the audio processor."""

    code = "MEDIA_UNDECODABLE"


class AudioProcessingError(IngestionError):
    """Raised when extracting or normalizing audio fails."""

    code = "AUDIO_PROCESSING_ERROR"


class AudioProcessorBusyError(IngestionError):
    """Raised when waiting for an audio processor concurrency slot times out."""

    code = "AUDIO_PROCESSOR_BUSY"


class MediaDownloadError(IngestionError):
    """Raised when downloading remote media or metadata fails."""

    code = "MEDIA_DOWNLOAD_ERROR"


class CaptionUnavailableError(IngestionError):
    """Raised when fetching or parsing remote captions fails."""

    code = "CAPTION_UNAVAILABLE"
