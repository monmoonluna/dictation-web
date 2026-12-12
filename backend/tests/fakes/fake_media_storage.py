"""In-memory fake MediaStoragePort for unit tests."""

from __future__ import annotations

from collections.abc import AsyncIterator

from app.application.ports.media_storage import MediaStoragePort, StoredMedia
from app.domain.exceptions import InvalidMediaError, MediaNotFoundError, MediaTooLargeError


class FakeMediaStorage(MediaStoragePort):
    """In-memory storage double enforcing the same size and non-empty rules."""

    def __init__(
        self,
        *,
        fail_delete_with: Exception | None = None,
        fail_open_with: Exception | None = None,
    ) -> None:
        self.files: dict[str, bytes] = {}
        self.saved_paths: list[str] = []
        self.deleted_paths: list[str] = []
        self.opened_paths: list[str] = []
        self._fail_delete_with = fail_delete_with
        self._fail_open_with = fail_open_with

    async def save_stream(
        self,
        relative_path: str,
        chunks: AsyncIterator[bytes],
        *,
        max_size_bytes: int,
    ) -> int:
        if max_size_bytes <= 0:
            raise ValueError("max_size_bytes must be a positive integer")

        buf = bytearray()
        async for chunk in chunks:
            if not chunk:
                continue
            if len(buf) + len(chunk) > max_size_bytes:
                raise MediaTooLargeError(f"Media file size exceeds limit ({max_size_bytes} bytes)")
            buf.extend(chunk)

        if not buf:
            raise InvalidMediaError("Media file cannot be empty")

        self.files[relative_path] = bytes(buf)
        self.saved_paths.append(relative_path)
        return len(buf)

    async def open_stream(self, relative_path: str) -> StoredMedia:
        self.opened_paths.append(relative_path)
        if self._fail_open_with is not None:
            raise self._fail_open_with
        content = self.files.get(relative_path)
        if content is None:
            raise MediaNotFoundError(f"Media file not found: {relative_path}")

        async def chunks() -> AsyncIterator[bytes]:
            # Two chunks when it can be split, so a test can tell a streaming
            # consumer from one that waits for the whole body.
            half = max(1, len(content) // 2)
            yield content[:half]
            if content[half:]:
                yield content[half:]

        return StoredMedia(
            chunks=chunks(),
            size_bytes=len(content),
            filename=relative_path.rsplit("/", 1)[-1],
        )

    async def delete(self, relative_path: str) -> None:
        self.deleted_paths.append(relative_path)
        if self._fail_delete_with is not None:
            raise self._fail_delete_with
        self.files.pop(relative_path, None)
