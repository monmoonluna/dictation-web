"""Local filesystem implementation of MediaStoragePort with atomic writes."""

from __future__ import annotations

import asyncio
import contextlib
import os
import stat as stat_module
import uuid
from collections.abc import AsyncIterator
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from app.application.ports.media_storage import MediaStoragePort, StoredMedia
from app.domain.exceptions import (
    InvalidMediaError,
    MediaNotFoundError,
    MediaTooLargeError,
    MediaUnreadableError,
)

_PATH_NOT_ALLOWED = "The media path is not allowed"
_READ_CHUNK_SIZE = 64 * 1024


class LocalMediaStorage(MediaStoragePort):
    """Stores uploaded media files inside a single resolved `media_root` directory."""

    def __init__(self, media_root: Path | str) -> None:
        self._media_root = Path(media_root).resolve()

    def _resolve_target(self, relative_path: str) -> Path:
        if (
            not relative_path
            or relative_path.startswith("/")
            or "\\" in relative_path
            or "\x00" in relative_path
        ):
            raise InvalidMediaError(_PATH_NOT_ALLOWED)

        posix = PurePosixPath(relative_path)
        if posix.is_absolute() or not posix.parts or any(p in {"", ".", ".."} for p in posix.parts):
            raise InvalidMediaError(_PATH_NOT_ALLOWED)

        target = (self._media_root / relative_path).resolve()
        if not target.is_relative_to(self._media_root) or target == self._media_root:
            raise InvalidMediaError(_PATH_NOT_ALLOWED)
        return target

    @staticmethod
    def _open_temp_file(target: Path) -> tuple[Path, BinaryIO]:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target.parent / f".{target.name}.{uuid.uuid4().hex}.tmp"
        handle = tmp_path.open("wb")
        return tmp_path, handle

    @staticmethod
    def _close_and_unlink(handle: BinaryIO | None, tmp_path: Path | None) -> None:
        try:
            if handle is not None:
                with contextlib.suppress(OSError):
                    handle.close()
        finally:
            if tmp_path is not None:
                with contextlib.suppress(OSError):
                    tmp_path.unlink(missing_ok=True)

    @staticmethod
    def _finalize_atomic(handle: BinaryIO, tmp_path: Path, target: Path) -> None:
        handle.flush()
        handle.close()
        os.replace(tmp_path, target)

    async def save_stream(
        self,
        relative_path: str,
        chunks: AsyncIterator[bytes],
        *,
        max_size_bytes: int,
    ) -> int:
        if max_size_bytes <= 0:
            raise ValueError("max_size_bytes must be a positive integer")

        target = self._resolve_target(relative_path)
        tmp_path: Path | None = None
        handle: BinaryIO | None = None
        total = 0

        try:
            tmp_path, handle = await asyncio.to_thread(self._open_temp_file, target)
            async for chunk in chunks:
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_size_bytes:
                    raise MediaTooLargeError(
                        f"Media file size exceeds limit ({max_size_bytes} bytes)"
                    )
                await asyncio.to_thread(handle.write, chunk)

            if total == 0:
                raise InvalidMediaError("Media file cannot be empty")

            await asyncio.to_thread(self._finalize_atomic, handle, tmp_path, target)
            handle = None
            tmp_path = None
            return total
        except BaseException:
            await asyncio.to_thread(self._close_and_unlink, handle, tmp_path)
            raise

    async def open_stream(self, relative_path: str) -> StoredMedia:
        """Open a stored file for reading, in chunks, off the event loop.

        `_resolve_target` is the same guard `save_stream` and `delete` use, so
        a path that could never have been written cannot be read either: no
        absolute path, no `..`, no backslash, no NUL, and the resolved result
        must still sit under `media_root` (which also rejects a symlink that
        points out of it).
        """
        target = self._resolve_target(relative_path)
        try:
            stat = await asyncio.to_thread(target.stat)
        except FileNotFoundError as error:
            raise MediaNotFoundError(f"Media file not found: {relative_path}") from error
        except OSError as error:
            raise MediaUnreadableError(f"Media file could not be read: {relative_path}") from error

        if not stat_module.S_ISREG(stat.st_mode):
            # A directory or a device under media_root is not media. Without
            # this, opening it would raise OSError from inside the generator,
            # after the response had already begun.
            raise MediaNotFoundError(f"Media file not found: {relative_path}")

        return StoredMedia(
            chunks=self._iter_file(target, relative_path),
            size_bytes=stat.st_size,
            filename=target.name,
        )

    async def _iter_file(self, target: Path, relative_path: str) -> AsyncIterator[bytes]:
        """Yield the file in chunks, closing the handle even if the client leaves.

        A reader that goes away mid-download makes the consumer close this
        generator, which raises `GeneratorExit` at the yield; `finally` is what
        returns the file handle in that case.
        """
        try:
            handle = await asyncio.to_thread(target.open, "rb")
        except FileNotFoundError as error:
            raise MediaNotFoundError(f"Media file not found: {relative_path}") from error
        except OSError as error:
            raise MediaUnreadableError(f"Media file could not be read: {relative_path}") from error
        try:
            while chunk := await asyncio.to_thread(handle.read, _READ_CHUNK_SIZE):
                yield chunk
        finally:
            await asyncio.to_thread(handle.close)

    async def delete(self, relative_path: str) -> None:
        target = self._resolve_target(relative_path)
        await asyncio.to_thread(target.unlink, missing_ok=True)
