"""Port for fetching media (uploaded file, URL, podcast feed, ...)."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from app.domain.services.media_hash import compute_media_sha256

ALLOWED_MEDIA_MIME_TYPES: Mapping[str, str] = MappingProxyType(
    {
        "mp3": "audio/mpeg",
        "wav": "audio/wav",
        "mp4": "video/mp4",
        "m4a": "audio/mp4",
    }
)
ALLOWED_MEDIA_FORMATS: frozenset[str] = frozenset(ALLOWED_MEDIA_MIME_TYPES)

# The inverse, built from the forward map so the two cannot drift apart. Used
# when media arrives as bytes + a MIME type (a remote download) and has to be
# written under a file name: deriving the extension this way is what keeps every
# stored file inside the four formats above, which in turn is what lets a reader
# find a stored file by trying those four and nothing else.
MEDIA_EXTENSIONS_BY_MIME_TYPE: Mapping[str, str] = MappingProxyType(
    {mime_type: extension for extension, mime_type in ALLOWED_MEDIA_MIME_TYPES.items()}
)


@dataclass(frozen=True)
class MediaFile:
    buffer: bytes
    mime_type: str
    filename: str


@dataclass(frozen=True)
class MediaMetadata:
    duration_seconds: float
    size_bytes: int
    format: str


class MediaSource(ABC):
    """One implementation per media origin, all behind the same contract."""

    @abstractmethod
    async def get_media(self) -> MediaFile:
        """Download or read the media bytes."""

    @abstractmethod
    async def get_metadata(self) -> MediaMetadata:
        """Return duration, size and container format without full download."""

    async def compute_hash(self) -> str:
        """Return the SHA-256 hex digest of this source's media bytes.

        Concrete, not abstract: every source can answer it from `get_media`,
        so adding it to the port costs no adapter a method it cannot write.
        It lives here because de-duplication ("have we processed this media
        before?") is a question about a *source*, and callers were having to
        know which adapter happened to offer the method -- `LocalFileSource`
        did, `YouTubeSource` and `PodcastSource` did not.

        The default downloads. Override it when the source can hash without
        holding the whole file in memory: `LocalFileSource` streams the file in
        chunks instead. Either way the digest comes from the one domain
        function, so a hash taken here and a hash taken during ingestion are
        the same string for the same bytes.
        """
        media = await self.get_media()
        return compute_media_sha256(media.buffer)
