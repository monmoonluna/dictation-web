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
)
from app.domain.ports.media_source import (
    ALLOWED_MEDIA_MIME_TYPES,
    MediaFile,
    MediaMetadata,
    MediaSource,
)
from app.domain.services.media_hash import compute_media_sha256
from app.domain.services.media_validation import (
    HEADER_READ_BYTES,
    extract_media_format,
    validate_media_filename,
    validate_media_magic_bytes,
)

logger = logging.getLogger(__name__)

ALLOWED_MIME_TYPES = ALLOWED_MEDIA_MIME_TYPES

_HEADER_READ_BYTES: int = HEADER_READ_BYTES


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
        return validate_media_filename(self._filename)

    def _extract_format(self) -> str:
        return extract_media_format(self._filename)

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
        if self._verify_signature:
            validate_media_magic_bytes(fmt, header)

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
        """Hash the file without reading all of it into memory.

        Overrides the port's default, which hashes `get_media().buffer`: a
        local file can be streamed in chunks through a bounded reader, so a
        50 MB upload is hashed without a 50 MB copy. Same digest either way.
        """
        return await asyncio.to_thread(self._compute_hash_sync)
