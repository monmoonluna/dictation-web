"""IngestionMediaPreparer: B's media ingestion behind C's `MediaPreparer` port.

Adapter (Ports & Adapters). C's handler asks for `PreparedMedia`; B owns how
media is fetched and normalized (`MediaSourceFactory` picks a source per
`source_type`, `MediaIngestionTemplate.ingest` validates, fetches and runs
FFmpeg to 16 kHz mono). This class only translates between the two:

    Lesson --(kind, path/URL)--> B's factory --> MediaSource
           --> B's ingest() --> processed audio --> PreparedMedia

It depends on B's *shape*, not B's classes: the two Protocols below describe
the methods it calls, and B's real classes match them structurally. So this
file compiles and is tested before B's PRs merge, and B can rename internals
without touching C as long as those two methods keep their shape.

Errors are translated too, so the handler only ever sees MediaPreparationError:
B's MediaUnreadableError, AudioProcessingError, AudioProcessorBusyError,
MediaDownloadError and a plain I/O error (disk, network) -> transient; every
other DomainError of B (bad format, too large, missing, undecodable, duration
exceeded, invalid media / SSRF) -> permanent.
Anything else is left alone and the handler records it as TRANSIENT.

It is also the last gate before B touches the media (issue #49): a local file
must sit in its owner's folder, and a URL must name and resolve to a public
host. The API checks the URL too, but a lesson row can predate that check, and
only here is the name actually resolved.
"""

import asyncio
import logging
import socket
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from app.application.ports.media_preparer import MediaPreparer, PreparedMedia
from app.application.ports.media_storage import MediaStoragePort
from app.domain.entities.lesson import Lesson
from app.domain.exceptions import (
    AudioProcessingError,
    AudioProcessorBusyError,
    DomainError,
    InvalidMediaError,
    MediaDownloadError,
    MediaPreparationError,
    MediaUnreadableError,
)
from app.domain.ports.caption import normalize_caption_language
from app.domain.ports.media_source import (
    MEDIA_EXTENSIONS_BY_MIME_TYPE,
    MediaFile,
    MediaSource,
)
from app.domain.ports.transcriber import TranscriptSegment
from app.domain.services.media_source_guard import (
    fetched_media_path,
    is_public_address,
    owner_media_prefix,
    validate_owned_media_path,
    validate_remote_media_url,
)

logger = logging.getLogger(__name__)

LOCAL_FILE = "local_file"

# Host name -> every address it resolves to.
HostResolver = Callable[[str], Awaitable[list[str]]]


async def _one_chunk(data: bytes) -> AsyncIterator[bytes]:
    """`save_stream` wants a stream; a download already in memory is one chunk."""
    yield data


async def resolve_host(host: str) -> list[str]:
    """Ask the system resolver. A failed lookup is an OSError: transient."""
    infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


class SourceFactory(Protocol):
    """What C uses of B's `MediaSourceFactory`."""

    def create(self, kind: str, *args: Any, **kwargs: Any) -> MediaSource: ...


class ProcessedAudioLike(Protocol):
    buffer: bytes
    format: str  # container name usable as audio/<format> ("wav"), not a codec ("pcm_s16le")
    duration_seconds: float


class IngestedLike(Protocol):
    @property
    def processed_audio(self) -> ProcessedAudioLike: ...

    @property
    def media(self) -> MediaFile:
        """The bytes as they were fetched, before FFmpeg normalized them.

        Declared here because the adapter now keeps them for playback: what it
        reads of B's result is part of the shape it depends on, so a fake that
        omits this is a fake of the wrong thing.
        """
        ...


class Ingestion(Protocol):
    """What C uses of B's `MediaIngestionTemplate`."""

    async def ingest(self, source: MediaSource) -> IngestedLike: ...


class CaptionSegmentLike(Protocol):
    text: str
    start_seconds: float
    end_seconds: float


class CaptionTrackLike(Protocol):
    @property
    def segments(self) -> Sequence[CaptionSegmentLike]: ...

    @property
    def is_auto_generated(self) -> bool: ...


@runtime_checkable
class CaptionableSource(Protocol):
    """Structural protocol for sources that expose `get_captions` (e.g. `YouTubeSource`)."""

    async def get_captions(self, *, language: str = "en") -> CaptionTrackLike | None: ...


