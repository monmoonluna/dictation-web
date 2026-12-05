"""Podcast media source supporting RSS/Atom feeds and direct podcast audio URLs."""

from __future__ import annotations

import asyncio
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from urllib.parse import unquote, urljoin, urlsplit

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as DefusedET

from app.domain.exceptions import (
    InvalidMediaError,
    MediaDownloadError,
    MediaTooLargeError,
    UnsupportedMediaFormatError,
)
from app.domain.ports.media_source import (
    ALLOWED_MEDIA_FORMATS,
    ALLOWED_MEDIA_MIME_TYPES,
    MediaFile,
    MediaMetadata,
    MediaSource,
)
from app.domain.services.media_validation import (
    HEADER_READ_BYTES,
    has_valid_magic_bytes,
    validate_media_filename,
    validate_media_magic_bytes,
)
from app.infrastructure.adapters._safe_http import (
    DEFAULT_HTTP_IO_TIMEOUT_SECONDS,
    DEFAULT_HTTP_TIMEOUT_SECONDS,
    DEFAULT_MAX_REDIRECTS,
    SafeHttpFetcher,
    validate_egress_url,
)

DEFAULT_MAX_RSS_BYTES: int = 2 * 1024 * 1024  # 2 MiB
DEFAULT_ESTIMATED_BITRATE_BYTES_PER_SEC: int = 16_000  # ~128 kbps audio fallback
_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9._-]+")
_STRICT_ASCII_DECIMAL_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?$")
_MAX_STEM_LENGTH: int = 100
_MAX_LENGTH_DIGITS: int = 20
_MAX_DURATION_TEXT_LENGTH: int = 32
_XML_SNIFF_BYTES: int = 512

_XML_CONTENT_TYPES: frozenset[str] = frozenset(
    {
        "application/rss+xml",
        "application/xml",
        "text/xml",
        "application/atom+xml",
    }
)
_AMBIGUOUS_PROBE_CONTENT_TYPES: frozenset[str] = frozenset(
    {
        "",
        "application/octet-stream",
        "binary/octet-stream",
        "text/plain",
    }
)

_MIME_TO_FORMAT: dict[str, str] = {
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/mp4": "m4a",
    "audio/x-m4a": "m4a",
    "audio/m4a": "m4a",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
    "audio/vnd.wave": "wav",
    "video/mp4": "mp4",
}

_GENERIC_MIME_TYPES: frozenset[str] = frozenset(
    {
        "",
        "application/octet-stream",
        "binary/octet-stream",
    }
)


@dataclass(frozen=True)
class PodcastEpisode:
    """Normalized metadata for one podcast episode extracted from an RSS/Atom feed."""

    audio_url: str
    format: str
    mime_type: str
    filename: str
    size_bytes: int | None
    duration_seconds: float
    title: str | None = None


def validate_podcast_url(url: str) -> str:
    """Validate a podcast feed or audio URL against Issue #49 egress policy."""
    return validate_egress_url(url)


def _local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1].lower()
    return tag.lower()


def _normalize_mime(raw: str | None) -> str:
    if not raw:
        return ""
    return raw.split(";", 1)[0].strip().lower()


def _extension_from_url(url: str) -> str | None:
    path = urlsplit(url).path
    if not path or path.endswith("/"):
        return None
    segment = unquote(path.rsplit("/", 1)[-1])
    if "." not in segment:
        return None
    ext = segment.rsplit(".", 1)[-1].strip().lower()
    return ext if ext in ALLOWED_MEDIA_FORMATS else None


def resolve_audio_format(mime_type: str | None, url: str) -> str | None:
    """Map an HTTP/enclosure MIME type (or URL extension when generic) to an allowed format."""
    normalized = _normalize_mime(mime_type)
    if normalized in _MIME_TO_FORMAT:
        return _MIME_TO_FORMAT[normalized]
    if normalized in _GENERIC_MIME_TYPES:
        return _extension_from_url(url)
    return None


