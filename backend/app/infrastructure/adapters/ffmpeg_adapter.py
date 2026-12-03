"""FFmpeg adapter implementing AudioProcessorPort."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import re
import shutil
import tempfile
import threading
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import ClassVar

from app.domain.exceptions import (
    AudioProcessingError,
    AudioProcessorBusyError,
    InvalidMediaError,
    MediaDurationExceededError,
    MediaUndecodableError,
    UnsupportedMediaFormatError,
)
from app.domain.ports.audio_processor import AudioProcessorPort, ProcessedAudio
from app.domain.ports.media_source import MediaFile
from app.infrastructure.config.settings import (
    DEFAULT_FFMPEG_MAX_CONCURRENCY,
    DEFAULT_FFMPEG_QUEUE_TIMEOUT_SECONDS,
    DEFAULT_FFMPEG_TIMEOUT_SECONDS,
)

logger = logging.getLogger(__name__)

DEFAULT_REAP_TIMEOUT_SECONDS: float = 5.0
_STDERR_LOG_TAIL_CHARS: int = 500
_SAFE_SUFFIX_RE = re.compile(r"^\.[A-Za-z0-9]{1,10}$")
_UNKNOWN_DURATION_MARKERS: frozenset[str] = frozenset({"", "N/A"})

_BACKGROUND_CLEANUP_TASKS: set[asyncio.Task[object]] = set()


def _track_background_task(task: asyncio.Task[object]) -> None:
    """Keep a strong reference to a detached cleanup task until it finishes."""
    _BACKGROUND_CLEANUP_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_CLEANUP_TASKS.discard)


def _schedule_rmtree(tmp_dir: Path) -> None:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return
    if loop.is_closed():
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return
    cleanup_task: asyncio.Task[object] = loop.create_task(
        asyncio.to_thread(shutil.rmtree, tmp_dir, True)
    )
    _track_background_task(cleanup_task)


# Canonical FFmpeg/FFprobe input demuxer names (`-f <demuxer>` before `-i`).
# ISO BMFF containers (.mp4, .m4a) use FFmpeg's `mov` demuxer.
_INPUT_DEMUXER_BY_EXT: dict[str, str] = {
    ".mp3": "mp3",
    ".wav": "wav",
    ".mp4": "mov",
    ".m4a": "mov",
}
_INPUT_DEMUXER_BY_MIME: dict[str, str] = {
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
    "video/mp4": "mov",
    "audio/mp4": "mov",
    "audio/x-m4a": "mov",
    "audio/m4a": "mov",
}

# Supported output target_format -> (ffmpeg output muxer, ffprobe demuxer).
_OUTPUT_FORMAT_SPECS: dict[str, tuple[str, str]] = {
    "wav": ("wav", "wav"),
    "mp3": ("mp3", "mp3"),
    "m4a": ("ipod", "mov"),
    "mp4": ("mp4", "mov"),
}


def _safe_suffix(filename: str) -> str:
    if "\x00" in filename:
        return ".bin"
    suffix = Path(filename).suffix
    return suffix if _SAFE_SUFFIX_RE.fullmatch(suffix) else ".bin"


def _resolve_input_demuxer(media: MediaFile) -> str:
    """Resolve an explicit FFmpeg/FFprobe input demuxer to prevent unsafe auto-probing."""
    suffix = _safe_suffix(media.filename).lower()
    if suffix in _INPUT_DEMUXER_BY_EXT:
        return _INPUT_DEMUXER_BY_EXT[suffix]
    mime = media.mime_type.split(";", 1)[0].strip().lower()
    if mime in _INPUT_DEMUXER_BY_MIME:
        return _INPUT_DEMUXER_BY_MIME[mime]
    raise UnsupportedMediaFormatError("Unsupported media container format")


def _parse_non_negative_duration(raw: str) -> float | None:
    try:
        duration = float(raw)
    except ValueError:
        return None
    if not math.isfinite(duration) or duration < 0:
        return None
    return duration


async def _wait_for_exit(
    process: asyncio.subprocess.Process,
    timeout_seconds: float,
    binary: str,
) -> None:
    try:
        await asyncio.wait_for(process.wait(), timeout=timeout_seconds)
    except TimeoutError:
        logger.warning(
            "Timed out waiting %ss to reap killed process '%s'",
            timeout_seconds,
            binary,
        )


async def _create_temp_dir(prefix: str) -> Path:
    mkdtemp_task: asyncio.Task[str] = asyncio.create_task(
        asyncio.to_thread(tempfile.mkdtemp, prefix=prefix)
    )
    _track_background_task(mkdtemp_task)
    try:
        return Path(await asyncio.shield(mkdtemp_task))
    except asyncio.CancelledError:

        def _cleanup_orphaned(done_task: asyncio.Task[str]) -> None:
            if not done_task.cancelled() and done_task.exception() is None:
                _schedule_rmtree(Path(done_task.result()))

        mkdtemp_task.add_done_callback(_cleanup_orphaned)
        raise


async def _run_temp_io[T](tmp_root: Path, func: Callable[..., T], *args: object) -> T:
    """Run blocking temp-file I/O in a thread and re-schedule rmtree if cancelled mid-I/O."""
    io_task: asyncio.Task[T] = asyncio.create_task(asyncio.to_thread(func, *args))
    _track_background_task(io_task)
    try:
        return await asyncio.shield(io_task)
    except asyncio.CancelledError:

        def _cleanup_after_io(done_task: asyncio.Task[T]) -> None:
            if not done_task.cancelled():
                with contextlib.suppress(BaseException):
                    done_task.exception()
            _schedule_rmtree(tmp_root)

        io_task.add_done_callback(_cleanup_after_io)
        raise


async def _remove_temp_dir(tmp_dir: Path) -> None:
    rm_task: asyncio.Task[object] = asyncio.create_task(
        asyncio.to_thread(shutil.rmtree, tmp_dir, True)
    )
    _track_background_task(rm_task)
    await asyncio.shield(rm_task)


class LoopSemaphoreRegistry:
    """Per-event-loop asyncio.Semaphore registry compatible with non-weakref loops (e.g. uvloop).

    At most one recently closed loop may remain referenced until the next ``get()`` or
    ``prune_closed()`` call—a bounded trade-off to avoid ``WeakKeyDictionary``, which
    ``uvloop.Loop`` does not support.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[
            int, tuple[asyncio.AbstractEventLoop, dict[int, asyncio.Semaphore]]
        ] = {}

    def _prune_closed_locked(self) -> None:
        for loop_id, (existing_loop, _) in list(self._entries.items()):
            if existing_loop.is_closed():
                current = self._entries.get(loop_id)
                if current is not None and current[0] is existing_loop:
                    self._entries.pop(loop_id, None)

    def prune_closed(self) -> None:
        with self._lock:
            self._prune_closed_locked()

    def get(self, max_concurrency: int) -> asyncio.Semaphore:
        if max_concurrency <= 0:
            raise ValueError("max_concurrency must be a positive integer")
        loop = asyncio.get_running_loop()
        loop_id = id(loop)
        with self._lock:
            self._prune_closed_locked()
            entry = self._entries.get(loop_id)
            if entry is None or entry[0] is not loop:
                per_loop: dict[int, asyncio.Semaphore] = {}
                self._entries[loop_id] = (loop, per_loop)
            else:
                per_loop = entry[1]
            semaphore = per_loop.get(max_concurrency)
            if semaphore is None:
                semaphore = asyncio.Semaphore(max_concurrency)
                per_loop[max_concurrency] = semaphore
            return semaphore

    def __contains__(self, loop: object) -> bool:
        with self._lock:
            entry = self._entries.get(id(loop))
            return entry is not None and entry[0] is loop

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


