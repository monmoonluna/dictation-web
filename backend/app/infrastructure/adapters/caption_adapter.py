"""Caption adapter implementing CaptionPort (WebVTT parsing + yt-dlp subtitle fetch)."""

from __future__ import annotations

import asyncio
import html
import logging
import re
from collections.abc import Callable
from pathlib import Path

from app.domain.exceptions import CaptionUnavailableError, InvalidMediaError
from app.domain.ports.caption import (
    CaptionPort,
    CaptionSegment,
    CaptionTrack,
    normalize_caption_language,
)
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

DEFAULT_CAPTION_TIMEOUT_SECONDS: float = 60.0
DEFAULT_MAX_RETRIES: int = 2
DEFAULT_BASE_BACKOFF_SECONDS: float = 1.0
DEFAULT_MAX_BACKOFF_SECONDS: float = 10.0

_TIMESTAMP_RE = re.compile(r"(?:(?P<h>\d+):)?(?P<m>\d{2}):(?P<s>\d{2})[.,](?P<ms>\d{3})")
_CUE_LINE_RE = re.compile(
    r"^(?P<start>(?:\d+:)?\d{2}:\d{2}[.,]\d{3})\s*-->\s*"
    r"(?P<end>(?:\d+:)?\d{2}:\d{2}[.,]\d{3})"
)
_TAG_RE = re.compile(r"<[^>]+>")
_NON_CUE_BLOCK_PREFIXES: tuple[str, ...] = ("NOTE", "STYLE", "REGION")


def _validate_language(language: str) -> str:
    """Validate a caption language tag strictly at the adapter boundary.

    Unlike `IngestionMediaPreparer` (which skips captions and falls back to Whisper
    STT on unsupported lesson languages), calling `CaptionAdapter` directly with a
    disallowed or malformed selector (e.g. `all`, `live_chat`, shell metacharacters)
    must fail fast with `InvalidMediaError` before invoking `yt-dlp`.
    """
    if not language or not language.strip():
        return "en"
    normalized = normalize_caption_language(language)
    if normalized is None:
        raise InvalidMediaError("Unsupported caption language")
    return normalized


def _build_sub_langs_selector(lang: str) -> str:
    """Build a yt-dlp `--sub-langs` selector matching base and single-subtag regional variants.

    For example, `"en"` produces `"en,en-[^-]+"`, which matches `en`, `en-GB`, `en-US`,
    and `en-orig` (case-insensitively in yt-dlp) while excluding auto-translated tracks
    such as `en-en-GB` or `vi-en-GB`.
    """
    base_lang = lang.split("-", 1)[0]
    if lang == base_lang:
        return f"{base_lang},{base_lang}-[^-]+"
    return f"{lang},{base_lang},{base_lang}-[^-]+"


def _extract_vtt_language(path: Path) -> str | None:
    """Extract the subtitle language tag from a yt-dlp output filename like `sub.en-GB.vtt`."""
    name = path.name
    if not name.lower().endswith(".vtt"):
        return None
    stem = name[:-4]
    if stem.startswith("sub.") and len(stem) > 4:
        return stem[4:]
    return None


def _parse_timestamp_seconds(raw: str) -> float:
    match = _TIMESTAMP_RE.match(raw.strip())
    if not match:
        raise ValueError(f"Invalid VTT timestamp: {raw!r}")
    hours = int(match.group("h") or 0)
    minutes = int(match.group("m"))
    seconds = int(match.group("s"))
    millis = int(match.group("ms"))
    return hours * 3600.0 + minutes * 60.0 + seconds + millis / 1000.0


def _is_non_cue_block_header(line: str) -> bool:
    return any(
        line == prefix or line.startswith(f"{prefix} ") or line.startswith(f"{prefix}\t")
        for prefix in _NON_CUE_BLOCK_PREFIXES
    )


def _strip_rolling_overlap(previous_lines: list[str], current_lines: list[str]) -> list[str]:
    """Drop leading lines in `current_lines` that repeat trailing lines of `previous_lines`."""
    if not previous_lines or not current_lines:
        return current_lines
    max_overlap = min(len(previous_lines), len(current_lines))
    for overlap in range(max_overlap, 0, -1):
        if previous_lines[-overlap:] == current_lines[:overlap]:
            return current_lines[overlap:]
    return current_lines


