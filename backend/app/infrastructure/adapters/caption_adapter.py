"""Caption adapter implementing CaptionPort (WebVTT parsing + yt-dlp subtitle fetch)."""

from __future__ import annotations

import asyncio
import contextlib
import html
import logging
import re
import tempfile
from pathlib import Path

from app.domain.exceptions import CaptionUnavailableError, InvalidMediaError
from app.domain.ports.caption import CaptionPort, CaptionSegment, CaptionTrack
from app.domain.services.media_source_guard import validate_remote_media_url
from app.infrastructure.adapters.ssrf_guard import SafeEgressProxy, sanitized_subprocess_env

logger = logging.getLogger(__name__)

DEFAULT_CAPTION_TIMEOUT_SECONDS: float = 60.0
DEFAULT_MAX_RETRIES: int = 2
DEFAULT_BASE_BACKOFF_SECONDS: float = 1.0
DEFAULT_MAX_BACKOFF_SECONDS: float = 10.0

_TIMESTAMP_RE = re.compile(r"(?:(?P<h>\d{1,2}):)?(?P<m>\d{2}):(?P<s>\d{2})[.,](?P<ms>\d{3})")
_CUE_LINE_RE = re.compile(
    r"^(?P<start>(?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{3})\s*-->\s*"
    r"(?P<end>(?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{3})"
)
_TAG_RE = re.compile(r"<[^>]+>")
_TRANSIENT_ERROR_MARKERS: tuple[str, ...] = (
    "429",
    "too many requests",
    "temporarily unavailable",
    "connection reset",
    "timed out",
)


def _is_transient_error(stderr_text: str) -> bool:
    lowered = stderr_text.lower()
    return any(marker in lowered for marker in _TRANSIENT_ERROR_MARKERS)


def _parse_timestamp_seconds(raw: str) -> float:
    match = _TIMESTAMP_RE.match(raw.strip())
    if not match:
        raise ValueError(f"Invalid VTT timestamp: {raw!r}")
    hours = int(match.group("h") or 0)
    minutes = int(match.group("m"))
    seconds = int(match.group("s"))
    millis = int(match.group("ms"))
    return hours * 3600.0 + minutes * 60.0 + seconds + millis / 1000.0


def parse_vtt_captions(
    vtt_content: str,
    *,
    language: str = "en",
    is_auto_generated: bool = False,
) -> CaptionTrack:
    """Parse WebVTT subtitle content into a CaptionTrack."""
    lines = vtt_content.splitlines()
    segments: list[CaptionSegment] = []
    idx = 0
    total = len(lines)

    while idx < total:
        line = lines[idx].strip()
        cue_match = _CUE_LINE_RE.match(line)
        if not cue_match:
            idx += 1
            continue

        start_sec = _parse_timestamp_seconds(cue_match.group("start"))
        end_sec = _parse_timestamp_seconds(cue_match.group("end"))
        idx += 1

        text_parts: list[str] = []
        while idx < total and lines[idx].strip():
            stripped = _TAG_RE.sub("", lines[idx].strip())
            decoded = html.unescape(stripped).replace("\xa0", " ").strip()
            if decoded:
                text_parts.append(decoded)
            idx += 1

        full_text = " ".join(text_parts).strip()
        if full_text and end_sec >= start_sec and (not segments or segments[-1].text != full_text):
            segments.append(
                CaptionSegment(
                    text=full_text,
                    start_seconds=start_sec,
                    end_seconds=end_sec,
                )
            )

    return CaptionTrack(
        language=language,
        segments=tuple(segments),
        is_auto_generated=is_auto_generated,
    )


