"""Unit tests for LocalMediaStorage atomic writes, bounds, and path guards."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from app.domain.exceptions import InvalidMediaError, MediaTooLargeError
from app.infrastructure.storage.local_media_storage import LocalMediaStorage


async def _chunks(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


def _all_files(root: Path) -> list[Path]:
    return [path for path in root.rglob("*") if path.is_file()]


async def test_save_stream_writes_file_atomically_inside_owner_folder(tmp_path: Path) -> None:
    storage = LocalMediaStorage(tmp_path)
    relative_path = "owner-123/abcd1234.mp3"

    written = await storage.save_stream(
        relative_path,
        _chunks(b"ID3", b"\x04\x00", b"", b"audio-payload"),
        max_size_bytes=1024,
    )

    expected = b"ID3\x04\x00audio-payload"
    assert written == len(expected)
    target = tmp_path / relative_path
    assert target.read_bytes() == expected
    assert _all_files(tmp_path) == [target]


async def test_save_stream_allows_exact_max_size_boundary(tmp_path: Path) -> None:
    storage = LocalMediaStorage(tmp_path)
    payload = b"ID3" + b"x" * 13

    written = await storage.save_stream(
        "owner-1/exact.mp3",
        _chunks(payload[:5], payload[5:]),
        max_size_bytes=len(payload),
    )

    assert written == len(payload)
    assert (tmp_path / "owner-1/exact.mp3").read_bytes() == payload


async def test_save_stream_rejects_oversized_stream_and_leaves_no_temp_or_target_file(
    tmp_path: Path,
) -> None:
    storage = LocalMediaStorage(tmp_path)

    with pytest.raises(MediaTooLargeError):
        await storage.save_stream(
            "owner-1/too-big.mp3",
            _chunks(b"12345", b"67890", b"X"),
            max_size_bytes=10,
        )

    assert _all_files(tmp_path) == []


async def test_save_stream_rejects_empty_stream_and_leaves_no_file(tmp_path: Path) -> None:
    storage = LocalMediaStorage(tmp_path)

    with pytest.raises(InvalidMediaError, match="cannot be empty"):
        await storage.save_stream(
            "owner-1/empty.mp3",
            _chunks(b"", b""),
            max_size_bytes=1024,
        )

    assert _all_files(tmp_path) == []


async def test_save_stream_rejects_non_positive_max_size(tmp_path: Path) -> None:
    storage = LocalMediaStorage(tmp_path)

    with pytest.raises(ValueError, match="max_size_bytes"):
        await storage.save_stream("owner-1/a.mp3", _chunks(b"abc"), max_size_bytes=0)

    assert _all_files(tmp_path) == []


async def test_save_stream_cleans_up_temp_file_when_chunk_iterator_raises(tmp_path: Path) -> None:
    storage = LocalMediaStorage(tmp_path)

    async def failing_stream() -> AsyncIterator[bytes]:
        yield b"ID3\x04\x00"
        raise RuntimeError("client disconnected")

    with pytest.raises(RuntimeError, match="client disconnected"):
        await storage.save_stream("owner-1/broken.mp3", failing_stream(), max_size_bytes=1024)

    assert _all_files(tmp_path) == []


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        ".",
        "/etc/passwd",
        "../escape.mp3",
        "owner/../other/a.mp3",
        "owner\\a.mp3",
        "owner/a\x00.mp3",
    ],
)
async def test_save_stream_and_delete_reject_paths_escaping_media_root(
    tmp_path: Path,
    bad_path: str,
) -> None:
    storage = LocalMediaStorage(tmp_path)

    with pytest.raises(InvalidMediaError, match="The media path is not allowed"):
        await storage.save_stream(bad_path, _chunks(b"ID3\x04"), max_size_bytes=1024)

    with pytest.raises(InvalidMediaError, match="The media path is not allowed"):
        await storage.delete(bad_path)

    assert _all_files(tmp_path) == []


async def test_delete_removes_existing_file_and_is_idempotent(tmp_path: Path) -> None:
    storage = LocalMediaStorage(tmp_path)
    relative_path = "owner-1/sample.mp3"
    await storage.save_stream(relative_path, _chunks(b"ID3\x04\x00"), max_size_bytes=1024)
    assert (tmp_path / relative_path).exists()

    await storage.delete(relative_path)
    assert not (tmp_path / relative_path).exists()

    await storage.delete(relative_path)
    assert _all_files(tmp_path) == []


async def test_save_stream_unlinks_temp_file_and_preserves_original_error_when_close_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = LocalMediaStorage(tmp_path)

    class _FailingCloseWriter:
        def __init__(self, real_handle: object) -> None:
            self._real = real_handle

        def write(self, data: bytes) -> int:
            raise OSError("original write error")

        def flush(self) -> None:
            pass

        def close(self) -> None:
            self._real.close()  # type: ignore[attr-defined]
            raise OSError("close flush failed")

    original_open = LocalMediaStorage._open_temp_file

    def _open_wrapped(target: Path) -> tuple[Path, object]:
        tmp_file, real_handle = original_open(target)
        return tmp_file, _FailingCloseWriter(real_handle)

    monkeypatch.setattr(LocalMediaStorage, "_open_temp_file", staticmethod(_open_wrapped))

    with pytest.raises(OSError, match="original write error"):
        await storage.save_stream(
            "owner-1/disk-full.mp3", _chunks(b"ID3\x04\x00"), max_size_bytes=64
        )

    assert _all_files(tmp_path) == []
