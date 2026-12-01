"""Caption adapter implementing CaptionPort (WebVTT parsing + yt-dlp subtitle fetch)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import tempfile
from pathlib import Path

from app.domain.exceptions import CaptionUnavailableError
from app.domain.ports.caption import CaptionPort, CaptionSegment, CaptionTrack

logger = logging.getLogger(__name__)

DEFAULT_CAPTION_TIMEOUT_SECONDS: float = 60.0

_TIMESTAMP_RE = re.compile(r"(?:(?P<h>\d{1,2}):)?(?P<m>\d{2}):(?P<s>\d{2})[.,](?P<ms>\d{3})")
_CUE_LINE_RE = re.compile(
    r"^(?P<start>(?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{3})\s*-->\s*"
    r"(?P<end>(?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{3})"
)
_TAG_RE = re.compile(r"<[^>]+>")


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
            cleaned = _TAG_RE.sub("", lines[idx].strip()).strip()
            if cleaned:
                text_parts.append(cleaned)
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
    ) -> None:
        if timeout_seconds is not None and timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive when provided")
        self._ytdlp_bin = ytdlp_bin
        self._include_auto_captions = include_auto_captions
        self._timeout_seconds = timeout_seconds

    async def _run_command(self, *args: str) -> None:
        try:
            process = await asyncio.create_subprocess_exec(
                *args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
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
        except TimeoutError as exc:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.communicate()
            logger.error("Caption fetch '%s' timed out after %ss", args[0], self._timeout_seconds)
            raise CaptionUnavailableError("Caption fetch timed out") from exc
        except asyncio.CancelledError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.communicate()
            raise

        if process.returncode != 0:
            err_msg = stderr.decode("utf-8", errors="replace").strip()
            logger.error(
                "Caption fetch '%s' failed with exit code %s: %s",
                args[0],
                process.returncode,
                err_msg,
            )
            raise CaptionUnavailableError("Unable to fetch remote captions")

    async def fetch_captions(
        self,
        url: str,
        *,
        language: str = "en",
    ) -> CaptionTrack | None:
        """Attempt to download WebVTT captions; return None if none are available."""
        lang = language.strip().lower() or "en"
        with tempfile.TemporaryDirectory(prefix="captions-") as tmp_dir:
            tmp_root = Path(tmp_dir)
            output_template = str(tmp_root / "sub.%(ext)s")

            cmd = [
                self._ytdlp_bin,
                "--no-playlist",
                "--no-warnings",
                "--skip-download",
                "--write-subs",
                "--sub-langs",
                lang,
                "--sub-format",
                "vtt",
                "-o",
                output_template,
                url,
            ]
            if self._include_auto_captions:
                cmd.insert(-3, "--write-auto-subs")

            await self._run_command(*cmd)

            vtt_files = await asyncio.to_thread(lambda: list(tmp_root.glob("*.vtt")))
            if not vtt_files:
                return None

            vtt_path = vtt_files[0]
            raw_vtt = await asyncio.to_thread(
                vtt_path.read_text,
                encoding="utf-8",
                errors="replace",
            )

        track = parse_vtt_captions(raw_vtt, language=lang)
        return track if track.segments else None