def derive_safe_media_filename(audio_url: str, fmt: str) -> str:
    """Derive a safe, validated filename ending with `.{fmt}` from an untrusted URL."""
    normalized_fmt = fmt.strip().lower().lstrip(".")
    path = urlsplit(audio_url).path
    raw_segment = unquote(path.rsplit("/", 1)[-1]) if path and not path.endswith("/") else ""
    # Strip any directory traversal remnants after percent-decoding.
    if "/" in raw_segment or "\\" in raw_segment:
        raw_segment = raw_segment.replace("\\", "/").rsplit("/", 1)[-1]
    stem = raw_segment.rsplit(".", 1)[0] if "." in raw_segment else raw_segment
    cleaned_stem = _SAFE_STEM_RE.sub("_", stem).strip("._-")
    if not cleaned_stem or cleaned_stem in {".", ".."}:
        cleaned_stem = "podcast"
    cleaned_stem = cleaned_stem[:_MAX_STEM_LENGTH]
    filename = f"{cleaned_stem}.{normalized_fmt}"
    return validate_media_filename(filename)


def parse_itunes_duration(raw: str | None) -> float:
    """Parse `<itunes:duration>` (`SS`, `MM:SS`, or `HH:MM:SS`); reject NaN/inf/negative."""
    if raw is None:
        return 0.0
    stripped = raw.strip()
    if not stripped:
        return 0.0
    if len(stripped) > _MAX_DURATION_TEXT_LENGTH:
        raise InvalidMediaError("Invalid podcast duration")

    if ":" not in stripped:
        if not _STRICT_ASCII_DECIMAL_RE.fullmatch(stripped):
            raise InvalidMediaError("Invalid podcast duration")
        try:
            seconds = float(stripped)
        except ValueError as exc:
            raise InvalidMediaError("Invalid podcast duration") from exc
        if not math.isfinite(seconds) or seconds < 0:
            raise InvalidMediaError("Invalid podcast duration")
        return seconds

    parts = stripped.split(":")
    if len(parts) not in {2, 3} or any(not part for part in parts):
        raise InvalidMediaError("Invalid podcast duration")

    for integer_part in parts[:-1]:
        if not (integer_part.isascii() and integer_part.isdigit()):
            raise InvalidMediaError("Invalid podcast duration")

    sec_part = parts[-1]
    if not _STRICT_ASCII_DECIMAL_RE.fullmatch(sec_part):
        raise InvalidMediaError("Invalid podcast duration")
    try:
        secs = float(sec_part)
    except ValueError as exc:
        raise InvalidMediaError("Invalid podcast duration") from exc
    if not math.isfinite(secs) or secs < 0 or secs >= 60.0:
        raise InvalidMediaError("Invalid podcast duration")

    try:
        if len(parts) == 2:
            minutes = int(parts[0])
            total = minutes * 60.0 + secs
        else:
            hours = int(parts[0])
            minutes = int(parts[1])
            if minutes >= 60:
                raise InvalidMediaError("Invalid podcast duration")
            total = hours * 3600.0 + minutes * 60.0 + secs
    except (ValueError, OverflowError) as exc:
        raise InvalidMediaError("Invalid podcast duration") from exc

    if not math.isfinite(total) or total < 0:
        raise InvalidMediaError("Invalid podcast duration")
    return total


def _parse_optional_positive_length(raw: str | None) -> int | None:
    if raw is None:
        return None
    stripped = raw.strip()
    if not stripped or len(stripped) > _MAX_LENGTH_DIGITS:
        return None
    if not (stripped.isascii() and stripped.isdigit()):
        return None
    try:
        value = int(stripped)
    except ValueError:
        return None
    return value if value > 0 else None


def _extract_item_text(item: ET.Element, *tag_names: str) -> str | None:
    wanted = set(tag_names)
    for child in item:
        if _local_tag(child.tag) in wanted and child.text is not None:
            stripped = child.text.strip()
            if stripped:
                return stripped
    return None


def _iter_item_enclosures(item: ET.Element) -> list[tuple[str, str | None, str | None]]:
    """Return `(raw_url, mime_type, raw_length)` tuples for an RSS item or Atom entry."""
    found: list[tuple[str, str | None, str | None]] = []
    for child in item:
        tag = _local_tag(child.tag)
        if tag == "enclosure":
            raw_url = (child.attrib.get("url") or "").strip()
            if raw_url:
                found.append((raw_url, child.attrib.get("type"), child.attrib.get("length")))
        elif tag == "link" and (child.attrib.get("rel") or "").strip().lower() == "enclosure":
            raw_url = (child.attrib.get("href") or "").strip()
            if raw_url:
                found.append((raw_url, child.attrib.get("type"), child.attrib.get("length")))
    return found


