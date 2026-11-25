"""Integration tests for the media ingestion flow (Use Case + FastAPI endpoints)."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.endpoints.ingestion import get_default_ingest_use_case
from app.application.factory import MediaSourceFactory
from app.application.use_cases.ingest_media import IngestMediaUseCase
from app.domain.services.ingestion_template import StandardMediaIngestion
from app.infrastructure.adapters.sources.local_file_source import LocalFileSource
from app.infrastructure.adapters.sources.youtube_source import YouTubeSource
from app.main import create_app
from tests.fakes.fake_audio_processor import FakeAudioProcessor
from tests.fakes.fake_downloader import FakeCaptionProvider, FakeDownloader

VALID_MP3_BYTES = b"ID3\x04\x00\x00\x00\x00\x00\x00integration-test-mp3"


def _build_test_use_case(*, with_captions: bool = True) -> IngestMediaUseCase:
    factory = MediaSourceFactory()
    factory.register("local", LocalFileSource)
    downloader = FakeDownloader(duration_seconds=75.0)
    captions = (
        FakeCaptionProvider.with_sample_english_track()
        if with_captions
        else FakeCaptionProvider(track=None)
    )
    factory.register(
        "youtube",
        lambda url: YouTubeSource(url, downloader, caption_port=captions),
    )
    pipeline = StandardMediaIngestion(FakeAudioProcessor(duration_seconds=75.0))
    return IngestMediaUseCase(factory, pipeline)


async def test_use_case_local_upload_and_hash_deduplication() -> None:
    use_case = _build_test_use_case()

    first = await use_case.ingest_local_file(
        content=VALID_MP3_BYTES,
        filename="lesson1.mp3",
        duration_seconds=30.0,
    )
    second = await use_case.ingest_local_file(
        content=VALID_MP3_BYTES,
        filename="duplicate_name.mp3",
        duration_seconds=30.0,
    )

    assert not first.is_duplicate
    assert first.requires_stt
    assert not first.has_captions

    assert second.is_duplicate
    assert second.job_id == first.job_id
    assert second.content_hash == first.content_hash


async def test_use_case_youtube_prefers_existing_captions_over_stt() -> None:
    use_case_with_caps = _build_test_use_case(with_captions=True)
    result = await use_case_with_caps.ingest_url(
        url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        kind="youtube",
    )

    assert result.has_captions
    assert not result.requires_stt
    assert result.captions is not None
    assert len(result.captions.segments) == 2

    use_case_no_caps = _build_test_use_case(with_captions=False)
    fallback = await use_case_no_caps.ingest_url(
        url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        kind="youtube",
    )

    assert not fallback.has_captions
    assert fallback.requires_stt


def test_api_ingest_upload_and_deduplication() -> None:
    app = create_app()
    use_case = _build_test_use_case()
    app.dependency_overrides[get_default_ingest_use_case] = lambda: use_case
    client = TestClient(app)

    resp1 = client.post(
        "/api/v1/ingestion/upload?filename=sample.mp3&duration_seconds=20",
        content=VALID_MP3_BYTES,
    )
    assert resp1.status_code == 202
    body1 = resp1.json()
    assert body1["source_kind"] == "local"
    assert body1["is_duplicate"] is False
    assert body1["requires_stt"] is True

    resp2 = client.post(
        "/api/v1/ingestion/upload?filename=again.mp3&duration_seconds=20",
        content=VALID_MP3_BYTES,
    )
    assert resp2.status_code == 202
    body2 = resp2.json()
    assert body2["is_duplicate"] is True
    assert body2["job_id"] == body1["job_id"]


def test_api_ingest_youtube_url_returns_captions() -> None:
    app = create_app()
    app.dependency_overrides[get_default_ingest_use_case] = lambda: _build_test_use_case(
        with_captions=True
    )
    client = TestClient(app)

    resp = client.post(
        "/api/v1/ingestion/url",
        json={
            "url": "https://youtu.be/dQw4w9WgXcQ",
            "kind": "youtube",
            "language": "en",
        },
    )
    assert resp.status_code == 202
    body = resp.json()
    assert body["has_captions"] is True
    assert body["requires_stt"] is False
    assert len(body["caption_segments"]) == 2


def test_api_maps_domain_errors_to_http_status_codes() -> None:
    app = create_app()
    app.dependency_overrides[get_default_ingest_use_case] = _build_test_use_case
    client = TestClient(app)

    bad_format = client.post(
        "/api/v1/ingestion/upload?filename=notes.txt",
        content=b"plain text",
    )
    assert bad_format.status_code == 415

    bad_url = client.post(
        "/api/v1/ingestion/url",
        json={"url": "https://example.com/not-youtube", "kind": "youtube"},
    )
    assert bad_url.status_code == 400

    unknown_kind = client.post(
        "/api/v1/ingestion/url",
        json={"url": "https://youtu.be/dQw4w9WgXcQ", "kind": "unknown_source"},
    )
    assert unknown_kind.status_code == 415
