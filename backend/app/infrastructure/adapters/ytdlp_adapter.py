"""yt-dlp adapter implementing DownloaderPort."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import tempfile
from pathlib import Path

from app.domain.exceptions import InvalidMediaError, MediaDownloadError, MediaTooLargeError
from app.domain.ports.downloader import DownloaderPort
from app.domain.ports.media_source import MediaFile, MediaMetadata
from app.domain.services.media_source_guard import validate_remote_media_url
from app.infrastructure.adapters.ssrf_guard import SafeEgressProxy, sanitized_subprocess_env

logger = logging.getLogger(__name__)

DEFAULT_YTDLP_TIMEOUT_SECONDS: float = 180.0
DEFAULT_ESTIMATED_BITRATE_BYTES_PER_SEC: int = 16_000  # ~128 kbps audio fallback
DEFAULT_MAX_RETRIES: int = 2
DEFAULT_BASE_BACKOFF_SECONDS: float = 1.0
DEFAULT_MAX_BACKOFF_SECONDS: float = 10.0

_EXT_TO_MIME: dict[str, str] = {
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "wav": "audio/wav",
    "mp4": "video/mp4",
}

_TRANSIENT_ERROR_MARKERS: tuple[str, ...] = (
    "429",
    "too many requests",
    "temporarily unavailable",
    "connection reset",
    "timed out",
)


def _is_rate_limit_error(stderr_text: str) -> bool:
    lowered = stderr_text.lower()
    return "429" in lowered or "too many requests" in lowered


def _is_transient_error(stderr_text: str) -> bool:
    lowered = stderr_text.lower()
    return any(marker in lowered for marker in _TRANSIENT_ERROR_MARKERS)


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
    ) -> None:
        if timeout_seconds is not None and timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive when provided")
        if max_size_bytes is not None and max_size_bytes <= 0:
            raise ValueError("max_size_bytes must be a positive integer when provided")
        if max_retries < 0:
            raise ValueError("max_retries cannot be negative")
        if base_backoff_seconds < 0 or max_backoff_seconds < 0:
            raise ValueError("backoff seconds cannot be negative")
        normalized_fmt = audio_format.strip().lower().lstrip(".")
        if normalized_fmt not in _EXT_TO_MIME:
            raise ValueError(f"Unsupported target audio_format '{audio_format}'")
        self._ytdlp_bin = ytdlp_bin
        self._audio_format = normalized_fmt
        self._max_size_bytes = max_size_bytes
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._base_backoff_seconds = base_backoff_seconds
        self._max_backoff_seconds = max_backoff_seconds

    async def _sleep_backoff(self, attempt: int) -> None:
        delay = min(self._base_backoff_seconds * (2**attempt), self._max_backoff_seconds)
        if delay > 0:
            await asyncio.sleep(delay)

    async def _run_once(
        self,
        *args: str,
        env: dict[str, str] | None = None,
    ) -> tuple[int, bytes, bytes]:
        try:
            process = await asyncio.create_subprocess_exec(
                *args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
        except FileNotFoundError as exc:
            logger.error("Downloader binary '%s' not found on PATH", args[0])
            raise MediaDownloadError("Media downloader is unavailable") from exc

        try:
            if self._timeout_seconds is not None:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=self._timeout_seconds,
                )
            else:
                stdout, stderr = await process.communicate()
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.communicate()
            raise
        except asyncio.CancelledError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.communicate()
            raise

        return process.returncode or 0, stdout, stderr

    async def _run_command(self, *args: str, url: str) -> bytes:
        validate_remote_media_url(url)
        env = sanitized_subprocess_env()
        for attempt in range(self._max_retries + 1):
            async with SafeEgressProxy() as proxy:
                cmd = (
                    *args,
                    "--no-config",
                    "--proto",
                    "http,https",
                    "--proxy",
                    proxy.proxy_url,
                    "--",
                    url,
                )
                try:
                    returncode, stdout, stderr = await self._run_once(*cmd, env=env)
                except TimeoutError as exc:
                    if proxy.blocked_ssrf:
                        raise InvalidMediaError("The media URL is not allowed") from exc
                    logger.error(
                        "Downloader '%s' timed out after %ss (attempt %s/%s)",
                        args[0],
                        self._timeout_seconds,
                        attempt + 1,
                        self._max_retries + 1,
                    )
                    if attempt < self._max_retries:
                        await self._sleep_backoff(attempt)
                        continue
                    raise MediaDownloadError("Media download timed out") from exc

                if proxy.blocked_ssrf:
                    raise InvalidMediaError("The media URL is not allowed")

            if returncode == 0:
                return stdout

            err_msg = stderr.decode("utf-8", errors="replace").strip()
            logger.error(
                "Downloader '%s' failed with exit code %s (attempt %s/%s): %s",
                args[0],
                returncode,
                attempt + 1,
                self._max_retries + 1,
                err_msg,
            )
            if attempt < self._max_retries and _is_transient_error(err_msg):
                await self._sleep_backoff(attempt)
                continue
            if _is_rate_limit_error(err_msg):
                raise MediaDownloadError(
                    "Remote media source is rate-limiting requests; please try again later"
                )
            raise MediaDownloadError("Media download failed")

        raise MediaDownloadError("Media download failed")

    async def fetch_metadata(self, url: str) -> MediaMetadata:
        """Probe remote video metadata via `yt-dlp --dump-single-json`."""
        stdout = await self._run_command(
            self._ytdlp_bin,
            "--no-playlist",
            "--skip-download",
            "--dump-single-json",
            "--no-warnings",
            url=url,
        )
        try:
            info = json.loads(stdout.decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            logger.error("Invalid JSON metadata returned by yt-dlp for %s", url)
            raise MediaDownloadError("Unable to parse remote media metadata") from exc

        duration = float(info.get("duration") or 0.0)
        size_bytes = int(
            info.get("filesize")
            or info.get("filesize_approx")
            or max(int(duration * DEFAULT_ESTIMATED_BITRATE_BYTES_PER_SEC), 1)
        )
        raw_ext = str(info.get("ext") or self._audio_format).strip().lower()
        fmt = raw_ext if raw_ext in _EXT_TO_MIME else self._audio_format

        return MediaMetadata(
            duration_seconds=duration,
            size_bytes=size_bytes,
            format=fmt,
        )

    async def download_audio(self, url: str) -> MediaFile:
        """Download and extract audio from the remote URL."""
        validate_remote_media_url(url)
        with tempfile.TemporaryDirectory(prefix="ytdlp-") as tmp_dir:
            tmp_root = Path(tmp_dir)
            output_template = str(tmp_root / "audio.%(ext)s")

            cmd = [
                self._ytdlp_bin,
                "--no-playlist",
                "--no-warnings",
                "--extract-audio",
                "--audio-format",
                self._audio_format,
                "-o",
                output_template,
            ]
            if self._max_size_bytes is not None:
                cmd.extend(["--max-filesize", str(self._max_size_bytes)])

            await self._run_command(*cmd, url=url)

            files = await asyncio.to_thread(lambda: list(tmp_root.glob("audio.*")))
            if not files:
                logger.error("yt-dlp completed without producing an audio file for %s", url)
                raise MediaDownloadError("Media download failed")

            audio_path = files[0]
            file_size = await asyncio.to_thread(lambda: audio_path.stat().st_size)
            if self._max_size_bytes is not None and file_size > self._max_size_bytes:
                raise MediaTooLargeError(
                    f"Downloaded media size ({file_size} bytes) exceeds limit "
                    f"({self._max_size_bytes} bytes)"
                )

            data = await asyncio.to_thread(audio_path.read_bytes)
            ext = audio_path.suffix.lstrip(".").lower() or self._audio_format
            mime_type = _EXT_TO_MIME.get(ext, "audio/mpeg")
            filename = audio_path.name

        return MediaFile(
            buffer=data,
            mime_type=mime_type,
            filename=filename,
        )
