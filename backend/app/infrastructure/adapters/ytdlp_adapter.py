"""yt-dlp adapter implementing DownloaderPort."""

from __future__ import annotations

import asyncio
import json
import logging
import math
from collections.abc import Callable
from pathlib import Path

from app.domain.exceptions import InvalidMediaError, MediaDownloadError, MediaTooLargeError
from app.domain.ports.downloader import DownloaderPort
from app.domain.ports.media_source import MediaFile, MediaMetadata
from app.domain.services.media_source_guard import validate_remote_media_url
from app.infrastructure.adapters._ytdlp_runner import (
    DEFAULT_ALLOWED_EXTRACTORS,
    DEFAULT_REAP_TIMEOUT_SECONDS,
    DEFAULT_YTDLP_MAX_CONCURRENCY,
    DEFAULT_YTDLP_QUEUE_TIMEOUT_SECONDS,
    YtDlpSubprocessRunner,
    create_temp_dir,
    remove_temp_dir,
    run_temp_io,
)

logger = logging.getLogger(__name__)

DEFAULT_YTDLP_TIMEOUT_SECONDS: float = 180.0
DEFAULT_ESTIMATED_BITRATE_BYTES_PER_SEC: int = 16_000  # ~128 kbps audio fallback
DEFAULT_MAX_RETRIES: int = 2
DEFAULT_BASE_BACKOFF_SECONDS: float = 1.0
DEFAULT_MAX_BACKOFF_SECONDS: float = 10.0

_AUDIO_FORMAT_SELECTOR = "bestaudio[protocol^=http]/bestaudio/best"
_LIVE_BLOCK_MATCH_FILTER = "!is_live & !is_upcoming"
_DISALLOWED_LIVE_STATUSES: frozenset[str] = frozenset({"is_live", "is_upcoming", "post_live"})
_PLAYLIST_TYPES: frozenset[str] = frozenset({"playlist", "multi_video"})
_MAX_FILESIZE_MARKERS: tuple[str, ...] = (
    "file is larger than max-filesize",
    "larger than max-filesize",
)
_TEMPORARY_SUFFIXES: frozenset[str] = frozenset({".part", ".ytdl", ".temp"})

_EXT_TO_MIME: dict[str, str] = {
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "wav": "audio/wav",
    "mp4": "video/mp4",
}


