"""yt-dlp adapter implementing DownloaderPort."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import tempfile
from pathlib import Path

from app.domain.exceptions import MediaDownloadError
from app.domain.ports.downloader import DownloaderPort
from app.domain.ports.media_source import MediaFile, MediaMetadata

logger = logging.getLogger(__name__)

DEFAULT_YTDLP_TIMEOUT_SECONDS: float = 180.0
DEFAULT_ESTIMATED_BITRATE_BYTES_PER_SEC: int = 16_000  # ~128 kbps audio fallback

_EXT_TO_MIME: dict[str, str] = {
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "wav": "audio/wav",
    "mp4": "video/mp4",
}


class YtDlpAdapter(DownloaderPort):
    """Adapter around the `yt-dlp` CLI tool for probing and downloading audio."""

    def __init__(
        self,
        ytdlp_bin: str = "yt-dlp",
        *,
        audio_format: str = "mp3",
        timeout_seconds: float | None = DEFAULT_YTDLP_TIMEOUT_SECONDS,
    ) -> None:
        if timeout_seconds is not None and timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive when provided")
        normalized_fmt = audio_format.strip().lower().lstrip(".")
        if normalized_fmt not in _EXT_TO_MIME:
            raise ValueError(f"Unsupported target audio_format '{audio_format}'")
        self._ytdlp_bin = ytdlp_bin
        self._audio_format = normalized_fmt
        self._timeout_seconds = timeout_seconds

    async def _run_command(self, *args: str) -> bytes:
        try:
            process = await asyncio.create_subprocess_exec(
                *args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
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
        except TimeoutError as exc:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.communicate()
            logger.error("Downloader '%s' timed out after %ss", args[0], self._timeout_seconds)
            raise MediaDownloadError("Media download timed out") from exc
        except asyncio.CancelledError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.communicate()
            raise

        if process.returncode != 0:
            err_msg = stderr.decode("utf-8", errors="replace").strip()
            logger.error(
                "Downloader '%s' failed with exit code %s: %s",
                args[0],
                process.returncode,
                err_msg,
            )
            raise MediaDownloadError("Media download failed")
        return stdout

    async def fetch_metadata(self, url: str) -> MediaMetadata:
        """Probe remote video metadata via `yt-dlp --dump-single-json`."""
        stdout = await self._run_command(
            self._ytdlp_bin,
            "--no-playlist",
            "--skip-download",
            "--dump-single-json",
            "--no-warnings",
            url,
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
        with tempfile.TemporaryDirectory(prefix="ytdlp-") as tmp_dir:
            tmp_root = Path(tmp_dir)
            output_template = str(tmp_root / "audio.%(ext)s")

            await self._run_command(
                self._ytdlp_bin,
                "--no-playlist",
                "--no-warnings",
                "--extract-audio",
                "--audio-format",
                self._audio_format,
                "-o",
                output_template,
                url,
            )

            files = await asyncio.to_thread(lambda: list(tmp_root.glob("audio.*")))
            if not files:
                logger.error("yt-dlp completed without producing an audio file for %s", url)
                raise MediaDownloadError("Media download failed")

            audio_path = files[0]
            data = await asyncio.to_thread(audio_path.read_bytes)
            ext = audio_path.suffix.lstrip(".").lower() or self._audio_format
            mime_type = _EXT_TO_MIME.get(ext, "audio/mpeg")
            filename = audio_path.name

        return MediaFile(
            buffer=data,
            mime_type=mime_type,
            filename=filename,
        )
