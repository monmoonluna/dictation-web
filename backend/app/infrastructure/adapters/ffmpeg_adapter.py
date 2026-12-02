"""FFmpeg adapter implementing AudioProcessorPort."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import re
import tempfile
from pathlib import Path

from app.domain.exceptions import AudioProcessingError, InvalidMediaError
from app.domain.ports.audio_processor import AudioProcessorPort, ProcessedAudio
from app.domain.ports.media_source import MediaFile

logger = logging.getLogger(__name__)

DEFAULT_FFMPEG_TIMEOUT_SECONDS: float = 120.0
_SAFE_SUFFIX_RE = re.compile(r"^\.[A-Za-z0-9]{1,10}$")
_SAFE_FORMAT_RE = re.compile(r"^[a-z0-9]{1,16}$")


def _safe_suffix(filename: str) -> str:
    if "\x00" in filename:
        return ".bin"
    suffix = Path(filename).suffix
    return suffix if _SAFE_SUFFIX_RE.fullmatch(suffix) else ".bin"


class FFmpegAdapter(AudioProcessorPort):
    """Adapter around the `ffmpeg` and `ffprobe` CLI tools."""

    def __init__(
        self,
        ffmpeg_bin: str = "ffmpeg",
        ffprobe_bin: str = "ffprobe",
        *,
        timeout_seconds: float | None = DEFAULT_FFMPEG_TIMEOUT_SECONDS,
    ) -> None:
        if timeout_seconds is not None and (
            not math.isfinite(timeout_seconds) or timeout_seconds <= 0
        ):
            raise ValueError("timeout_seconds must be a positive finite number when provided")
        self._ffmpeg_bin = ffmpeg_bin
        self._ffprobe_bin = ffprobe_bin
        self._timeout_seconds = timeout_seconds

    async def _run_command(self, *args: str) -> bytes:
        try:
            process = await asyncio.create_subprocess_exec(
                *args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            logger.error("Failed to launch audio processor binary '%s': %s", args[0], exc)
            raise AudioProcessingError("Audio processor is unavailable") from exc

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
            logger.error("Command '%s' timed out after %ss", args[0], self._timeout_seconds)
            raise AudioProcessingError("Audio processing timed out") from exc
        except asyncio.CancelledError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.communicate()
            raise

        if process.returncode != 0:
            err_msg = stderr.decode("utf-8", errors="replace").strip()
            logger.error(
                "Command '%s' failed with exit code %s: %s",
                args[0],
                process.returncode,
                err_msg,
            )
            raise AudioProcessingError("Audio processing failed")
        return stdout

    async def _ensure_has_audio_stream(self, file_path: Path) -> None:
        stdout = await self._run_command(
            self._ffprobe_bin,
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(file_path),
        )
        if not stdout.decode("utf-8", errors="replace").strip():
            raise InvalidMediaError("Media file does not contain an audio stream")

    async def _probe_file_duration(self, file_path: Path) -> float:
        stdout = await self._run_command(
            self._ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(file_path),
        )
        raw = stdout.decode("utf-8", errors="replace").strip()
        try:
            duration = float(raw)
        except ValueError as exc:
            logger.error("Unable to parse duration from ffprobe output: %r", raw)
            raise AudioProcessingError("Unable to read media duration") from exc
        if not math.isfinite(duration) or duration < 0:
            logger.error("Invalid duration from ffprobe output: %r", raw)
            raise AudioProcessingError("Unable to read media duration")
        return duration

    async def probe_duration(self, media: MediaFile) -> float:
        """Return the media duration in seconds using ffprobe."""
        suffix = _safe_suffix(media.filename)
        with tempfile.TemporaryDirectory(prefix="ffprobe-") as tmp_dir:
            input_path = Path(tmp_dir) / f"input{suffix}"
            await asyncio.to_thread(input_path.write_bytes, media.buffer)
            return await self._probe_file_duration(input_path)

    async def extract_and_normalize(
        self,
        media: MediaFile,
        *,
        target_sample_rate: int = 16_000,
        target_channels: int = 1,
        target_format: str = "wav",
        max_duration_seconds: float | None = None,
    ) -> ProcessedAudio:
        """Extract audio stream and normalize it to 16kHz mono WAV by default."""
        if target_sample_rate <= 0:
            raise ValueError("target_sample_rate must be a positive integer")
        if target_channels <= 0:
            raise ValueError("target_channels must be a positive integer")
        normalized_format = target_format.strip().lower().lstrip(".")
        if not _SAFE_FORMAT_RE.fullmatch(normalized_format):
            raise ValueError("target_format must be a non-empty alphanumeric format")
        if max_duration_seconds is not None and (
            not math.isfinite(max_duration_seconds) or max_duration_seconds <= 0
        ):
            raise ValueError("max_duration_seconds must be a positive finite number when provided")

        suffix = _safe_suffix(media.filename)
        with tempfile.TemporaryDirectory(prefix="ffmpeg-") as tmp_dir:
            tmp_root = Path(tmp_dir)
            input_path = tmp_root / f"input{suffix}"
            output_path = tmp_root / f"output.{normalized_format}"
            await asyncio.to_thread(input_path.write_bytes, media.buffer)
            await self._ensure_has_audio_stream(input_path)

            cmd: list[str] = [
                self._ffmpeg_bin,
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(input_path),
                "-vn",
                "-ac",
                str(target_channels),
                "-ar",
                str(target_sample_rate),
            ]
            if max_duration_seconds is not None:
                cmd.extend(["-t", str(max_duration_seconds + 1.0)])
            cmd.extend(["-f", normalized_format, str(output_path)])

            await self._run_command(*cmd)

            if not await asyncio.to_thread(output_path.is_file):
                logger.error("FFmpeg completed without producing output at %s", output_path)
                raise AudioProcessingError("Audio processing failed")
            duration_seconds = await self._probe_file_duration(output_path)
            output_bytes = await asyncio.to_thread(output_path.read_bytes)
            if not output_bytes:
                logger.error("FFmpeg produced empty output at %s", output_path)
                raise AudioProcessingError("Audio processing failed")

        return ProcessedAudio(
            buffer=output_bytes,
            sample_rate=target_sample_rate,
            channels=target_channels,
            format=normalized_format,
            duration_seconds=duration_seconds,
        )
