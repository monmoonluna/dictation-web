"""API tests for POST /api/v1/lessons/upload (multipart one-step upload)."""

from __future__ import annotations

import json
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.api.dependencies.auth import get_current_user
from app.api.dependencies.jobs import get_unit_of_work
from app.api.dependencies.lessons import get_upload_lesson
from app.api.dependencies.transcription import get_lesson_repository
from app.api.endpoints.lessons import UPLOAD_MULTIPART_OVERHEAD_BYTES
from app.container import get_media_storage, get_settings
from app.domain.entities.lesson import Lesson
from app.domain.entities.user import User
from app.domain.value_objects.email import Email
from app.domain.value_objects.password_hash import PasswordHash
from app.domain.value_objects.role import Role
from app.infrastructure.config.settings import Settings
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.memory.in_memory_unit_of_work import InMemoryUnitOfWork
from app.infrastructure.storage.local_media_storage import LocalMediaStorage
from app.main import create_app

OWNER_ID = uuid.uuid4()
HASH = PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$" + "x" * 60)

VALID_MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00valid-mp3-audio-payload"
VALID_M4A = b"\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00M4A mp42"


def _a_user(user_id: uuid.UUID = OWNER_ID) -> User:
    return User(
        id=user_id,
        email=Email(f"{user_id.hex[:8]}@example.com"),
        password_hash=HASH,
        full_name="Uploader",
        is_active=True,
        role=Role.USER,
    )


def _test_settings(tmp_path: Path, max_upload_size_mb: int = 50) -> Settings:
    return Settings(
        database_url="postgresql+asyncpg://unused:unused@localhost:5432/unused",
        media_storage_path=str(tmp_path),
        max_upload_size_mb=max_upload_size_mb,
    )


def _all_files(root: Path) -> list[Path]:
    return [path for path in root.rglob("*") if path.is_file()]


def _client_for(
    repository: InMemoryLessonRepository,
    tmp_path: Path,
    *,
    uow: InMemoryUnitOfWork | None = None,
    max_upload_size_mb: int = 50,
    authenticated: bool = True,
    raise_server_exceptions: bool = True,
) -> TestClient:
    app = create_app()
    settings = _test_settings(tmp_path, max_upload_size_mb=max_upload_size_mb)
    active_uow = uow if uow is not None else InMemoryUnitOfWork()
    app.dependency_overrides[get_lesson_repository] = lambda: repository
    app.dependency_overrides[get_unit_of_work] = lambda: active_uow
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_media_storage] = lambda: LocalMediaStorage(tmp_path)
    if authenticated:
        app.dependency_overrides[get_current_user] = lambda: _a_user()
    return TestClient(app, raise_server_exceptions=raise_server_exceptions)


class _FailingSaveRepository(InMemoryLessonRepository):
    async def save(self, entity: Lesson) -> Lesson:
        raise RuntimeError("database write failed")


class _FailingCommitUnitOfWork(InMemoryUnitOfWork):
    async def commit(self) -> None:
        raise RuntimeError("database commit failed")


def test_upload_creates_draft_lesson_and_stores_file_with_all_fields(tmp_path: Path) -> None:
    repo = InMemoryLessonRepository()
    uow = InMemoryUnitOfWork()
    client = _client_for(repo, tmp_path, uow=uow)

    response = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("daily_talk.mp3", VALID_MP3, "audio/mpeg")},
        data={
            "title": "Daily Talk",
            "language": "vi",
            "level": "B1",
            "tags": ["news", "ielts"],
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["owner_id"] == str(OWNER_ID)
    assert body["title"] == "Daily Talk"
    assert body["source_type"] == "local_file"
    assert body["status"] == "draft"
    assert body["language"] == "vi"
    assert body["level"] == "B1"
    assert body["tags"] == ["news", "ielts"]
    assert body["media_path"].startswith(f"{OWNER_ID}/")
    assert body["media_path"].endswith(".mp3")
    assert (tmp_path / body["media_path"]).read_bytes() == VALID_MP3
    assert uow.commits == 1


def test_upload_uses_defaults_when_optional_fields_and_tags_omitted(tmp_path: Path) -> None:
    repo = InMemoryLessonRepository()
    client = _client_for(repo, tmp_path)

    response = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("clip.mp3", VALID_MP3, "audio/mpeg")},
        data={"title": "Minimal Upload"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["language"] == "en"
    assert body["level"] is None
    assert body["tags"] == []
    assert (tmp_path / body["media_path"]).read_bytes() == VALID_MP3


def test_upload_accepts_valid_media_with_octet_stream_content_type(tmp_path: Path) -> None:
    repo = InMemoryLessonRepository()
    client = _client_for(repo, tmp_path)

    response = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("voice.m4a", VALID_M4A, "application/octet-stream")},
        data={"title": "Voice Memo"},
    )

    assert response.status_code == 201
    assert response.json()["media_path"].endswith(".m4a")