class FFmpegAdapter(AudioProcessorPort):
    """Adapter around the `ffmpeg` and `ffprobe` CLI tools."""

    _LOOP_SEMAPHORES: ClassVar[LoopSemaphoreRegistry] = LoopSemaphoreRegistry()

    def __init__(
        self,
        ffmpeg_bin: str = "ffmpeg",
        ffprobe_bin: str = "ffprobe",
        *,
        timeout_seconds: float | None = DEFAULT_FFMPEG_TIMEOUT_SECONDS,
        queue_timeout_seconds: float | None = DEFAULT_FFMPEG_QUEUE_TIMEOUT_SECONDS,
        semaphore: asyncio.Semaphore | None = None,
        semaphore_factory: Callable[[], asyncio.Semaphore] | None = None,
        max_concurrency: int = DEFAULT_FFMPEG_MAX_CONCURRENCY,
        reap_timeout_seconds: float = DEFAULT_REAP_TIMEOUT_SECONDS,
    ) -> None:
        """Configure FFmpeg/FFprobe execution and concurrency limits.

        When ``semaphore_factory`` is provided, it **must be idempotent per running event loop**
        (returning the same ``asyncio.Semaphore`` instance on every call for that loop) so
        concurrent calls actually share the same permit pool. When neither ``semaphore`` nor
        ``semaphore_factory`` is supplied, ``max_concurrency`` uses the class-level
        ``_LOOP_SEMAPHORES`` registry so independent ``FFmpegAdapter`` instances share a
        process-wide per-loop concurrency cap.
        """
        if timeout_seconds is not None and (
            not math.isfinite(timeout_seconds) or timeout_seconds <= 0
        ):
            raise ValueError("timeout_seconds must be a positive finite number when provided")
        if queue_timeout_seconds is not None and (
            not math.isfinite(queue_timeout_seconds) or queue_timeout_seconds <= 0
        ):
            raise ValueError("queue_timeout_seconds must be a positive finite number when provided")
        if semaphore is not None and semaphore_factory is not None:
            raise ValueError("Provide either semaphore or semaphore_factory, not both")
        if semaphore is None and semaphore_factory is None and max_concurrency <= 0:
            raise ValueError("max_concurrency must be a positive integer")
        if not math.isfinite(reap_timeout_seconds) or reap_timeout_seconds <= 0:
            raise ValueError("reap_timeout_seconds must be a positive finite number")
        self._ffmpeg_bin = ffmpeg_bin
        self._ffprobe_bin = ffprobe_bin
        self._timeout_seconds = timeout_seconds
        self._queue_timeout_seconds = queue_timeout_seconds
        self._semaphore = semaphore
        self._semaphore_factory = semaphore_factory
        self._max_concurrency = max_concurrency
        self._reap_timeout_seconds = reap_timeout_seconds

    def _get_semaphore(self) -> asyncio.Semaphore:
        if self._semaphore is not None:
            return self._semaphore
        if self._semaphore_factory is not None:
            return self._semaphore_factory()
        return self._LOOP_SEMAPHORES.get(self._max_concurrency)

    @contextlib.asynccontextmanager
    async def _acquire_slot(self) -> AsyncIterator[None]:
        semaphore = self._get_semaphore()
        try:
            if self._queue_timeout_seconds is not None:
                async with asyncio.timeout(self._queue_timeout_seconds):
                    await semaphore.acquire()
            else:
                await semaphore.acquire()
        except TimeoutError as exc:
            logger.warning(
                "Timed out waiting %ss for an audio processor slot",
                self._queue_timeout_seconds,
            )
            raise AudioProcessorBusyError("Audio processor is busy") from exc
        try:
            yield
        finally:
            semaphore.release()

    def _operation_timeout(self) -> contextlib.AbstractAsyncContextManager[object]:
        if self._timeout_seconds is not None:
            return asyncio.timeout(self._timeout_seconds)
        return contextlib.nullcontext()

    async def _run_command(
        self,
        *args: str,
        non_zero_error_cls: type[Exception] = MediaUndecodableError,
        non_zero_message: str = "Media file could not be decoded",
    ) -> bytes:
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
            stdout, stderr = await process.communicate()
        except asyncio.CancelledError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            reap_task: asyncio.Task[object] = asyncio.create_task(
                _wait_for_exit(process, self._reap_timeout_seconds, args[0])
            )
            _track_background_task(reap_task)
            await asyncio.shield(reap_task)
            raise

        if process.returncode is not None and process.returncode < 0:
            err_msg = stderr.decode("utf-8", errors="replace").strip()
            logger.error(
                "Command '%s' terminated by signal %s: %s",
                args[0],
                -process.returncode,
                err_msg[-_STDERR_LOG_TAIL_CHARS:],
            )
            raise AudioProcessingError("Audio processing failed")
        if process.returncode != 0:
            err_msg = stderr.decode("utf-8", errors="replace").strip()
            logger.warning(
                "Command '%s' failed with exit code %s: %s",
                args[0],
                process.returncode,
                err_msg[-_STDERR_LOG_TAIL_CHARS:],
            )
            raise non_zero_error_cls(non_zero_message)
        return stdout

    async def _ensure_has_audio_stream(self, file_path: Path, *, demuxer: str) -> None:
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
            "-protocol_whitelist",
            "file",
            "-f",
            demuxer,
            "-i",
            str(file_path),
        )
        if not stdout.decode("utf-8", errors="replace").strip():
            raise InvalidMediaError("Media file does not contain an audio stream")

    async def _probe_input_audio_duration(
        self,
        file_path: Path,
        *,
        demuxer: str,
        allow_unknown_duration: bool = False,
    ) -> float | None:
        """Probe audio stream presence and duration on an input file."""
        stream_stdout = await self._run_command(
            self._ffprobe_bin,
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            "-protocol_whitelist",
            "file",
            "-f",
            demuxer,
            "-i",
            str(file_path),
            non_zero_error_cls=MediaUndecodableError,
            non_zero_message="Media file could not be decoded",
        )
        stream_raw = stream_stdout.decode("utf-8", errors="replace").strip()
        if not stream_raw:
            raise InvalidMediaError("Media file does not contain an audio stream")
        stream_duration = _parse_non_negative_duration(stream_raw)
        if stream_duration is not None:
            return stream_duration
        if stream_raw.upper() not in _UNKNOWN_DURATION_MARKERS:
            logger.warning("Unable to parse stream duration from ffprobe output: %r", stream_raw)
            raise MediaUndecodableError("Unable to read media duration")

        stdout = await self._run_command(
            self._ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            "-protocol_whitelist",
            "file",
            "-f",
            demuxer,
            "-i",
            str(file_path),
            non_zero_error_cls=MediaUndecodableError,
            non_zero_message="Media file could not be decoded",
        )
        raw = stdout.decode("utf-8", errors="replace").strip()
        duration = _parse_non_negative_duration(raw)
        if duration is None:
            if allow_unknown_duration and raw.upper() in _UNKNOWN_DURATION_MARKERS:
                return None
            logger.warning("Unable to parse duration from ffprobe output: %r", raw)
            raise MediaUndecodableError("Unable to read media duration")
        return duration

    async def _probe_file_duration(
        self,
        file_path: Path,
        *,
        demuxer: str,
        error_cls: type[Exception] = MediaUndecodableError,
    ) -> float:
        non_zero_message = (
            "Media file could not be decoded"
            if error_cls is MediaUndecodableError
            else "Audio processing failed"
        )
        stdout = await self._run_command(
            self._ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            "-protocol_whitelist",
            "file",
            "-f",
            demuxer,
            "-i",
            str(file_path),
            non_zero_error_cls=error_cls,
            non_zero_message=non_zero_message,
        )
        raw = stdout.decode("utf-8", errors="replace").strip()
        duration = _parse_non_negative_duration(raw)
        if duration is None:
            logger.warning("Unable to parse duration from ffprobe output: %r", raw)
            raise error_cls("Unable to read media duration")
        return duration

    async def _probe_duration(self, media: MediaFile) -> float:
        """Internal helper: return the media duration in seconds using ffprobe."""
        input_demuxer = _resolve_input_demuxer(media)
        suffix = _safe_suffix(media.filename)
        tmp_root: Path | None = None
        try:
            try:
                tmp_root = await _create_temp_dir("ffprobe-")
                input_path = tmp_root / f"input{suffix}"
                await _run_temp_io(tmp_root, input_path.write_bytes, media.buffer)
            except OSError as exc:
                logger.error("Failed to prepare temporary file for probing: %s", exc)
                raise AudioProcessingError("Audio processing failed") from exc

            async with self._acquire_slot():
                try:
                    async with self._operation_timeout():
                        duration = await self._probe_input_audio_duration(
                            input_path,
                            demuxer=input_demuxer,
                        )
                        if duration is None:
                            raise MediaUndecodableError("Unable to read media duration")
                        return duration
                except TimeoutError as exc:
                    logger.error("Audio probing timed out after %ss", self._timeout_seconds)
                    raise AudioProcessingError("Audio processing timed out") from exc
        finally:
            if tmp_root is not None:
                await _remove_temp_dir(tmp_root)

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
        output_spec = _OUTPUT_FORMAT_SPECS.get(normalized_format)
        if output_spec is None:
            allowed = ", ".join(sorted(_OUTPUT_FORMAT_SPECS))
            raise ValueError(f"Unsupported target_format '{target_format}'. Allowed: {allowed}")
        output_muxer, output_demuxer = output_spec
        if max_duration_seconds is not None and (
            not math.isfinite(max_duration_seconds) or max_duration_seconds <= 0
        ):
            raise ValueError("max_duration_seconds must be a positive finite number when provided")

        input_demuxer = _resolve_input_demuxer(media)
        suffix = _safe_suffix(media.filename)
        tmp_root: Path | None = None
        try:
            try:
                tmp_root = await _create_temp_dir("ffmpeg-")
                input_path = tmp_root / f"input{suffix}"
                output_path = tmp_root / f"output.{normalized_format}"
                await _run_temp_io(tmp_root, input_path.write_bytes, media.buffer)
            except OSError as exc:
                logger.error("Failed to prepare temporary file for extraction: %s", exc)
                raise AudioProcessingError("Audio processing failed") from exc

            async with self._acquire_slot():
                try:
                    async with self._operation_timeout():
                        if max_duration_seconds is not None:
                            input_duration = await self._probe_input_audio_duration(
                                input_path,
                                demuxer=input_demuxer,
                                allow_unknown_duration=True,
                            )
                            if input_duration is not None:
                                if input_duration == 0:
                                    raise InvalidMediaError("Media duration must be positive")
                                if input_duration > max_duration_seconds:
                                    raise MediaDurationExceededError(
                                        f"Media duration ({input_duration}s) exceeds limit "
                                        f"({max_duration_seconds}s)"
                                    )
                        else:
                            await self._ensure_has_audio_stream(input_path, demuxer=input_demuxer)

                        cmd: list[str] = [
                            self._ffmpeg_bin,
                            "-nostdin",
                            "-hide_banner",
                            "-loglevel",
                            "error",
                            "-y",
                            "-threads",
                            "1",
                            "-protocol_whitelist",
                            "file",
                            "-f",
                            input_demuxer,
                            "-i",
                            str(input_path),
                            "-map",
                            "0:a:0",
                            "-vn",
                        ]
                        if normalized_format == "wav":
                            cmd.extend(["-c:a", "pcm_s16le"])
                        else:
                            cmd.extend(["-threads", "1"])
                        cmd.extend(
                            [
                                "-ac",
                                str(target_channels),
                                "-ar",
                                str(target_sample_rate),
                            ]
                        )
                        if max_duration_seconds is not None:
                            cmd.extend(["-t", f"{max_duration_seconds + 1.0:.3f}"])
                        cmd.extend(["-f", output_muxer, str(output_path)])

                        await self._run_command(*cmd)

                        try:
                            output_exists = await asyncio.to_thread(output_path.is_file)
                        except OSError as exc:
                            logger.error("Failed to stat output at %s: %s", output_path, exc)
                            raise AudioProcessingError("Audio processing failed") from exc
                        if not output_exists:
                            logger.error(
                                "FFmpeg completed without producing output at %s", output_path
                            )
                            raise AudioProcessingError("Audio processing failed")
                        duration_seconds = await self._probe_file_duration(
                            output_path,
                            demuxer=output_demuxer,
                            error_cls=AudioProcessingError,
                        )
                        if duration_seconds <= 0:
                            raise InvalidMediaError("Media duration must be positive")
                        if (
                            max_duration_seconds is not None
                            and duration_seconds > max_duration_seconds
                        ):
                            raise MediaDurationExceededError(
                                f"Media duration ({duration_seconds}s) exceeds limit "
                                f"({max_duration_seconds}s)"
                            )
                except TimeoutError as exc:
                    logger.error("Audio extraction timed out after %ss", self._timeout_seconds)
                    raise AudioProcessingError("Audio processing timed out") from exc

            try:
                output_bytes = await _run_temp_io(tmp_root, output_path.read_bytes)
            except OSError as exc:
                logger.error("Failed to read extracted audio from %s: %s", output_path, exc)
                raise AudioProcessingError("Audio processing failed") from exc
            if not output_bytes:
                logger.error("FFmpeg produced empty output at %s", output_path)
                raise AudioProcessingError("Audio processing failed")
        finally:
            if tmp_root is not None:
                await _remove_temp_dir(tmp_root)

        return ProcessedAudio(
            buffer=output_bytes,
            sample_rate=target_sample_rate,
            channels=target_channels,
            format=normalized_format,
            duration_seconds=duration_seconds,
        )
