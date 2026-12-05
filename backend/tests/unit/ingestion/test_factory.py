"""Unit tests for MediaSourceFactory."""

from __future__ import annotations

import asyncio

import pytest

from app.application.factory import MediaSourceFactory
from app.container import get_media_source_factory
from app.domain.exceptions import MediaTooLargeError, UnsupportedSourceError
from app.domain.ports.media_source import MediaSource
from app.domain.value_objects.source_type import SourceType
from app.infrastructure.adapters.sources.local_file_source import LocalFileSource
from app.infrastructure.adapters.sources.podcast_source import PodcastSource
from app.infrastructure.config.settings import Settings
from tests.fakes.fake_media_source import FakeMediaSource


def test_register_and_create_media_source(max_size_bytes: int) -> None:
    factory = MediaSourceFactory()
    factory.register("fake", FakeMediaSource)
    factory.register(f"  {SourceType.LOCAL_FILE.upper()} ", LocalFileSource)

    assert factory.is_registered("FAKE")
    assert factory.is_registered(SourceType.LOCAL_FILE)
    assert not factory.is_registered(SourceType.YOUTUBE)
    assert factory.kinds() == ["fake", SourceType.LOCAL_FILE.value]

    fake_source = factory.create("FAKE", filename="lesson.mp3")
    local_source = factory.create(
        SourceType.LOCAL_FILE,
        content=b"ID3\x04\x00\x00\x00\x00\x00\x00hello",
        filename="upload.mp3",
        max_size_bytes=max_size_bytes,
    )

    assert isinstance(fake_source, MediaSource)
    assert isinstance(local_source, MediaSource)


@pytest.mark.parametrize("empty_kind", ["", "   ", "\t\n"])
def test_register_rejects_empty_kind(empty_kind: str) -> None:
    factory = MediaSourceFactory()
    with pytest.raises(ValueError, match="cannot be empty"):
        factory.register(empty_kind, FakeMediaSource)


def test_register_rejects_non_callable_builder() -> None:
    factory = MediaSourceFactory()
    with pytest.raises(TypeError, match="must be callable"):
        factory.register("fake", "not-a-callable")  # type: ignore[arg-type]


def test_register_rejects_duplicate_kind() -> None:
    factory = MediaSourceFactory()
    factory.register("fake", FakeMediaSource)

    with pytest.raises(ValueError, match="already registered"):
        factory.register("FAKE", FakeMediaSource)


def test_create_raises_unsupported_source_error_for_unknown_kind() -> None:
    factory = MediaSourceFactory()
    factory.register("local", LocalFileSource)

    with pytest.raises(UnsupportedSourceError, match="Supported kinds: local"):
        factory.create("podcast")


def test_container_wires_local_file_source_with_configured_upload_limit() -> None:
    one_mib = 1024 * 1024
    settings = Settings(
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
        max_upload_size_mb=1,
    )
    factory = get_media_source_factory(settings)

    assert factory.is_registered(SourceType.LOCAL_FILE)

    at_limit_payload = b"ID3" + b"\x00" * (one_mib - 3)
    at_limit_source = factory.create(
        SourceType.LOCAL_FILE,
        content=at_limit_payload,
        filename="exact.mp3",
    )
    metadata = asyncio.run(at_limit_source.get_metadata())
    assert metadata.size_bytes == one_mib

    over_limit_source = factory.create(
        SourceType.LOCAL_FILE,
        content=at_limit_payload + b"\x00",
        filename="too-big.mp3",
    )
    with pytest.raises(MediaTooLargeError, match="exceeds limit"):
        asyncio.run(over_limit_source.get_metadata())


def test_container_wires_podcast_source_with_configured_upload_limit() -> None:
    one_mib = 1024 * 1024
    settings = Settings(
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
        max_upload_size_mb=1,
    )
    factory = get_media_source_factory(settings)

    assert factory.is_registered(SourceType.PODCAST)

    source = factory.create(SourceType.PODCAST, "https://feeds.example.com/show.xml")
    assert isinstance(source, PodcastSource)
    assert source.url == "https://feeds.example.com/show.xml"
    assert source._max_size_bytes == one_mib
