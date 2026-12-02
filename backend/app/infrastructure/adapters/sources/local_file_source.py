"""Local file media source for uploaded audio/video files."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

from app.domain.exceptions import (
    InvalidMediaError,
    MediaNotFoundError,
    MediaTooLargeError,
    MediaUnreadableError,
    UnsupportedMediaFormatError,
)
from app.domain.ports.media_source import MediaFile, MediaMetadata, MediaSource
from app.domain.services.media_hash import compute_media_sha256

logger = logging.getLogger(__name__)

ALLOWED_MIME_TYPES: dict[str, str] = {
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "mp4": "video/mp4",
    "m4a": "audio/mp4",
}

_HEADER_READ_BYTES: int = 16


def _has_valid_magic_bytes(fmt: str, header: bytes) -> bool:
    """Verify that the file header matches the declared container format."""
    if fmt == "mp3":
        return header.startswith(b"ID3") or (
            len(header) >= 2 and header[0] == 0xFF and (header[1] & 0xE0) == 0xE0
        )
    if fmt == "wav":
        return len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WAVE"
    if fmt in {"mp4", "m4a"}:
        return len(header) >= 8 and header[4:8] == b"ftyp"
    return False


class _BoundedBinaryReader:
    """Wrap a binary stream to cap total bytes read without buffering the full file."""

    def __init__(self, stream: BinaryIO, max_size_bytes: int) -> None:
        self._stream = stream
        self._max_size_bytes = max_size_bytes
        self._bytes_read = 0

    def seekable(self) -> bool:
        return False

    def read(self, size: int = -1) -> bytes:
        remaining = self._max_size_bytes - self._bytes_read + 1
        to_read = remaining if size < 0 else min(size, remaining)
        chunk = self._stream.read(to_read)
        self._bytes_read += len(chunk)
        if self._bytes_read > self._max_size_bytes:
            raise MediaTooLargeError(
                f"Media file size exceeds limit ({self._max_size_bytes} bytes)"
            )
        return chunk


class LocalFileSource(MediaSource):
    """MediaSource adapter backed by a local file on disk or uploaded bytes."""

    def __init__(
        self,
        file_path: str | Path | None = None,
        *,
        max_size_bytes: int,
        content: bytes | None = None,
        filename: str | None = None,
        duration_seconds: float = 0.0,
        verify_signature: bool = True,
    ) -> None:
        if file_path is None and content is None:
            raise ValueError("Either file_path or content must be provided")
        if file_path is not None and content is not None:
            raise ValueError("Provide either file_path or content, not both")
        if max_size_bytes <= 0:
            raise ValueError("max_size_bytes must be a positive integer")
        if not math.isfinite(duration_seconds):
            raise ValueError("duration_seconds must be a finite number")
        if duration_seconds < 0:
            raise ValueError("duration_seconds cannot be negative")

        self._file_path: Path | None = Path(file_path) if file_path is not None else None
        self._content: bytes | None = content
        self._filename: str = (
            filename
            if filename is not None
            else (self._file_path.name if self._file_path is not None else "")
        )
        self._duration_seconds = float(duration_seconds)
        self._max_size_bytes = max_size_bytes
        self._verify_signature = verify_signature

    @property
    def filename(self) -> str:
        return self._filename

    def _require_file_path(self) -> Path:
        if self._file_path is None:
            raise InvalidMediaError("Local media file path is not configured")
        return self._file_path

    @contextlib.contextmanager
    def _guard_fs_errors(self, file_path: Path) -> Iterator[None]:
        try:
            yield
        except FileNotFoundError as exc:
            logger.warning("Media file not found: %s", file_path)
            raise MediaNotFoundError(f"Media file not found: '{self._filename}'") from exc
        except OSError as exc:
            logger.warning("Failed to read media file %s: %s", file_path, exc)
            raise MediaUnreadableError(f"Unable to read media file: '{self._filename}'") from exc

    def _validate_filename(self) -> str:
        name = self._filename
        if not name or "/" in name or "\\" in name or "\x00" in name or name in {".", ".."}:
            raise InvalidMediaError("Invalid media filename")
        return name

    def _extract_format(self) -> str:
        name = self._validate_filename()
        if "." not in name:
            raise UnsupportedMediaFormatError("File must have a valid extension")
        stem, ext = name.rsplit(".", 1)
        if not stem.strip():
            raise InvalidMediaError("Invalid media filename")
        ext = ext.strip().lower()
        if ext not in ALLOWED_MIME_TYPES:
            allowed = ", ".join(sorted(ALLOWED_MIME_TYPES))
            raise UnsupportedMediaFormatError(
                f"Unsupported media format '{ext}'. Allowed formats: {allowed}"
            )
        return ext

    def _validate_sync(self) -> tuple[str, int, bytes]:
        """Validate existence, size, extension, and header signature."""
        fmt = self._extract_format()

        if self._content is not None:
            size_bytes = len(self._content)
            header = self._content[:_HEADER_READ_BYTES]
        else:
            file_path = self._require_file_path()
            with self._guard_fs_errors(file_path):
                if not file_path.exists() or not file_path.is_file():
                    logger.warning("Media file not found: %s", file_path)
                    raise MediaNotFoundError(f"Media file not found: '{self._filename}'")
                size_bytes = file_path.stat().st_size
                with file_path.open("rb") as f:
                    header = f.read(_HEADER_READ_BYTES)

        if size_bytes == 0:
            raise InvalidMediaError("Media file cannot be empty")
        if size_bytes > self._max_size_bytes:
            raise MediaTooLargeError(
                f"Media file size ({size_bytes} bytes) exceeds limit ({self._max_size_bytes} bytes)"
            )
        if self._verify_signature and not _has_valid_magic_bytes(fmt, header):
            raise UnsupportedMediaFormatError(f"File header does not match declared format '{fmt}'")

        return fmt, size_bytes, header

    def _read_bytes_sync(self) -> tuple[str, bytes]:
        fmt, _, _ = self._validate_sync()
        if self._content is not None:
            return fmt, self._content
        file_path = self._require_file_path()
        with self._guard_fs_errors(file_path), file_path.open("rb") as f:
            data = f.read(self._max_size_bytes + 1)
        if len(data) > self._max_size_bytes:
            raise MediaTooLargeError(
                f"Media file size exceeds limit ({self._max_size_bytes} bytes)"
            )
        return fmt, data

    def _compute_hash_sync(self) -> str:
        self._validate_sync()
        if self._content is not None:
            return compute_media_sha256(self._content)
        file_path = self._require_file_path()
        with self._guard_fs_errors(file_path), file_path.open("rb") as f:
            bounded = _BoundedBinaryReader(f, self._max_size_bytes)
            return compute_media_sha256(bounded)  # type: ignore[arg-type]

    async def get_media(self) -> MediaFile:
        """Read and validate the local media file."""
        fmt, data = await asyncio.to_thread(self._read_bytes_sync)
        return MediaFile(
            buffer=data,
            mime_type=ALLOWED_MIME_TYPES[fmt],
            filename=self._filename,
        )

    async def get_metadata(self) -> MediaMetadata:
        """Return validated duration, size, and container format."""
        fmt, size_bytes, _ = await asyncio.to_thread(self._validate_sync)
        return MediaMetadata(
            duration_seconds=self._duration_seconds,
            size_bytes=size_bytes,
            format=fmt,
        )

    async def compute_hash(self) -> str:
        """Adapter utility (not part of the MediaSource port) to hash the media file."""
        return await asyncio.to_thread(self._compute_hash_sync)
