"""Shared async subprocess, temp-dir, concurrency, and SSRF proxy runner for yt-dlp."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import os
import re
import shutil
import signal
import tempfile
from collections.abc import AsyncIterator, Callable
from pathlib import Path

from app.domain.exceptions import DomainError, InvalidMediaError
from app.domain.services.media_source_guard import validate_remote_media_url
from app.infrastructure.adapters.ffmpeg_adapter import LoopSemaphoreRegistry
from app.infrastructure.adapters.ssrf_guard import SafeEgressProxy, sanitized_subprocess_env

logger = logging.getLogger(__name__)

DEFAULT_YTDLP_MAX_CONCURRENCY: int = 2
DEFAULT_YTDLP_QUEUE_TIMEOUT_SECONDS: float = 30.0
DEFAULT_REAP_TIMEOUT_SECONDS: float = 5.0
DEFAULT_ALLOWED_EXTRACTORS: tuple[str, ...] = ("youtube", "-generic")
_STDERR_LOG_TAIL_CHARS: int = 500

_RATE_LIMIT_RE = re.compile(
    r"\bhttp\s+error\s+429\b"
    r"|\b429\s+too\s+many\s+requests\b"
    r"|\btoo\s+many\s+requests\b"
    r"|\brate[- ]limited\b",
    re.IGNORECASE,
)
_HTTP_5XX_RE = re.compile(r"\bhttp\s+error\s+5\d{2}\b", re.IGNORECASE)

_TRANSIENT_ERROR_MARKERS: tuple[str, ...] = (
    "temporarily unavailable",
    "try again later",
    "connection reset",
    "connection refused",
    "connection aborted",
    "timed out",
    "read timeout",
    "temporary failure in name resolution",
    "network is unreachable",
    "remote end closed connection",
    "eof occurred in violation of protocol",
    "proxyerror",
    "502 bad gateway",
    "503 service unavailable",
    "504 gateway timeout",
    "service unavailable",
    "gateway timeout",
)

_PERMANENT_MEDIA_ERROR_MARKERS: tuple[str, ...] = (
    "video unavailable",
    "private video",
    "this video is private",
    "members-only",
    "sign in to confirm your age",
    "age-restricted",
    "not available in your country",
    "not made this video available in your country",
    "has been removed",
    "this video is no longer available",
    "account associated with this video has been terminated",
    "copyright claim",
    "this live event will begin",
    "premieres in",
    "unsupported url",
    "is not a valid url",
    "incomplete youtube id",
)


_BACKGROUND_CLEANUP_TASKS: set[asyncio.Task[object]] = set()


def _track_background_task(task: asyncio.Task[object]) -> None:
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


async def create_temp_dir(prefix: str) -> Path:
    """Create a temp directory off the event loop with orphan cleanup on cancel."""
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


async def run_temp_io[T](tmp_root: Path, func: Callable[..., T], *args: object) -> T:
    """Run blocking temp-dir file I/O in a worker thread with cancel-safe cleanup."""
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


async def remove_temp_dir(tmp_dir: Path) -> None:
    """Remove a temp directory off the event loop, shielded against cancellation."""
    rm_task: asyncio.Task[object] = asyncio.create_task(
        asyncio.to_thread(shutil.rmtree, tmp_dir, True)
    )
    _track_background_task(rm_task)
    await asyncio.shield(rm_task)


def is_rate_limit_error(stderr_text: str) -> bool:
    return bool(_RATE_LIMIT_RE.search(stderr_text))


def is_permanent_media_error(stderr_text: str) -> bool:
    """True only for explicitly recognized permanent remote-media failures.

    Transient / rate-limit signals (e.g. YouTube's
    "Video unavailable. This content isn't available, try again later.") always
    take precedence so rate-limited sessions are never misclassified as permanent.
    """
    if is_transient_error(stderr_text):
        return False
    lowered = stderr_text.lower()
    return any(marker in lowered for marker in _PERMANENT_MEDIA_ERROR_MARKERS)


def is_transient_error(stderr_text: str) -> bool:
    if is_rate_limit_error(stderr_text) or _HTTP_5XX_RE.search(stderr_text):
        return True
    lowered = stderr_text.lower()
    return any(marker in lowered for marker in _TRANSIENT_ERROR_MARKERS)


def _redact_and_truncate_stderr(stderr_text: str, proxy_url: str) -> str:
    redacted = stderr_text.replace(proxy_url, "<redacted-proxy>")
    return redacted[-_STDERR_LOG_TAIL_CHARS:]


def _kill_process_tree(process: asyncio.subprocess.Process) -> None:
    if os.name == "posix" and getattr(process, "pid", None):
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            os.killpg(process.pid, signal.SIGKILL)
            return
    with contextlib.suppress(ProcessLookupError, OSError):
        process.kill()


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


async def _kill_and_reap(
    process: asyncio.subprocess.Process,
    timeout_seconds: float,
    binary: str,
) -> None:
    _kill_process_tree(process)
    reap_task: asyncio.Task[object] = asyncio.create_task(
        _wait_for_exit(process, timeout_seconds, binary)
    )
    _track_background_task(reap_task)
    await asyncio.shield(reap_task)


class YtDlpSubprocessRunner:
    """Concurrency-bounded, SSRF-proxied, cancellation-safe runner for `yt-dlp`."""

    _LOOP_SEMAPHORES = LoopSemaphoreRegistry()

    def __init__(
        self,
        *,
        timeout_seconds: float | None,
        max_retries: int,
        base_backoff_seconds: float,
        max_backoff_seconds: float,
        error_cls: type[DomainError],
        unavailable_message: str,
        timeout_message: str,
        failed_message: str,
        rate_limit_message: str | None = None,
        permanent_error_cls: type[DomainError] | None = None,
        permanent_message: str | None = None,
        allowed_extractors: tuple[str, ...] = DEFAULT_ALLOWED_EXTRACTORS,
        semaphore: asyncio.Semaphore | None = None,
        semaphore_factory: Callable[[], asyncio.Semaphore] | None = None,
        max_concurrency: int = DEFAULT_YTDLP_MAX_CONCURRENCY,
        queue_timeout_seconds: float | None = DEFAULT_YTDLP_QUEUE_TIMEOUT_SECONDS,
        reap_timeout_seconds: float = DEFAULT_REAP_TIMEOUT_SECONDS,
        proxy_factory: Callable[[], SafeEgressProxy] = SafeEgressProxy,
    ) -> None:
        if timeout_seconds is not None and (
            not math.isfinite(timeout_seconds) or timeout_seconds <= 0
        ):
            raise ValueError("timeout_seconds must be positive when provided")
        if max_retries < 0:
            raise ValueError("max_retries cannot be negative")
        if (
            not math.isfinite(base_backoff_seconds)
            or base_backoff_seconds < 0
            or not math.isfinite(max_backoff_seconds)
            or max_backoff_seconds < 0
        ):
            raise ValueError("backoff seconds cannot be negative")
        if semaphore is not None and semaphore_factory is not None:
            raise ValueError("Provide either semaphore or semaphore_factory, not both")
        if semaphore is None and semaphore_factory is None and max_concurrency <= 0:
            raise ValueError("max_concurrency must be a positive integer")
        if queue_timeout_seconds is not None and (
            not math.isfinite(queue_timeout_seconds) or queue_timeout_seconds <= 0
        ):
            raise ValueError("queue_timeout_seconds must be positive when provided")
        if not math.isfinite(reap_timeout_seconds) or reap_timeout_seconds <= 0:
            raise ValueError("reap_timeout_seconds must be a positive finite number")

        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._base_backoff_seconds = base_backoff_seconds
        self._max_backoff_seconds = max_backoff_seconds
        self._error_cls = error_cls
        self._unavailable_message = unavailable_message
        self._timeout_message = timeout_message
        self._failed_message = failed_message
        self._rate_limit_message = rate_limit_message
        self._permanent_error_cls = permanent_error_cls
        self._permanent_message = permanent_message
        self._allowed_extractors = allowed_extractors
        self._semaphore = semaphore
        self._semaphore_factory = semaphore_factory
        self._max_concurrency = max_concurrency
        self._queue_timeout_seconds = queue_timeout_seconds
        self._reap_timeout_seconds = reap_timeout_seconds
        self._proxy_factory = proxy_factory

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
                "Timed out waiting %ss for a yt-dlp execution slot",
                self._queue_timeout_seconds,
            )
            raise self._error_cls(self._timeout_message) from exc
        try:
            yield
        finally:
            semaphore.release()

    async def _sleep_backoff(self, attempt: int) -> None:
        delay = min(self._base_backoff_seconds * (2**attempt), self._max_backoff_seconds)
        if delay > 0:
            await asyncio.sleep(delay)

    async def _run_once(
        self,
        *args: str,
        env: dict[str, str],
    ) -> tuple[int, bytes, bytes]:
        spawn_kwargs: dict[str, object] = {
            "stdin": asyncio.subprocess.DEVNULL,
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
            "env": env,
        }
        if os.name == "posix":
            spawn_kwargs["start_new_session"] = True

        try:
            process = await asyncio.create_subprocess_exec(*args, **spawn_kwargs)  # type: ignore[arg-type]
        except OSError as exc:
            logger.error("Failed to launch binary '%s': %s", args[0], exc)
            raise self._error_cls(self._unavailable_message) from exc

        try:
            if self._timeout_seconds is not None:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=self._timeout_seconds,
                )
            else:
                stdout, stderr = await process.communicate()
        except TimeoutError:
            await _kill_and_reap(process, self._reap_timeout_seconds, args[0])
            raise
        except asyncio.CancelledError:
            await _kill_and_reap(process, self._reap_timeout_seconds, args[0])
            raise

        if process.returncode is None:
            logger.error("Command '%s' exited with unknown return code", args[0])
            raise self._error_cls(self._failed_message)
        return process.returncode, stdout, stderr

    async def run(
        self,
        *args: str,
        url: str,
        on_failure: Callable[[int, str, str], None] | None = None,
    ) -> tuple[bytes, bytes]:
        """Run `yt-dlp` behind `SafeEgressProxy` with retries and concurrency bounds."""
        validate_remote_media_url(url)
        env = sanitized_subprocess_env()
        extractor_arg = ",".join(self._allowed_extractors)

        async with self._acquire_slot():
            for attempt in range(self._max_retries + 1):
                async with self._proxy_factory() as proxy:
                    cmd: list[str] = [
                        *args,
                        "--no-config",
                    ]
                    if extractor_arg:
                        cmd.extend(["--use-extractors", extractor_arg])
                    cmd.extend(
                        [
                            "--downloader",
                            "m3u8:native",
                            "--downloader",
                            "dash:native",
                            "--proxy",
                            proxy.proxy_url,
                            "--",
                            url,
                        ]
                    )
                    try:
                        returncode, stdout, stderr = await self._run_once(*cmd, env=env)
                    except TimeoutError as exc:
                        if proxy.blocked_ssrf:
                            raise InvalidMediaError("The media URL is not allowed") from exc
                        logger.error(
                            "Command '%s' timed out after %ss (attempt %s/%s)",
                            args[0],
                            self._timeout_seconds,
                            attempt + 1,
                            self._max_retries + 1,
                        )
                        if attempt < self._max_retries:
                            await self._sleep_backoff(attempt)
                            continue
                        raise self._error_cls(self._timeout_message) from exc

                    if proxy.blocked_ssrf:
                        raise InvalidMediaError("The media URL is not allowed")

                    proxy_url_snapshot = proxy.proxy_url

                if returncode == 0:
                    return stdout, stderr

                stdout_text = stdout.decode("utf-8", errors="replace").strip()
                err_msg = stderr.decode("utf-8", errors="replace").strip()
                safe_stderr = _redact_and_truncate_stderr(err_msg, proxy_url_snapshot)

                if returncode < 0:
                    logger.error(
                        "Command '%s' terminated by signal %s (attempt %s/%s): %s",
                        args[0],
                        -returncode,
                        attempt + 1,
                        self._max_retries + 1,
                        safe_stderr,
                    )
                    raise self._error_cls(self._failed_message)

                if on_failure is not None:
                    on_failure(returncode, stdout_text, err_msg)

                logger.error(
                    "Command '%s' failed with exit code %s (attempt %s/%s): %s",
                    args[0],
                    returncode,
                    attempt + 1,
                    self._max_retries + 1,
                    safe_stderr,
                )
                if is_transient_error(err_msg):
                    if attempt < self._max_retries:
                        await self._sleep_backoff(attempt)
                        continue
                    if self._rate_limit_message is not None and is_rate_limit_error(err_msg):
                        raise self._error_cls(self._rate_limit_message)
                    raise self._error_cls(self._failed_message)

                if self._permanent_error_cls is not None and is_permanent_media_error(err_msg):
                    raise self._permanent_error_cls(self._permanent_message or self._failed_message)

                raise self._error_cls(self._failed_message)

        raise self._error_cls(self._failed_message)
