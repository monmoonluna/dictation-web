"""GET /lessons/{id}/media -- the audio the practice player actually plays.

Before this route existed the frontend had no audio to fetch, so the player
fell back to reading the sentence aloud with browser speech synthesis: the
learner heard the answer recited instead of the recording. These tests pin the
two things that were easy to get wrong.

**Who may fetch it.** Exactly who may read the lesson, no looser: bytes
reachable by a rule weaker than their metadata is the whole bug class here.
A stranger's private lesson is **404, not 403**, same as `GET /lessons/{id}`.

**Whose folder it is in.** The *owner's*. A public lesson is served to
strangers and its file still sits under `<media_root>/<owner_id>/`, so
validating the path against the caller would make every public lesson 400.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_audit_log, get_current_user
from app.api.dependencies.jobs import get_unit_of_work
from app.api.dependencies.transcription import get_lesson_repository
from app.container import get_media_storage
from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.entities.user import User
from app.domain.exceptions import MediaUnreadableError
from app.domain.services.media_source_guard import (
    fetched_media_path,
    issue_local_media_path,
)
from app.domain.value_objects.email import Email
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.domain.value_objects.password_hash import PasswordHash
from app.domain.value_objects.role import Role
from app.infrastructure.memory.in_memory_audit_log import InMemoryAuditLog
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.memory.in_memory_unit_of_work import InMemoryUnitOfWork
from app.main import create_app
from tests.fakes.fake_media_storage import FakeMediaStorage

OWNER_ID = uuid.uuid4()
STRANGER_ID = uuid.uuid4()
ADMIN_ID = uuid.uuid4()

HASH = PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$" + "x" * 60)
AUDIO = b"ID3\x04\x00\x00\x00\x00\x00\x00actual-audio-bytes-here"


def a_user(user_id: uuid.UUID, role: Role = Role.USER) -> User:
    return User(
        id=user_id,
        email=Email(f"{user_id.hex[:8]}@example.com"),
        password_hash=HASH,
        full_name="Someone",
        is_active=True,
        role=role,
    )


def a_local_lesson(
    owner_id: uuid.UUID = OWNER_ID,
    *,
    visibility: LessonVisibility = LessonVisibility.PRIVATE,
    extension: str = "mp3",
    media_path: str | None = None,
) -> Lesson:
    """A `ready` local_file lesson whose media_path is one the server could issue."""
    lesson = Lesson.create(
        owner_id=owner_id,
        title="Weather report",
        source_type="local_file",
        media_path=media_path or issue_local_media_path(owner_id, extension),
        language="en",
    )
    lesson.attach_sentences(
        [Sentence(index=0, text="hello", start_seconds=0.0, end_seconds=2.0)],
        duration_seconds=2.0,
    )
    lesson.visibility = visibility
    return lesson


def a_remote_lesson(source_type: str = "youtube", *, ready: bool = True) -> Lesson:
    """A lesson from a URL. `ready=False` is one the worker has not run yet."""
    lesson = Lesson.create(
        owner_id=OWNER_ID,
        title="A talk",
        source_type=source_type,
        media_path="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        language="en",
    )
    if ready:
        lesson.attach_sentences(
            [Sentence(index=0, text="hello", start_seconds=0.0, end_seconds=2.0)],
            duration_seconds=2.0,
        )
    return lesson


@pytest.fixture
def repository() -> InMemoryLessonRepository:
    return InMemoryLessonRepository()


@pytest.fixture
def storage() -> FakeMediaStorage:
    return FakeMediaStorage()


def client_for(
    repository: InMemoryLessonRepository,
    storage: FakeMediaStorage,
    user_id: uuid.UUID = OWNER_ID,
    role: Role = Role.USER,
    *,
    authenticated: bool = True,
) -> TestClient:
    app = create_app()
    audit = InMemoryAuditLog()
    app.dependency_overrides[get_lesson_repository] = lambda: repository
    app.dependency_overrides[get_unit_of_work] = InMemoryUnitOfWork
    app.dependency_overrides[get_media_storage] = lambda: storage
    app.dependency_overrides[get_audit_log] = lambda: audit
    if authenticated:
        app.dependency_overrides[get_current_user] = lambda: a_user(user_id, role)
    app.state.audit_log = audit
    return TestClient(app)


# --- the happy path -------------------------------------------------------


async def test_the_owner_gets_the_stored_bytes(repository, storage) -> None:
    lesson = await repository.save(a_local_lesson())
    storage.files[lesson.media_path] = AUDIO

    response = client_for(repository, storage).get(f"/api/v1/lessons/{lesson.id}/media")

    assert response.status_code == 200
    assert response.content == AUDIO
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.headers["content-length"] == str(len(AUDIO))
    assert storage.opened_paths == [lesson.media_path]


async def test_the_length_header_matches_the_body_exactly() -> None:
    """A client showing download progress needs the promise to hold."""
    repository = InMemoryLessonRepository()
    storage = FakeMediaStorage()
    lesson = await repository.save(a_local_lesson())
    storage.files[lesson.media_path] = AUDIO

    response = client_for(repository, storage).get(f"/api/v1/lessons/{lesson.id}/media")

    assert int(response.headers["content-length"]) == len(response.content)


async def test_range_requests_are_declined_in_the_open(repository, storage) -> None:
    """The frontend buffers the whole blob, so byte ranges are not supported."""
    lesson = await repository.save(a_local_lesson())
    storage.files[lesson.media_path] = AUDIO

    response = client_for(repository, storage).get(f"/api/v1/lessons/{lesson.id}/media")

    assert response.headers["accept-ranges"] == "none"


async def test_the_audio_is_not_cached_by_shared_proxies(repository, storage) -> None:
    lesson = await repository.save(a_local_lesson())
    storage.files[lesson.media_path] = AUDIO

    response = client_for(repository, storage).get(f"/api/v1/lessons/{lesson.id}/media")

    assert "private" in response.headers["cache-control"]


@pytest.mark.parametrize(
    ("extension", "expected"),
    [
        ("mp3", "audio/mpeg"),
        ("wav", "audio/wav"),
        ("m4a", "audio/mp4"),
        ("mp4", "video/mp4"),
    ],
)
async def test_the_content_type_follows_the_stored_extension(
    repository, storage, extension, expected
) -> None:
    """Taken from the list upload validates against, not from the host registry.

    `mimetypes.guess_type` reads the machine's own registry, so the same lesson
    could be served as two different types on CI and on a laptop.
    """
    lesson = await repository.save(a_local_lesson(extension=extension))
    storage.files[lesson.media_path] = AUDIO

    response = client_for(repository, storage).get(f"/api/v1/lessons/{lesson.id}/media")

    assert response.status_code == 200
    assert response.headers["content-type"] == expected


# --- who may fetch it ----------------------------------------------------


async def test_a_strangers_private_lesson_is_404_not_403(repository, storage) -> None:
    lesson = await repository.save(a_local_lesson())
    storage.files[lesson.media_path] = AUDIO

    response = client_for(repository, storage, STRANGER_ID).get(
        f"/api/v1/lessons/{lesson.id}/media"
    )

    assert response.status_code == 404, "403 would confirm the id exists"
    assert response.json()["detail"]["code"] == "LESSON_NOT_FOUND"
    assert storage.opened_paths == [], "storage must not be touched for a lesson we refuse"


async def test_a_public_lesson_plays_for_a_stranger(repository, storage) -> None:
    """The file lives under the owner's folder, and the caller is not the owner.

    This is the case a path check against the *caller* would break.
    """
    lesson = await repository.save(a_local_lesson(visibility=LessonVisibility.PUBLIC))
    storage.files[lesson.media_path] = AUDIO

    response = client_for(repository, storage, STRANGER_ID).get(
        f"/api/v1/lessons/{lesson.id}/media"
    )

    assert response.status_code == 200
    assert response.content == AUDIO


async def test_a_pending_review_lesson_does_not_play_for_a_stranger(repository, storage) -> None:
    lesson = await repository.save(a_local_lesson(visibility=LessonVisibility.PENDING_REVIEW))
    storage.files[lesson.media_path] = AUDIO

    response = client_for(repository, storage, STRANGER_ID).get(
        f"/api/v1/lessons/{lesson.id}/media"
    )

    assert response.status_code == 404


async def test_an_admin_can_fetch_a_private_lesson(repository, storage) -> None:
    lesson = await repository.save(a_local_lesson())
    storage.files[lesson.media_path] = AUDIO

    response = client_for(repository, storage, ADMIN_ID, Role.ADMIN).get(
        f"/api/v1/lessons/{lesson.id}/media"
    )

    assert response.status_code == 200


async def test_without_a_token_there_is_no_audio(repository, storage) -> None:
    lesson = await repository.save(a_local_lesson(visibility=LessonVisibility.PUBLIC))
    storage.files[lesson.media_path] = AUDIO

    response = client_for(repository, storage, authenticated=False).get(
        f"/api/v1/lessons/{lesson.id}/media"
    )

    assert response.status_code == 401


async def test_a_lesson_that_does_not_exist_is_404(repository, storage) -> None:
    response = client_for(repository, storage).get(f"/api/v1/lessons/{uuid.uuid4()}/media")

    assert response.status_code == 404


# --- nothing to serve ----------------------------------------------------


@pytest.mark.parametrize(
    ("extension", "expected"),
    [("m4a", "audio/mp4"), ("mp3", "audio/mpeg"), ("wav", "audio/wav"), ("mp4", "video/mp4")],
)
async def test_a_youtube_lesson_plays_the_copy_the_worker_kept(
    repository, storage, extension, expected
) -> None:
    """No column records where it is: both sides derive the same path.

    The worker wrote `<owner_id>/<lesson_id>.<ext>` and this route recomputes
    it. The extension is not written down anywhere, so the route tries the whole
    allowlist -- which is exhaustive only because the writer takes its extension
    from that same allowlist.
    """
    lesson = await repository.save(a_remote_lesson())
    storage.files[fetched_media_path(lesson.owner_id, lesson.id, extension)] = AUDIO

    response = client_for(repository, storage).get(f"/api/v1/lessons/{lesson.id}/media")

    assert response.status_code == 200
    assert response.content == AUDIO
    assert response.headers["content-type"] == expected


async def test_a_public_youtube_lesson_plays_for_a_stranger(repository, storage) -> None:
    """Same owner-folder rule as an upload: the copy is under the owner's prefix."""
    lesson = a_remote_lesson()
    lesson.visibility = LessonVisibility.PUBLIC
    lesson = await repository.save(lesson)
    storage.files[fetched_media_path(lesson.owner_id, lesson.id, "m4a")] = AUDIO

    response = client_for(repository, storage, STRANGER_ID).get(
        f"/api/v1/lessons/{lesson.id}/media"
    )

    assert response.status_code == 200
    assert response.content == AUDIO


