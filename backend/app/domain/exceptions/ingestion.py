"""Domain exceptions for media ingestion."""


class IngestionError(Exception):
    """Base exception for media ingestion failures."""


class UnsupportedSourceError(IngestionError):
    """Raised when no media source is registered for the requested kind."""


class InvalidMediaError(IngestionError):
    """Raised when a media input fails validation."""


class MediaTooLargeError(InvalidMediaError):
    """Raised when a media file exceeds the maximum allowed size."""


class UnsupportedMediaFormatError(InvalidMediaError):
    """Raised when a media file format or signature is not supported."""


class MediaDurationExceededError(InvalidMediaError):
    """Raised when a media file exceeds the maximum allowed duration."""


class AudioProcessingError(IngestionError):
    """Raised when extracting or normalizing audio fails."""


class MediaDownloadError(IngestionError):
    """Raised when downloading remote media or metadata fails."""


class CaptionUnavailableError(IngestionError):
    """Raised when fetching or parsing remote captions fails."""