def test_upload_requires_authentication(tmp_path: Path) -> None:
    repo = InMemoryLessonRepository()
    client = _client_for(repo, tmp_path, authenticated=False)

    response = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("talk.mp3", VALID_MP3, "audio/mpeg")},
        data={"title": "No Auth"},
    )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "INVALID_TOKEN"
    assert _all_files(tmp_path) == []


def test_upload_rejects_empty_file_with_400(tmp_path: Path) -> None:
    repo = InMemoryLessonRepository()
    client = _client_for(repo, tmp_path)

    response = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("empty.mp3", b"", "audio/mpeg")},
        data={"title": "Empty Audio"},
    )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_MEDIA"
    assert _all_files(tmp_path) == []


@pytest.mark.parametrize("filename", ["../evil.mp3", ".mp3", "sub/talk.mp3"])
def test_upload_rejects_unsafe_filenames_with_400(tmp_path: Path, filename: str) -> None:
    repo = InMemoryLessonRepository()
    client = _client_for(repo, tmp_path)

    response = client.post(
        "/api/v1/lessons/upload",
        files={"file": (filename, VALID_MP3, "audio/mpeg")},
        data={"title": "Bad Filename"},
    )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_MEDIA"
    assert _all_files(tmp_path) == []


def test_upload_rejects_blank_title_with_400(tmp_path: Path) -> None:
    repo = InMemoryLessonRepository()
    client = _client_for(repo, tmp_path)

    response = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("talk.mp3", VALID_MP3, "audio/mpeg")},
        data={"title": "   "},
    )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_LESSON"
    assert _all_files(tmp_path) == []


def test_upload_enforces_exact_max_upload_size_mb_boundary(tmp_path: Path) -> None:
    repo = InMemoryLessonRepository()
    client = _client_for(repo, tmp_path, max_upload_size_mb=1)
    one_mib = 1024 * 1024

    exact_payload = VALID_MP3 + b"\x00" * (one_mib - len(VALID_MP3))
    ok_response = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("exact.mp3", exact_payload, "audio/mpeg")},
        data={"title": "Exact Limit"},
    )
    assert ok_response.status_code == 201
    saved_path = tmp_path / ok_response.json()["media_path"]
    assert saved_path.stat().st_size == one_mib

    oversized_payload = exact_payload + b"\x00"
    too_big_response = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("too_big.mp3", oversized_payload, "audio/mpeg")},
        data={"title": "Over Limit"},
    )
    assert too_big_response.status_code == 413
    assert too_big_response.json()["detail"]["code"] == "MEDIA_TOO_LARGE"
    assert _all_files(tmp_path) == [saved_path]


@pytest.mark.parametrize(
    ("filename", "payload", "content_type"),
    [
        ("notes.txt", VALID_MP3, "text/plain"),
        ("spoofed.mp3", b"this is plain text, not an mp3 file", "audio/mpeg"),
    ],
)
def test_upload_rejects_unsupported_extension_and_spoofed_magic_bytes_with_415(
    tmp_path: Path,
    filename: str,
    payload: bytes,
    content_type: str,
) -> None:
    repo = InMemoryLessonRepository()
    client = _client_for(repo, tmp_path)

    response = client.post(
        "/api/v1/lessons/upload",
        files={"file": (filename, payload, content_type)},
        data={"title": "Unsupported"},
    )

    assert response.status_code == 415
    assert response.json()["detail"]["code"] == "UNSUPPORTED_MEDIA_FORMAT"
    assert _all_files(tmp_path) == []