class CaptionAdapter(CaptionPort):
    """Adapter that fetches existing subtitles via `yt-dlp` and parses WebVTT."""

    def __init__(
        self,
        ytdlp_bin: str = "yt-dlp",
        *,
        include_auto_captions: bool = True,
        timeout_seconds: float | None = DEFAULT_CAPTION_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        base_backoff_seconds: float = DEFAULT_BASE_BACKOFF_SECONDS,
        max_backoff_seconds: float = DEFAULT_MAX_BACKOFF_SECONDS,
    ) -> None:
        if timeout_seconds is not None and timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive when provided")
        if max_retries < 0:
            raise ValueError("max_retries cannot be negative")
        if base_backoff_seconds < 0 or max_backoff_seconds < 0:
            raise ValueError("backoff seconds cannot be negative")
        self._ytdlp_bin = ytdlp_bin
        self._include_auto_captions = include_auto_captions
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
    ) -> tuple[int, bytes]:
        try:
            process = await asyncio.create_subprocess_exec(
                *args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
        except FileNotFoundError as exc:
            logger.error("Caption fetcher binary '%s' not found on PATH", args[0])
            raise CaptionUnavailableError("Caption fetcher is unavailable") from exc

        try:
            if self._timeout_seconds is not None:
                _, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=self._timeout_seconds,
                )
            else:
                _, stderr = await process.communicate()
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

        return process.returncode or 0, stderr

    async def _run_command(self, *args: str, url: str) -> None:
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
                    returncode, stderr = await self._run_once(*cmd, env=env)
                except TimeoutError as exc:
                    if proxy.blocked_ssrf:
                        raise InvalidMediaError("The media URL is not allowed") from exc
                    logger.error(
                        "Caption fetch '%s' timed out after %ss (attempt %s/%s)",
                        args[0],
                        self._timeout_seconds,
                        attempt + 1,
                        self._max_retries + 1,
                    )
                    if attempt < self._max_retries:
                        await self._sleep_backoff(attempt)
                        continue
                    raise CaptionUnavailableError("Caption fetch timed out") from exc

                if proxy.blocked_ssrf:
                    raise InvalidMediaError("The media URL is not allowed")

            if returncode == 0:
                return

            err_msg = stderr.decode("utf-8", errors="replace").strip()
            logger.error(
                "Caption fetch '%s' failed with exit code %s (attempt %s/%s): %s",
                args[0],
                returncode,
                attempt + 1,
                self._max_retries + 1,
                err_msg,
            )
            if attempt < self._max_retries and _is_transient_error(err_msg):
                await self._sleep_backoff(attempt)
                continue
            raise CaptionUnavailableError("Unable to fetch remote captions")

    async def _fetch_track_with_flag(
        self,
        url: str,
        *,
        lang: str,
        sub_flag: str,
        is_auto_generated: bool,
    ) -> CaptionTrack | None:
        validate_remote_media_url(url)
        with tempfile.TemporaryDirectory(prefix="captions-") as tmp_dir:
            tmp_root = Path(tmp_dir)
            output_template = str(tmp_root / "sub.%(ext)s")

            await self._run_command(
                self._ytdlp_bin,
                "--no-playlist",
                "--no-warnings",
                "--skip-download",
                sub_flag,
                "--sub-langs",
                lang,
                "--sub-format",
                "vtt",
                "-o",
                output_template,
                url=url,
            )

            vtt_files = await asyncio.to_thread(lambda: list(tmp_root.glob("*.vtt")))
            if not vtt_files:
                return None

            vtt_path = vtt_files[0]
            raw_vtt = await asyncio.to_thread(
                vtt_path.read_text,
                encoding="utf-8",
                errors="replace",
            )

        track = parse_vtt_captions(
            raw_vtt,
            language=lang,
            is_auto_generated=is_auto_generated,
        )
        return track if track.segments else None

    async def fetch_captions(
        self,
        url: str,
        *,
        language: str = "en",
    ) -> CaptionTrack | None:
        """Prefer manual captions; fall back to auto-generated captions if enabled."""
        lang = language.strip().lower() or "en"
        manual = await self._fetch_track_with_flag(
            url,
            lang=lang,
            sub_flag="--write-subs",
            is_auto_generated=False,
        )
        if manual is not None:
            return manual

        if not self._include_auto_captions:
            return None

        return await self._fetch_track_with_flag(
            url,
            lang=lang,
            sub_flag="--write-auto-subs",
            is_auto_generated=True,
        )