async def test_a_strangers_private_youtube_lesson_is_404(repository, storage) -> None:
    lesson = await repository.save(a_remote_lesson())
    storage.files[fetched_media_path(lesson.owner_id, lesson.id, "m4a")] = AUDIO

    response = client_for(repository, storage, STRANGER_ID).get(
        f"/api/v1/lessons/{lesson.id}/media"
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "LESSON_NOT_FOUND"


async def test_a_copy_in_another_owners_folder_is_not_served(repository, storage) -> None:
    """The derived path is built from the lesson's owner, so a file parked under
    someone else's prefix is simply not a candidate."""
    lesson = await repository.save(a_remote_lesson())
    storage.files[fetched_media_path(STRANGER_ID, lesson.id, "m4a")] = AUDIO

    response = client_for(repository, storage).get(f"/api/v1/lessons/{lesson.id}/media")

    assert response.status_code == 409


@pytest.mark.parametrize("source_type", ["youtube", "podcast"])
async def test_a_remote_lesson_with_no_stored_copy_is_409_not_404(
    repository, storage, source_type
) -> None:
    """The lesson is real and readable; it just has no bytes on this server.

    This is every remote lesson a worker processed before the playback copy was
    kept, and every one whose copy could not be written. 404 would say "no such
    lesson", which is false and sends E looking for a bug in the id it just used.
    """
    lesson = await repository.save(a_remote_lesson(source_type))

    response = client_for(repository, storage).get(f"/api/v1/lessons/{lesson.id}/media")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "MEDIA_NOT_STORED"


async def test_a_row_pointing_at_a_file_that_is_gone_is_404(repository, storage) -> None:
    """A wiped volume (`docker compose down -v`) or a restored database.

    The seeded demo lessons used to land here too; `seed_demo_data.py` now
    writes the audio with the row, and `tests/test_seed_demo_media.py` pins it.
    """
    lesson = await repository.save(a_local_lesson())
    # storage.files deliberately left empty

    response = client_for(repository, storage).get(f"/api/v1/lessons/{lesson.id}/media")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "MEDIA_NOT_FOUND"


async def test_a_storage_failure_is_not_reported_as_a_missing_lesson(repository) -> None:
    storage = FakeMediaStorage(fail_open_with=MediaUnreadableError("disk is on fire"))
    lesson = await repository.save(a_local_lesson())
    storage.files[lesson.media_path] = AUDIO

    response = client_for(repository, storage).get(f"/api/v1/lessons/{lesson.id}/media")

    assert response.json()["detail"]["code"] == "MEDIA_UNREADABLE"


@pytest.mark.parametrize(
    "tampered_path",
    [
        "../../etc/passwd",
        "/etc/passwd",
        "another-owner/file.mp3",
        "file-with-no-owner-prefix.mp3",
    ],
)
async def test_a_tampered_media_path_is_refused_before_storage(
    repository, storage, tampered_path
) -> None:
    """Defence in depth: the row is checked even though storage checks too.

    A lesson row whose path was edited in the database must not become a way to
    read another user's upload, or anything outside the media root.
    """
    lesson = await repository.save(a_local_lesson(media_path=tampered_path))

    response = client_for(repository, storage).get(f"/api/v1/lessons/{lesson.id}/media")

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_MEDIA"
    assert storage.opened_paths == []


# --- audio_url on the lesson itself --------------------------------------


async def test_a_local_lesson_advertises_its_media_url(repository, storage) -> None:
    lesson = await repository.save(a_local_lesson())

    response = client_for(repository, storage).get(f"/api/v1/lessons/{lesson.id}")

    assert response.status_code == 200
    assert response.json()["audio_url"] == f"/api/v1/lessons/{lesson.id}/media"


async def test_a_processed_remote_lesson_advertises_its_media_url(repository, storage) -> None:
    """Once the worker has run, a lesson from a URL has a playback copy too."""
    lesson = await repository.save(a_remote_lesson())

    response = client_for(repository, storage).get(f"/api/v1/lessons/{lesson.id}")

    assert response.json()["audio_url"] == f"/api/v1/lessons/{lesson.id}/media"


async def test_an_unprocessed_remote_lesson_advertises_no_media_url(repository, storage) -> None:
    """Null, not a URL that would answer 409: a draft has nothing fetched yet.

    E reads null as "use the fallback engine" and never makes the call.
    """
    lesson = await repository.save(a_remote_lesson(ready=False))

    response = client_for(repository, storage).get(f"/api/v1/lessons/{lesson.id}")

    assert response.json()["audio_url"] is None


async def test_the_advertised_url_is_the_one_that_works(repository, storage) -> None:
    """The contract is only kept if following the field actually returns audio."""
    lesson = await repository.save(a_local_lesson())
    storage.files[lesson.media_path] = AUDIO
    client = client_for(repository, storage)

    advertised = client.get(f"/api/v1/lessons/{lesson.id}").json()["audio_url"]
    response = client.get(advertised)

    assert response.status_code == 200
    assert response.content == AUDIO


async def test_the_stored_path_is_never_advertised(repository, storage) -> None:
    """`audio_url` is built from the lesson id, so the on-disk layout stays in."""
    lesson = await repository.save(a_local_lesson())

    audio_url = (
        client_for(repository, storage).get(f"/api/v1/lessons/{lesson.id}").json()["audio_url"]
    )

    assert lesson.media_path not in audio_url