def test_upload_rejects_missing_file_with_422(tmp_path: Path) -> None:
    client = _client_for(InMemoryLessonRepository(), tmp_path)

    response = client.post("/api/v1/lessons/upload", data={"title": "No File"})

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "VALIDATION_ERROR"
    assert detail["fields"]


def test_upload_rejects_missing_title_with_422(tmp_path: Path) -> None:
    client = _client_for(InMemoryLessonRepository(), tmp_path)

    response = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("talk.mp3", VALID_MP3, "audio/mpeg")},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "VALIDATION_ERROR"
    assert _all_files(tmp_path) == []


def test_upload_rejects_nul_in_title_with_422(tmp_path: Path) -> None:
    client = _client_for(InMemoryLessonRepository(), tmp_path)

    response = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("talk.mp3", VALID_MP3, "audio/mpeg")},
        data={"title": "bad\x00title"},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "VALIDATION_ERROR"
    assert _all_files(tmp_path) == []


def test_upload_rejects_empty_tag_and_too_many_tags_with_422(tmp_path: Path) -> None:
    client = _client_for(InMemoryLessonRepository(), tmp_path)

    empty_tag_response = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("talk.mp3", VALID_MP3, "audio/mpeg")},
        data={"title": "Empty Tag", "tags": [""]},
    )
    assert empty_tag_response.status_code == 422
    assert empty_tag_response.json()["detail"]["code"] == "VALIDATION_ERROR"

    too_many_tags_response = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("talk.mp3", VALID_MP3, "audio/mpeg")},
        data={"title": "Too Many Tags", "tags": [f"tag-{i}" for i in range(11)]},
    )
    assert too_many_tags_response.status_code == 422
    assert too_many_tags_response.json()["detail"]["code"] == "VALIDATION_ERROR"
    assert _all_files(tmp_path) == []


def test_upload_deletes_written_file_when_repository_save_fails(tmp_path: Path) -> None:
    uow = InMemoryUnitOfWork()
    client = _client_for(
        _FailingSaveRepository(),
        tmp_path,
        uow=uow,
        raise_server_exceptions=False,
    )

    response = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("talk.mp3", VALID_MP3, "audio/mpeg")},
        data={"title": "Repo Fails"},
    )

    assert response.status_code == 500
    body = response.json()
    assert body["detail"]["code"] == "INTERNAL_ERROR"
    assert str(tmp_path) not in body["detail"]["message"]
    assert _all_files(tmp_path) == []
    assert uow.rollbacks == 1


def test_upload_deletes_written_file_when_uow_commit_fails(tmp_path: Path) -> None:
    uow = _FailingCommitUnitOfWork()
    client = _client_for(
        InMemoryLessonRepository(),
        tmp_path,
        uow=uow,
        raise_server_exceptions=False,
    )

    response = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("talk.mp3", VALID_MP3, "audio/mpeg")},
        data={"title": "Commit Fails"},
    )

    assert response.status_code == 500
    assert response.json()["detail"]["code"] == "INTERNAL_ERROR"
    assert _all_files(tmp_path) == []
    assert uow.rollbacks == 1