def parse_vtt_captions(
    vtt_content: str,
    *,
    language: str = "en",
    is_auto_generated: bool = False,
) -> CaptionTrack:
    """Parse WebVTT subtitle content into a CaptionTrack."""
    lines = vtt_content.splitlines()
    segments: list[CaptionSegment] = []
    previous_cue_lines: list[str] = []
    idx = 0
    total = len(lines)

    while idx < total:
        line = lines[idx].strip()
        if not line:
            idx += 1
            continue

        if _is_non_cue_block_header(line):
            idx += 1
            while idx < total and lines[idx].strip():
                idx += 1
            continue

        cue_match = _CUE_LINE_RE.match(line)
        if not cue_match:
            idx += 1
            continue

        start_sec = _parse_timestamp_seconds(cue_match.group("start"))
        end_sec = _parse_timestamp_seconds(cue_match.group("end"))
        idx += 1

        raw_cue_lines: list[str] = []
        while idx < total and lines[idx].strip():
            stripped = _TAG_RE.sub("", lines[idx].strip())
            decoded = html.unescape(stripped).replace("\xa0", " ").strip()
            if decoded:
                raw_cue_lines.append(decoded)
            idx += 1

        if end_sec <= start_sec or not raw_cue_lines:
            continue

        effective_lines = (
            _strip_rolling_overlap(previous_cue_lines, raw_cue_lines)
            if is_auto_generated
            else raw_cue_lines
        )
        previous_cue_lines = raw_cue_lines

        full_text = " ".join(effective_lines).strip()
        if full_text and (not segments or segments[-1].text != full_text):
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
        allowed_extractors: tuple[str, ...] = DEFAULT_ALLOWED_EXTRACTORS,
        semaphore: asyncio.Semaphore | None = None,
        semaphore_factory: Callable[[], asyncio.Semaphore] | None = None,
        max_concurrency: int = DEFAULT_YTDLP_MAX_CONCURRENCY,
        queue_timeout_seconds: float | None = DEFAULT_YTDLP_QUEUE_TIMEOUT_SECONDS,
        reap_timeout_seconds: float = DEFAULT_REAP_TIMEOUT_SECONDS,
    ) -> None:
        self._ytdlp_bin = ytdlp_bin
        self._include_auto_captions = include_auto_captions
        self._runner = YtDlpSubprocessRunner(
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            base_backoff_seconds=base_backoff_seconds,
            max_backoff_seconds=max_backoff_seconds,
            error_cls=CaptionUnavailableError,
            unavailable_message="Caption fetcher is unavailable",
            timeout_message="Caption fetch timed out",
            failed_message="Unable to fetch remote captions",
            allowed_extractors=allowed_extractors,
            semaphore=semaphore,
            semaphore_factory=semaphore_factory,
            max_concurrency=max_concurrency,
            queue_timeout_seconds=queue_timeout_seconds,
            reap_timeout_seconds=reap_timeout_seconds,
        )

    @staticmethod
    def _select_vtt_file(tmp_root: Path, lang: str) -> Path | None:
        vtt_files = [path for path in tmp_root.glob("*.vtt") if path.is_file()]
        if not vtt_files:
            return None

        requested = lang.lower()
        base_lang = requested.split("-", 1)[0]

        def _priority(path: Path) -> tuple[int, str]:
            extracted = (_extract_vtt_language(path) or "").lower()
            if extracted == requested:
                rank = 0
            elif extracted == base_lang:
                rank = 1
            elif extracted == f"{base_lang}-orig":
                rank = 2
            elif (
                extracted.startswith(f"{base_lang}-") and "-" not in extracted[len(base_lang) + 1 :]
            ):
                rank = 3
            else:
                rank = 4
            return (rank, path.name.lower())

        return min(vtt_files, key=_priority)

    async def _fetch_track_with_flag(
        self,
        url: str,
        *,
        lang: str,
        sub_flag: str,
        is_auto_generated: bool,
    ) -> CaptionTrack | None:
        validate_remote_media_url(url)
        sub_langs_selector = _build_sub_langs_selector(lang)
        tmp_root: Path | None = None
        try:
            try:
                tmp_root = await create_temp_dir("captions-")
            except OSError as exc:
                logger.error("Failed to create temporary directory for captions: %s", exc)
                raise CaptionUnavailableError("Unable to fetch remote captions") from exc

            output_template = str(tmp_root / "sub.%(ext)s")
            await self._runner.run(
                self._ytdlp_bin,
                "--no-playlist",
                "--no-warnings",
                "--skip-download",
                sub_flag,
                "--sub-langs",
                sub_langs_selector,
                "--sub-format",
                "vtt",
                "-o",
                output_template,
                url=url,
            )

            vtt_path = await run_temp_io(tmp_root, self._select_vtt_file, tmp_root, lang)
            if vtt_path is None:
                return None

            resolved_lang = _extract_vtt_language(vtt_path) or lang
            raw_vtt = await run_temp_io(
                tmp_root,
                lambda p: p.read_text(encoding="utf-8", errors="replace"),
                vtt_path,
            )
        finally:
            if tmp_root is not None:
                await remove_temp_dir(tmp_root)

        track = parse_vtt_captions(
            raw_vtt,
            language=resolved_lang,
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
        validate_remote_media_url(url)
        lang = _validate_language(language)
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