def parse_podcast_rss_episode(
    rss_xml: bytes | str,
    *,
    episode_index: int = 0,
    base_url: str | None = None,
    max_rss_bytes: int = DEFAULT_MAX_RSS_BYTES,
) -> PodcastEpisode:
    """Safely parse an RSS 2.0 or Atom podcast feed and extract the selected audio episode."""
    if episode_index < 0:
        raise ValueError("episode_index cannot be negative")
    if max_rss_bytes <= 0:
        raise ValueError("max_rss_bytes must be a positive integer")

    if isinstance(rss_xml, str):
        try:
            raw_bytes = rss_xml.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise InvalidMediaError("Invalid or unsafe podcast RSS feed") from exc
    else:
        raw_bytes = rss_xml
    if len(raw_bytes) > max_rss_bytes:
        raise MediaTooLargeError(
            f"Podcast RSS feed size ({len(raw_bytes)} bytes) exceeds limit ({max_rss_bytes} bytes)"
        )
    if not raw_bytes.strip():
        raise InvalidMediaError("Podcast RSS feed cannot be empty")

    try:
        root = DefusedET.fromstring(
            raw_bytes,
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
    except (DefusedXmlException, ET.ParseError, LookupError, ValueError) as exc:
        raise InvalidMediaError("Invalid or unsafe podcast RSS feed") from exc

    root_tag = _local_tag(root.tag)
    items: list[ET.Element] = []
    if root_tag == "rss":
        for child in root:
            if _local_tag(child.tag) == "channel":
                items.extend(elem for elem in child if _local_tag(elem.tag) == "item")
    elif root_tag == "feed":
        items.extend(elem for elem in root if _local_tag(elem.tag) == "entry")
    else:
        raise InvalidMediaError("Podcast feed must be an RSS or Atom document")

    episodes: list[PodcastEpisode] = []
    saw_unsupported_media = False

    for item in items:
        enclosures = _iter_item_enclosures(item)
        if not enclosures:
            continue
        title = _extract_item_text(item, "title")
        raw_duration = _extract_item_text(item, "duration")

        for raw_url, raw_mime, raw_length in enclosures:
            normalized_mime = _normalize_mime(raw_mime)
            if normalized_mime.startswith("image/"):
                continue

            resolved_url = urljoin(base_url, raw_url) if base_url else raw_url
            fmt = resolve_audio_format(raw_mime, resolved_url)
            if fmt is None:
                saw_unsupported_media = True
                continue

            validated_url = validate_podcast_url(resolved_url)
            duration = parse_itunes_duration(raw_duration)
            episodes.append(
                PodcastEpisode(
                    audio_url=validated_url,
                    format=fmt,
                    mime_type=ALLOWED_MEDIA_MIME_TYPES[fmt],
                    filename=derive_safe_media_filename(validated_url, fmt),
                    size_bytes=_parse_optional_positive_length(raw_length),
                    duration_seconds=duration,
                    title=title,
                )
            )
            if len(episodes) > episode_index:
                return episodes[episode_index]
            break

    if not episodes:
        if saw_unsupported_media:
            allowed = ", ".join(sorted(ALLOWED_MEDIA_FORMATS))
            raise UnsupportedMediaFormatError(
                f"Podcast feed contains no supported audio enclosures. Allowed formats: {allowed}"
            )
        raise InvalidMediaError("Podcast RSS feed does not contain a valid audio enclosure")

    raise InvalidMediaError("Requested podcast episode index is out of range")


def _is_xml_content_type(content_type: str) -> bool:
    normalized = _normalize_mime(content_type)
    return normalized in _XML_CONTENT_TYPES or normalized.endswith("+xml")


def _looks_like_xml(head_bytes: bytes) -> bool:
    cleaned = head_bytes.removeprefix(b"\xef\xbb\xbf").lstrip()
    # Skip leading XML comments (common in CMS-generated RSS feeds) before sniffing tag.
    for _ in range(4):
        if cleaned.startswith(b"<!--"):
            end_idx = cleaned.find(b"-->")
            if end_idx == -1:
                return True
            cleaned = cleaned[end_idx + 3 :].lstrip()
        else:
            break
    return cleaned.lower().startswith((b"<?xml", b"<rss", b"<feed", b"<!doctype"))


def _sniff_audio_format(head_bytes: bytes, url: str) -> str | None:
    ext = _extension_from_url(url)
    if ext is not None and has_valid_magic_bytes(ext, head_bytes):
        return ext
    for candidate in ("mp3", "wav", "m4a", "mp4"):
        if has_valid_magic_bytes(candidate, head_bytes):
            return candidate
    return None


@dataclass(frozen=True)
class _ResolvedTarget:
    audio_url: str
    format: str
    mime_type: str
    filename: str
    metadata: MediaMetadata


class PodcastSource(MediaSource):
    """MediaSource adapter for podcast RSS/Atom feeds and direct podcast audio URLs."""

    def __init__(
        self,
        url: str,
        *,
        max_size_bytes: int,
        episode_index: int = 0,
        timeout_seconds: float = DEFAULT_HTTP_TIMEOUT_SECONDS,
        io_timeout_seconds: float = DEFAULT_HTTP_IO_TIMEOUT_SECONDS,
        max_rss_bytes: int = DEFAULT_MAX_RSS_BYTES,
        max_redirects: int = DEFAULT_MAX_REDIRECTS,
        fetcher: SafeHttpFetcher | None = None,
    ) -> None:
        if max_size_bytes <= 0:
            raise ValueError("max_size_bytes must be a positive integer")
        if episode_index < 0:
            raise ValueError("episode_index cannot be negative")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be a positive finite number")
        if not math.isfinite(io_timeout_seconds) or io_timeout_seconds <= 0:
            raise ValueError("io_timeout_seconds must be a positive finite number")
        if max_rss_bytes <= 0:
            raise ValueError("max_rss_bytes must be a positive integer")
        if max_redirects < 0:
            raise ValueError("max_redirects cannot be negative")

        self._url = validate_podcast_url(url)
        self._max_size_bytes = max_size_bytes
        self._episode_index = episode_index
        self._timeout_seconds = float(timeout_seconds)
        self._effective_max_rss_bytes = min(max_rss_bytes, max_size_bytes)
        self._fetcher = fetcher or SafeHttpFetcher(
            timeout_seconds=timeout_seconds,
            io_timeout_seconds=io_timeout_seconds,
            max_redirects=max_redirects,
        )
        self._resolved: _ResolvedTarget | None = None
        self._resolve_lock: asyncio.Lock | None = None

    @property
    def url(self) -> str:
        return self._url

    @property
    def max_size_bytes(self) -> int:
        return self._max_size_bytes

    def _get_lock(self) -> asyncio.Lock:
        if self._resolve_lock is None:
            self._resolve_lock = asyncio.Lock()
        return self._resolve_lock

    def _build_direct_target(
        self,
        audio_url: str,
        fmt: str,
        content_length: int | None,
    ) -> _ResolvedTarget:
        if content_length is not None and content_length > self._max_size_bytes:
            raise MediaTooLargeError(
                f"Media size ({content_length} bytes) exceeds limit ({self._max_size_bytes} bytes)"
            )
        size_bytes = content_length if (content_length is not None and content_length > 0) else 1
        return _ResolvedTarget(
            audio_url=audio_url,
            format=fmt,
            mime_type=ALLOWED_MEDIA_MIME_TYPES[fmt],
            filename=derive_safe_media_filename(audio_url, fmt),
            metadata=MediaMetadata(
                duration_seconds=0.0,
                size_bytes=size_bytes,
                format=fmt,
            ),
        )

    async def _resolve_from_rss(self, rss_bytes: bytes, *, base_url: str) -> _ResolvedTarget:
        episode = await asyncio.to_thread(
            parse_podcast_rss_episode,
            rss_bytes,
            episode_index=self._episode_index,
            base_url=base_url,
            max_rss_bytes=self._effective_max_rss_bytes,
        )
        if not math.isfinite(episode.duration_seconds) or episode.duration_seconds < 0:
            raise InvalidMediaError("Invalid podcast duration")

        size_bytes: int
        if episode.size_bytes is not None:
            if episode.size_bytes > self._max_size_bytes:
                raise MediaTooLargeError(
                    f"Media size ({episode.size_bytes} bytes) exceeds limit "
                    f"({self._max_size_bytes} bytes)"
                )
            size_bytes = episode.size_bytes
        else:
            enclosure_head = await self._fetcher.head(episode.audio_url)
            if (
                enclosure_head.status_code == 200
                and enclosure_head.content_length is not None
                and enclosure_head.content_length > 0
            ):
                if enclosure_head.content_length > self._max_size_bytes:
                    raise MediaTooLargeError(
                        f"Media size ({enclosure_head.content_length} bytes) exceeds limit "
                        f"({self._max_size_bytes} bytes)"
                    )
                size_bytes = enclosure_head.content_length
            else:
                raw_estimate = episode.duration_seconds * DEFAULT_ESTIMATED_BITRATE_BYTES_PER_SEC
                if not math.isfinite(raw_estimate) or raw_estimate >= self._max_size_bytes:
                    size_bytes = self._max_size_bytes
                else:
                    size_bytes = max(int(raw_estimate), 1)

        return _ResolvedTarget(
            audio_url=episode.audio_url,
            format=episode.format,
            mime_type=episode.mime_type,
            filename=episode.filename,
            metadata=MediaMetadata(
                duration_seconds=episode.duration_seconds,
                size_bytes=size_bytes,
                format=episode.format,
            ),
        )

    async def _resolve(self) -> _ResolvedTarget:
        async with self._get_lock():
            if self._resolved is not None:
                return self._resolved
            try:
                async with asyncio.timeout(self._timeout_seconds):
                    return await self._resolve_uncached()
            except TimeoutError as exc:
                raise MediaDownloadError("Remote podcast metadata request timed out") from exc

    async def _resolve_uncached(self) -> _ResolvedTarget:
        head = await self._fetcher.head(self._url)
        if head.status_code == 200:
            if _is_xml_content_type(head.content_type):
                rss_resp = await self._fetcher.get_bytes(
                    head.url,
                    max_bytes=self._effective_max_rss_bytes,
                    accept_encoding="gzip, deflate, identity",
                )
                self._resolved = await self._resolve_from_rss(
                    rss_resp.body,
                    base_url=rss_resp.url,
                )
                return self._resolved

            direct_fmt = resolve_audio_format(head.content_type, head.url)
            if direct_fmt is not None:
                self._resolved = self._build_direct_target(
                    head.url,
                    direct_fmt,
                    head.content_length,
                )
                return self._resolved

            if head.content_type not in _AMBIGUOUS_PROBE_CONTENT_TYPES:
                allowed = ", ".join(sorted(ALLOWED_MEDIA_FORMATS))
                raise UnsupportedMediaFormatError(
                    f"Unsupported podcast media content type. Allowed formats: {allowed}"
                )

        probe = await self._fetcher.probe_get(
            self._url,
            max_bytes=self._effective_max_rss_bytes,
            sniff_bytes=_XML_SNIFF_BYTES,
            should_read_full=lambda ctype, head_bytes: (
                _is_xml_content_type(ctype) or _looks_like_xml(head_bytes)
            ),
            accept_encoding="gzip, deflate, identity",
        )
        if _is_xml_content_type(probe.content_type) or _looks_like_xml(
            probe.body[:_XML_SNIFF_BYTES]
        ):
            self._resolved = await self._resolve_from_rss(
                probe.body,
                base_url=probe.url,
            )
            return self._resolved

        direct_fmt = resolve_audio_format(probe.content_type, probe.url) or _sniff_audio_format(
            probe.body[:HEADER_READ_BYTES], probe.url
        )
        if direct_fmt is None:
            allowed = ", ".join(sorted(ALLOWED_MEDIA_FORMATS))
            raise UnsupportedMediaFormatError(
                f"Unsupported podcast media format. Allowed formats: {allowed}"
            )
        if not probe.body:
            raise InvalidMediaError("Media file cannot be empty")
        validate_media_magic_bytes(direct_fmt, probe.body[:HEADER_READ_BYTES])

        self._resolved = self._build_direct_target(
            probe.url,
            direct_fmt,
            probe.content_length,
        )
        return self._resolved

    async def get_metadata(self) -> MediaMetadata:
        """Return podcast episode duration, size, and container format without full download."""
        target = await self._resolve()
        return target.metadata

    async def get_media(self) -> MediaFile:
        """Download and verify podcast audio bytes once with strict size and magic-byte checks."""
        target = await self._resolve()
        result = await self._fetcher.get_bytes(
            target.audio_url,
            max_bytes=self._max_size_bytes,
            accept_encoding="identity",
        )
        if not result.body:
            raise InvalidMediaError("Media file cannot be empty")
        validate_media_magic_bytes(target.format, result.body[:HEADER_READ_BYTES])
        return MediaFile(
            buffer=result.body,
            mime_type=target.mime_type,
            filename=target.filename,
        )
