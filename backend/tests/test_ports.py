"""The shared ports must stay real abstractions.

This is the guard that keeps the Repository pattern honest: if someone turns a
port back into a plain class or a dataclass, these tests fail.
"""

import inspect
from abc import ABC

import pytest

from app.domain.ports import (
    AudioProcessorPort,
    BaseRepository,
    CachePort,
    CaptionPort,
    DownloaderPort,
    MediaFile,
    MediaMetadata,
    MediaSource,
    ScoringStrategy,
    TranscriberPort,
)
from app.domain.services.media_hash import compute_media_sha256
from tests.fakes.fake_media_source import FakeMediaSource

PORTS = [
    AudioProcessorPort,
    BaseRepository,
    CachePort,
    CaptionPort,
    DownloaderPort,
    MediaSource,
    ScoringStrategy,
    TranscriberPort,
]


@pytest.mark.parametrize("port", PORTS, ids=lambda p: p.__name__)
def test_port_is_abstract(port: type) -> None:
    assert issubclass(port, ABC)
    assert port.__abstractmethods__, f"{port.__name__} declares no abstract method"


@pytest.mark.parametrize("port", PORTS, ids=lambda p: p.__name__)
def test_port_cannot_be_instantiated(port: type) -> None:
    with pytest.raises(TypeError):
        port()


@pytest.mark.parametrize("port", PORTS, ids=lambda p: p.__name__)
def test_port_methods_are_async(port: type) -> None:
    for name in port.__abstractmethods__:
        member = getattr(port, name)
        if isinstance(member, property):
            # An abstract property describes state, not work: TranscriberPort
            # .fingerprint is a plain string and must not be awaited.
            continue
        assert inspect.iscoroutinefunction(member), f"{port.__name__}.{name} must be async"


class _MinimalSource(MediaSource):
    """A source that implements only the two abstract methods."""

    def __init__(self, buffer: bytes) -> None:
        self._buffer = buffer
        self.get_media_calls = 0

    async def get_media(self) -> MediaFile:
        self.get_media_calls += 1
        return MediaFile(buffer=self._buffer, mime_type="audio/mpeg", filename="a.mp3")

    async def get_metadata(self) -> MediaMetadata:
        return MediaMetadata(duration_seconds=1.0, size_bytes=len(self._buffer), format="mp3")


def test_compute_hash_is_not_abstract_so_no_adapter_has_to_write_it() -> None:
    """Issue 12: the port gained `compute_hash` without breaking any source.

    `YouTubeSource` and `PodcastSource` never had the method. Had it been
    declared abstract, both would have become uninstantiable.
    """
    assert "compute_hash" not in MediaSource.__abstractmethods__
    assert inspect.iscoroutinefunction(MediaSource.compute_hash)


async def test_port_default_hashes_the_media_bytes() -> None:
    """The inherited default agrees with the domain hash function."""
    payload = b"some audio bytes"
    source = _MinimalSource(payload)

    assert await source.compute_hash() == compute_media_sha256(payload)
    assert source.get_media_calls == 1


async def test_every_real_source_answers_compute_hash_the_same_way() -> None:
    """One contract, whichever adapter the caller happens to hold.

    `LocalFileSource` overrides the default with a streaming read; the point of
    the override is speed and memory, not a different digest.
    """
    payload = b"ID3\x04\x00\x00\x00\x00\x00\x00identical-bytes"
    expected = compute_media_sha256(payload)

    inherited = _MinimalSource(payload)
    fake = FakeMediaSource(buffer=payload)

    assert await inherited.compute_hash() == expected
    assert await fake.compute_hash() == expected


def test_fake_repository_satisfies_the_contract() -> None:
    """A use case can run against an in-memory double, with no database."""

    class FakeRepository(BaseRepository[str, int]):
        def __init__(self) -> None:
            self._rows: dict[int, str] = {}
            self._next_id = 1

        async def find_by_id(self, entity_id: int) -> str | None:
            return self._rows.get(entity_id)

        async def find_all(self) -> list[str]:
            return list(self._rows.values())

        async def save(self, entity: str) -> str:
            self._rows[self._next_id] = entity
            self._next_id += 1
            return entity

        async def update(self, entity_id: int, changes: dict[str, object]) -> str:
            self._rows[entity_id] = str(changes["value"])
            return self._rows[entity_id]

        async def delete(self, entity_id: int) -> None:
            self._rows.pop(entity_id, None)

    repo = FakeRepository()
    assert isinstance(repo, BaseRepository)


async def test_fake_repository_round_trip() -> None:
    class FakeRepository(BaseRepository[str, int]):
        def __init__(self) -> None:
            self._rows: dict[int, str] = {}

        async def find_by_id(self, entity_id: int) -> str | None:
            return self._rows.get(entity_id)

        async def find_all(self) -> list[str]:
            return list(self._rows.values())

        async def save(self, entity: str) -> str:
            self._rows[1] = entity
            return entity

        async def update(self, entity_id: int, changes: dict[str, object]) -> str:
            self._rows[entity_id] = str(changes["value"])
            return self._rows[entity_id]

        async def delete(self, entity_id: int) -> None:
            self._rows.pop(entity_id, None)

    repo = FakeRepository()
    await repo.save("lesson-1")

    assert await repo.find_by_id(1) == "lesson-1"
    assert await repo.find_all() == ["lesson-1"]

    await repo.delete(1)
    assert await repo.find_by_id(1) is None