class IngestionMediaPreparer(MediaPreparer):
    def __init__(
        self,
        factory: SourceFactory,
        ingestion: Ingestion,
        media_root: Path,
        resolve: HostResolver = resolve_host,
        storage: MediaStoragePort | None = None,
        max_stored_bytes: int | None = None,
    ) -> None:
        self._factory = factory
        self._ingestion = ingestion
        # API and worker must see the same folder (shared volume): agreed with B.
        self._media_root = Path(media_root).resolve()
        self._resolve = resolve
        # Both optional, and both needed together, so a worker wired without
        # them keeps working exactly as before: media from a URL is processed
        # and then not kept, and the lesson simply has no audio to play.
        self._storage = storage
        self._max_stored_bytes = max_stored_bytes

    async def prepare(self, lesson: Lesson) -> PreparedMedia:
        kind = str(lesson.source_type)  # SourceType is a StrEnum
        reference: object = self._local_path(lesson) if kind == LOCAL_FILE else lesson.media_path
        try:
            if kind != LOCAL_FILE:
                await self._refuse_internal_url(lesson.media_path)
            source = self._factory.create(kind, reference)
            ingested = await self._ingestion.ingest(source)
            captions = await self._fetch_captions(source, lesson)
        except MediaPreparationError:
            raise
        except (
            OSError,
            MediaUnreadableError,
            AudioProcessingError,
            AudioProcessorBusyError,
            MediaDownloadError,
        ) as error:
            # Disk, network, FFmpeg timeout/crash/busy, remote download/rate-limit:
            # may work next time. These are DomainErrors, so this branch must come
            # before `except DomainError`.
            logger.warning("media for lesson %s could not be read: %r", lesson.id, error)
            raise MediaPreparationError("The media could not be read") from error
        except DomainError as error:
            # The message reaches the user (job.error, lesson.error_message) and B's
            # can carry server paths ("Media file not found: /srv/..."). Show B's
            # public code instead; the full message goes to the server log.
            logger.warning("media for lesson %s was rejected: %r", lesson.id, error)
            raise MediaPreparationError(
                f"The media was rejected ({error.code})", permanent=True
            ) from error

        if kind != LOCAL_FILE:
            await self._keep_fetched_media(lesson, ingested.media)

        audio = ingested.processed_audio
        fmt = audio.format.lower()
        return PreparedMedia(  # refuses an impossible duration as permanent
            audio=MediaFile(
                buffer=audio.buffer, mime_type=f"audio/{fmt}", filename=f"{lesson.id}.{fmt}"
            ),
            duration_seconds=audio.duration_seconds,
            captions=captions,
        )

    async def _keep_fetched_media(self, lesson: Lesson, media: MediaFile) -> None:
        """Store the bytes downloaded from the URL so the player can play them.

        **Never fails the job.** A lesson whose audio was fetched, converted and
        transcribed has done the work the user asked for; losing the playback
        copy to a full disk must not throw that away. Every failure is logged
        and swallowed, and the lesson ends up exactly where it was before this
        existed: readable, with no audio to play.

        The *downloaded* bytes, not the processed ones: the FFmpeg output is
        16 kHz mono `pcm_s16le`, which at 32 KB/s makes a 15-minute lesson about
        29 MB -- larger than the mp3 it came from, and worse to listen to,
        because it was normalized for a speech model and not for a person.

        The extension comes from the MIME type through the allowlist, so a
        stored file is always one of the four known formats. That is what makes
        `fetched_media_candidates` exhaustive on the read side.
        """
        if self._storage is None or self._max_stored_bytes is None:
            return

        extension = MEDIA_EXTENSIONS_BY_MIME_TYPE.get(media.mime_type)
        if extension is None:
            logger.warning(
                "not keeping media for lesson %s: unexpected mime type %r",
                lesson.id,
                media.mime_type,
            )
            return

        try:
            relative_path = fetched_media_path(lesson.owner_id, lesson.id, extension)
            await self._storage.save_stream(
                relative_path,
                _one_chunk(media.buffer),
                max_size_bytes=self._max_stored_bytes,
            )
        except Exception:
            logger.warning(
                "media for lesson %s was processed but could not be kept for playback",
                lesson.id,
                exc_info=True,
            )

    async def _fetch_captions(
        self,
        source: MediaSource,
        lesson: Lesson,
    ) -> tuple[TranscriptSegment, ...] | None:
        """Fetch optional timed captions from sources that support them (e.g. YouTubeSource).

        Runs after `self._ingestion.ingest(source)` because `PreparedMedia` still
        requires the normalized 16 kHz mono WAV audio and verified `duration_seconds`
        for playback and timestamp validation. Consequently, the YouTube caption path
        skips Whisper STT rather than skipping audio download/normalization.

        Only manual captions (`is_auto_generated=False`) are used by the worker.
        YouTube auto-generated captions lack punctuation and word timestamps, which
        produces unnaturally chopped dictation clips; videos with only auto-generated
        captions therefore fall back to Whisper STT (slower on CPU, but yields proper
        punctuation, sentence boundaries, and word timings).

        Uses `normalize_caption_language` (shared with `CaptionAdapter`) to pre-check
        `lesson.language`: blank or non-BCP-47 values skip captions and fall back to
        Whisper STT instead of failing the job permanently (whereas calling
        `CaptionAdapter` directly raises `InvalidMediaError`). Any `InvalidMediaError`
        raised inside `source.get_captions` is therefore a URL/SSRF rejection (e.g.
        `SafeEgressProxy`) and propagates as a permanent preparation failure.
        """
        if not isinstance(source, CaptionableSource):
            return None
        normalized_lang = normalize_caption_language(lesson.language)
        if normalized_lang is None:
            if (lesson.language or "").strip():
                logger.warning(
                    "captions for lesson %s skipped for unsupported caption language %r; "
                    "falling back to STT",
                    lesson.id,
                    lesson.language,
                )
            return None
        try:
            track = await source.get_captions(language=normalized_lang)
        except InvalidMediaError:
            raise
        except Exception as error:  # noqa: BLE001  caption fetch is best-effort; STT is the fallback
            logger.warning(
                "captions for lesson %s could not be fetched (%r); falling back to STT",
                lesson.id,
                error,
            )
            return None
        if track is None or not track.segments:
            return None
        if track.is_auto_generated:
            logger.info(
                "skipping auto-generated captions for lesson %s; falling back to STT",
                lesson.id,
            )
            return None
        return tuple(
            TranscriptSegment(
                text=segment.text,
                start_seconds=segment.start_seconds,
                end_seconds=segment.end_seconds,
            )
            for segment in track.segments
        )

    def _local_path(self, lesson: Lesson) -> Path:
        """Resolve the owner's file inside the media root, rejecting stale paths and symlinks."""
        try:
            owned_path = validate_owned_media_path(lesson.owner_id, lesson.media_path)
        except InvalidMediaError as error:
            raise MediaPreparationError("The media path is not allowed", permanent=True) from error
        owner_root = self._media_root / owner_media_prefix(lesson.owner_id)
        path = (self._media_root / owned_path).resolve()
        if (
            not owner_root.is_relative_to(self._media_root)
            or not path.is_relative_to(owner_root)
            or path == owner_root
        ):
            # The message reaches job.error and lesson.error_message: keep the path
            # (possibly an absolute server path) in the server log only.
            logger.warning(
                "refused media path outside the owner's folder (lesson %s): %r",
                lesson.id,
                lesson.media_path,
            )
            raise MediaPreparationError("The media path is not allowed", permanent=True)
        return path

    async def _refuse_internal_url(self, url: str) -> None:
        """Refuse a URL that names or resolves to an address inside our network.

        B's downloader still has to repeat the address check on the connection
        it opens and after each redirect: a name can resolve differently a
        moment later, and only the downloader sees where a redirect leads.
        """
        host = validate_remote_media_url(url)  # InvalidMediaError -> permanent, below
        addresses = await self._resolve(host)
        if not addresses or not all(is_public_address(address) for address in addresses):
            logger.warning("refused media URL resolving to a non-public address: %r", url)
            raise MediaPreparationError("The media URL is not allowed", permanent=True)