def test_upload_rejects_oversized_content_length_before_parsing_multipart_form(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FastAPI parses `request.form()` before `Depends()`, so the guard must run earlier."""
    repo = InMemoryLessonRepository()
    client = _client_for(repo, tmp_path, max_upload_size_mb=1)
    form_called = False

    async def _forbid_form(self: Request, *args: object, **kwargs: object) -> object:
        nonlocal form_called
        form_called = True
        raise AssertionError("request.form() must not run when Content-Length exceeds upload limit")

    monkeypatch.setattr(Request, "form", _forbid_form)

    one_mib = 1024 * 1024
    oversized_body = VALID_MP3 + b"\x00" * (one_mib + UPLOAD_MULTIPART_OVERHEAD_BYTES + 1)
    response = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("huge.mp3", oversized_body, "audio/mpeg")},
        data={"title": "Too Huge"},
    )

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "MEDIA_TOO_LARGE"
    assert form_called is False
    assert _all_files(tmp_path) == []


def test_upload_allows_exact_max_size_file_with_full_metadata_within_overhead_allowance(
    tmp_path: Path,
) -> None:
    repo = InMemoryLessonRepository()
    client = _client_for(repo, tmp_path, max_upload_size_mb=1)
    one_mib = 1024 * 1024
    exact_payload = VALID_MP3 + b"\x00" * (one_mib - len(VALID_MP3))

    response = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("exact_with_meta.mp3", exact_payload, "audio/mpeg")},
        data={
            "title": "T" * 200,
            "language": "en",
            "level": "C1",
            "tags": [f"tag-{i}-" + "x" * 40 for i in range(10)],
        },
    )

    assert response.status_code == 201
    assert (tmp_path / response.json()["media_path"]).stat().st_size == one_mib


def _build_multipart_body(
    *,
    boundary: str,
    title: str,
    filename: str,
    payload: bytes,
) -> bytes:
    return (
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="title"\r\n\r\n'
            f"{title}\r\n"
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: audio/mpeg\r\n\r\n"
        ).encode()
        + payload
        + f"\r\n--{boundary}--\r\n".encode()
    )


async def test_upload_rejects_chunked_stream_without_content_length_before_endpoint_runs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Chunked uploads omit Content-Length; bounded receive must abort with 413 mid-stream."""
    repo = InMemoryLessonRepository()
    app = create_app()
    settings = _test_settings(tmp_path, max_upload_size_mb=1)
    app.dependency_overrides[get_lesson_repository] = lambda: repo
    app.dependency_overrides[get_unit_of_work] = InMemoryUnitOfWork
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_media_storage] = lambda: LocalMediaStorage(tmp_path)
    app.dependency_overrides[get_current_user] = lambda: _a_user()

    endpoint_called = False

    class _ForbidUploadUseCase:
        async def execute(self, command: object) -> object:
            nonlocal endpoint_called
            endpoint_called = True
            raise AssertionError("upload_lesson endpoint must not run on oversized chunked body")

    app.dependency_overrides[get_upload_lesson] = _ForbidUploadUseCase

    isolated_tmp = tmp_path / "starlette_tmp"
    isolated_tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(isolated_tmp))

    boundary = "chunkedboundary123"
    one_mib = 1024 * 1024
    # Larger than 1 MiB + 64 KiB overhead + extra tail chunks so we prove ASGI
    # `receive()` stops early rather than spooling the remaining chunks to /tmp.
    payload = VALID_MP3 + b"\x00" * (one_mib + UPLOAD_MULTIPART_OVERHEAD_BYTES + 256 * 1024)
    raw_body = _build_multipart_body(
        boundary=boundary,
        title="Chunked Too Big",
        filename="chunked.mp3",
        payload=payload,
    )

    chunk_size = 32 * 1024
    chunks = [raw_body[i : i + chunk_size] for i in range(0, len(raw_body), chunk_size)]
    consumed = 0

    async def receive() -> dict[str, object]:
        nonlocal consumed
        if consumed >= len(chunks):
            return {"type": "http.request", "body": b"", "more_body": False}
        part = chunks[consumed]
        consumed += 1
        return {
            "type": "http.request",
            "body": part,
            "more_body": consumed < len(chunks),
        }

    status_code = 0
    response_body = bytearray()

    async def send(message: dict[str, object]) -> None:
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = int(message["status"])  # type: ignore[arg-type]
        elif message["type"] == "http.response.body":
            response_body.extend(message.get("body", b""))  # type: ignore[arg-type]

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/v1/lessons/upload",
        "raw_path": b"/api/v1/lessons/upload",
        "query_string": b"",
        "headers": [
            (b"content-type", f"multipart/form-data; boundary={boundary}".encode()),
            (b"transfer-encoding", b"chunked"),
        ],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }

    await app(scope, receive, send)

    assert status_code == 413
    assert json.loads(response_body)["detail"]["code"] == "MEDIA_TOO_LARGE"
    assert endpoint_called is False
    assert consumed < len(chunks)
    assert list(isolated_tmp.iterdir()) == []
    assert _all_files(tmp_path) == []