def _parse_optional_non_negative_float(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        parsed = float(value)
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped or stripped.upper() == "N/A":
            return None
        try:
            parsed = float(stripped)
        except ValueError:
            return None
    else:
        return None
    if not math.isfinite(parsed) or parsed < 0:
        return None
    return parsed


def _parse_optional_positive_int(value: object) -> int | None:
    parsed = _parse_optional_non_negative_float(value)
    if parsed is None or parsed <= 0:
        return None
    return int(parsed)


def _contains_max_filesize_abort(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in _MAX_FILESIZE_MARKERS)


class YtDlpAdapter(DownloaderPort):
    """Adapter around the `yt-dlp` CLI tool for probing and downloading audio."""

    def __init__(
        self,
        ytdlp_bin: str = "yt-dlp",
        *,
        audio_format: str = "mp3",
        max_size_bytes: int | None = None,
        timeout_seconds: float | None = DEFAULT_YTDLP_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        base_backoff_seconds: float = DEFAULT_BASE_BACKOFF_SECONDS,
        max_backoff_seconds: float = DEFAULT_MAX_BACKOFF_SECONDS,
        allowed_extractors: tuple[str, ...] = DEFAULT_ALLOWED_EXTRACTORS,
        semaphore: asyncio.Semaphore | None = None,
        semaphore_factory: Callable[[], asyncio.Semaphore] | None = None,
        max_concurrency: int = DEFAULT_YTDLP_MAX_CONCURRENCY,
        queue_timeout_seconds: float | None = DEFAULT_YTDLP_QUEUE_TIMEOUT_SECONDS,
        reap_timeout_seconds: float = DEFAULT_REAP_TIMEOUT_SECONDS,
    ) -> None:
        if max_size_bytes is not None and max_size_bytes <= 0:
            raise ValueError("max_size_bytes must be a positive integer when provided")
        normalized_fmt = audio_format.strip().lower().lstrip(".")
        if normalized_fmt not in _EXT_TO_MIME:
            raise ValueError(f"Unsupported target audio_format '{audio_format}'")
        self._ytdlp_bin = ytdlp_bin
        self._audio_format = normalized_fmt
        self._max_size_bytes = max_size_bytes
        self._runner = YtDlpSubprocessRunner(
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            base_backoff_seconds=base_backoff_seconds,
            max_backoff_seconds=max_backoff_seconds,
            error_cls=MediaDownloadError,
            unavailable_message="Media downloader is unavailable",
            timeout_message="Media download timed out",
            failed_message="Media download failed",
            rate_limit_message=(
                "Remote media source is rate-limiting requests; please try again later"
            ),
            permanent_error_cls=InvalidMediaError,
            permanent_message="Remote media is unavailable",
            allowed_extractors=allowed_extractors,
            semaphore=semaphore,
            semaphore_factory=semaphore_factory,
            max_concurrency=max_concurrency,
            queue_timeout_seconds=queue_timeout_seconds,
            reap_timeout_seconds=reap_timeout_seconds,
        )

    async def fetch_metadata(self, url: str) -> MediaMetadata:
        """Probe remote video metadata via `yt-dlp --dump-single-json`."""
        stdout, _ = await self._runner.run(
            self._ytdlp_bin,
            "--no-playlist",
            "--skip-download",
            "--dump-single-json",
            "--no-warnings",
            "-f",
            _AUDIO_FORMAT_SELECTOR,
            url=url,
        )
        try:
            info = json.loads(stdout.decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            logger.error("Invalid JSON metadata returned by yt-dlp")
            raise MediaDownloadError("Unable to parse remote media metadata") from exc

        if not isinstance(info, dict):
            logger.error("Unexpected non-object JSON metadata returned by yt-dlp")
            raise MediaDownloadError("Unable to parse remote media metadata")

        if info.get("_type") in _PLAYLIST_TYPES:
            raise InvalidMediaError("Playlists are not supported")

        if info.get("is_live") is True or info.get("live_status") in _DISALLOWED_LIVE_STATUSES:
            raise InvalidMediaError("Live streams are not supported")

        duration = _parse_optional_non_negative_float(info.get("duration")) or 0.0
        size_bytes = (
            _parse_optional_positive_int(info.get("filesize"))
            or _parse_optional_positive_int(info.get("filesize_approx"))
            or max(int(duration * DEFAULT_ESTIMATED_BITRATE_BYTES_PER_SEC), 1)
        )
        raw_ext = str(info.get("ext") or self._audio_format).strip().lower()
        fmt = raw_ext if raw_ext in _EXT_TO_MIME else self._audio_format

        return MediaMetadata(
            duration_seconds=duration,
            size_bytes=size_bytes,
            format=fmt,
        )

    def _select_downloaded_audio(self, tmp_root: Path) -> Path | None:
        expected = tmp_root / f"audio.{self._audio_format}"
        if expected.is_file():
            return expected
        candidates = sorted(
            path
            for path in tmp_root.glob("audio.*")
            if path.is_file() and path.suffix.lower() not in _TEMPORARY_SUFFIXES
        )
        return candidates[0] if candidates else None

    async def download_audio(self, url: str) -> MediaFile:
        """Download and extract audio from the remote URL."""
        validate_remote_media_url(url)

        def _check_max_filesize_failure(
            _returncode: int, stdout_text: str, stderr_text: str
        ) -> None:
            if self._max_size_bytes is not None and (
                _contains_max_filesize_abort(stderr_text)
                or _contains_max_filesize_abort(stdout_text)
            ):
                raise MediaTooLargeError(
                    f"Downloaded media exceeds limit ({self._max_size_bytes} bytes)"
                )

        tmp_root: Path | None = None
        try:
            try:
                tmp_root = await create_temp_dir("ytdlp-")
            except OSError as exc:
                logger.error("Failed to create temporary directory for download: %s", exc)
                raise MediaDownloadError("Media download failed") from exc

            output_template = str(tmp_root / "audio.%(ext)s")
            cmd = [
                self._ytdlp_bin,
                "--no-playlist",
                "--no-warnings",
                "-f",
                _AUDIO_FORMAT_SELECTOR,
                "--match-filter",
                _LIVE_BLOCK_MATCH_FILTER,
                "--extract-audio",
                "--audio-format",
                self._audio_format,
                "-o",
                output_template,
            ]
            if self._max_size_bytes is not None:
                cmd.extend(["--max-filesize", str(self._max_size_bytes)])

            stdout, stderr = await self._runner.run(
                *cmd,
                url=url,
                on_failure=_check_max_filesize_failure,
            )

            audio_path = await run_temp_io(tmp_root, self._select_downloaded_audio, tmp_root)
            if audio_path is None:
                combined_output = (
                    stdout.decode("utf-8", errors="replace")
                    + "\n"
                    + stderr.decode("utf-8", errors="replace")
                )
                if self._max_size_bytes is not None and _contains_max_filesize_abort(
                    combined_output
                ):
                    raise MediaTooLargeError(
                        f"Downloaded media exceeds limit ({self._max_size_bytes} bytes)"
                    )
                if "does not pass filter" in combined_output.lower():
                    raise InvalidMediaError("Live streams are not supported")
                logger.error("yt-dlp completed without producing an audio file")
                raise MediaDownloadError("Media download failed")

            file_size = await run_temp_io(tmp_root, lambda p: p.stat().st_size, audio_path)
            if self._max_size_bytes is not None and file_size > self._max_size_bytes:
                raise MediaTooLargeError(
                    f"Downloaded media size ({file_size} bytes) exceeds limit "
                    f"({self._max_size_bytes} bytes)"
                )

            data = await run_temp_io(tmp_root, audio_path.read_bytes)
            ext = audio_path.suffix.lstrip(".").lower() or self._audio_format
            mime_type = _EXT_TO_MIME.get(ext, "audio/mpeg")
            filename = audio_path.name
        finally:
            if tmp_root is not None:
                await remove_temp_dir(tmp_root)

        return MediaFile(
            buffer=data,
            mime_type=mime_type,
            filename=filename,
        )