def test_upload_rejects_spoofed_small_content_length_before_endpoint_runs(
    tmp_path: Path,
) -> None:
    """A forged small Content-Length header must not bypass the bounded receive guard."""
    repo = InMemoryLessonRepository()
    app = create_app()
    settings = _test_settings(tmp_path, max_upload_size_mb=1)
    app.dependency_overrides[get_lesson_repository] = lambda: repo
    app.dependency_overrides[get_unit_of_work] = InMemoryUnitOfWork
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_media_storage] = lambda: LocalMediaStorage(tmp_path)
    app.dependency_overrides[get_current_user] = lambda: _a_user()

    class _ForbidUploadUseCase:
        async def execute(self, command: object) -> object:
            raise AssertionError("upload_lesson endpoint must not run on spoofed Content-Length")

    app.dependency_overrides[get_upload_lesson] = _ForbidUploadUseCase

    boundary = "spoofboundary456"
    one_mib = 1024 * 1024
    payload = VALID_MP3 + b"\x00" * (one_mib + UPLOAD_MULTIPART_OVERHEAD_BYTES + 128 * 1024)
    raw_body = _build_multipart_body(
        boundary=boundary,
        title="Spoofed Header",
        filename="spoofed.mp3",
        payload=payload,
    )

    def _chunk_stream() -> Iterator[bytes]:
        for offset in range(0, len(raw_body), 32 * 1024):
            yield raw_body[offset : offset + 32 * 1024]

    client = TestClient(app)
    response = client.post(
        "/api/v1/lessons/upload",
        content=_chunk_stream(),
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": "128",
        },
    )

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "MEDIA_TOO_LARGE"
    assert _all_files(tmp_path) == []


def test_upload_accepts_valid_chunked_stream_without_content_length(tmp_path: Path) -> None:
    repo = InMemoryLessonRepository()
    client = _client_for(repo, tmp_path, max_upload_size_mb=1)
    boundary = "validchunked789"
    raw_body = _build_multipart_body(
        boundary=boundary,
        title="Valid Chunked Upload",
        filename="stream.mp3",
        payload=VALID_MP3,
    )

    def _chunk_stream() -> Iterator[bytes]:
        for offset in range(0, len(raw_body), 16):
            yield raw_body[offset : offset + 16]

    response = client.post(
        "/api/v1/lessons/upload",
        content=_chunk_stream(),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["title"] == "Valid Chunked Upload"
    assert (tmp_path / body["media_path"]).read_bytes() == VALID_MP3


def test_an_uploaded_file_can_be_played_back_through_the_media_route(tmp_path: Path) -> None:
    """Upload, then fetch the audio back: the one test that joins both halves.

    Everything else about this path is unit-tested on either side of a fake, so
    this is the only place a disagreement between `issue_local_media_path` (what
    upload writes) and `_resolve_target` (what the media route reads) would show
    up. Real `LocalMediaStorage`, real files under `tmp_path`.
    """
    repo = InMemoryLessonRepository()
    client = _client_for(repo, tmp_path)

    created = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("daily_talk.mp3", VALID_MP3, "audio/mpeg")},
        data={"title": "Daily Talk", "language": "en"},
    )
    assert created.status_code == 201
    audio_url = created.json()["audio_url"]

    played = client.get(audio_url)

    assert played.status_code == 200
    assert played.content == VALID_MP3, "the bytes that come back must be the bytes sent in"
    assert played.headers["content-type"] == "audio/mpeg"
    assert played.headers["content-length"] == str(len(VALID_MP3))


def test_the_upload_response_already_carries_a_working_audio_url(tmp_path: Path) -> None:
    """E can play a lesson straight after upload, without re-reading it."""
    repo = InMemoryLessonRepository()
    client = _client_for(repo, tmp_path)

    body = client.post(
        "/api/v1/lessons/upload",
        files={"file": ("a.mp3", VALID_MP3, "audio/mpeg")},
        data={"title": "A", "language": "en"},
    ).json()

    assert body["audio_url"] == f"/api/v1/lessons/{body['id']}/media"
