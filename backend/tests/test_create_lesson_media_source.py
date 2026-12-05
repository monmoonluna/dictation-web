"""Issue #49, upload contract: the server issues `media_path`, `CreateLesson` checks it.

`POST /lessons` (JSON) refuses `local_file` (tests/test_lessons_api.py). The
upload endpoint is the other caller of `CreateLesson`: it stores the file at
the path `issue_local_media_path` returns and passes that path on. These tests
pin the lesson side of that hand-off, with no HTTP in between.
"""

import uuid
from pathlib import Path

import pytest

from app.application.use_cases.manage_lessons import CreateLesson, CreateLessonCommand
from app.domain.exceptions import InvalidMediaError
from app.domain.repositories.lesson_repository import LessonQuery
from app.domain.services.media_source_guard import (
    issue_local_media_path,
    validate_owned_media_path,
)
from app.domain.value_objects.source_type import SourceType
from app.infrastructure.media.ingestion_media_preparer import IngestionMediaPreparer
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository

OWNER_ID = uuid.uuid4()
OTHER_USER_ID = uuid.uuid4()


def command(
    media_path: str,
    source_type: SourceType = SourceType.LOCAL_FILE,
    user_id: uuid.UUID = OWNER_ID,
) -> CreateLessonCommand:
    return CreateLessonCommand(
        user_id=user_id, title="Uploaded talk", source_type=source_type, media_path=media_path
    )


# --- issuing ---------------------------------------------------------------


def test_an_issued_path_is_the_owners_folder_plus_a_server_chosen_name() -> None:
    path = issue_local_media_path(OWNER_ID, "mp3")

    folder, name = path.split("/")
    assert folder == str(OWNER_ID)
    stem, extension = name.split(".")
    assert uuid.UUID(hex=stem)  # nothing of the client's file name
    assert extension == "mp3"


def test_two_uploads_never_share_a_path() -> None:
    assert issue_local_media_path(OWNER_ID, "mp3") != issue_local_media_path(OWNER_ID, "mp3")


@pytest.mark.parametrize(("given", "stored"), [(".MP3", "mp3"), ("Wav", "wav"), ("m4a", "m4a")])
def test_the_extension_is_normalized(given: str, stored: str) -> None:
    assert issue_local_media_path(OWNER_ID, given).endswith(f".{stored}")


@pytest.mark.parametrize("extension", ["", ".", "mp3/../../x", "mp3\\x", "a b", "tar.gz", "x" * 11])
def test_an_extension_that_is_not_one_plain_word_is_refused(extension: str) -> None:
    with pytest.raises(InvalidMediaError):
        issue_local_media_path(OWNER_ID, extension)


# --- CreateLesson ------------------------------------------------------------


async def test_a_lesson_is_created_from_a_server_issued_path() -> None:
    repository = InMemoryLessonRepository()
    media_path = issue_local_media_path(OWNER_ID, "mp3")

    lesson = await CreateLesson(repository).execute(command(media_path))

    assert lesson.owner_id == OWNER_ID
    assert lesson.source_type is SourceType.LOCAL_FILE
    assert lesson.media_path == media_path


async def test_a_path_issued_to_someone_else_cannot_be_used() -> None:
    repository = InMemoryLessonRepository()
    theirs = issue_local_media_path(OTHER_USER_ID, "mp3")

    with pytest.raises(InvalidMediaError) as caught:
        await CreateLesson(repository).execute(command(theirs))

    assert str(caught.value) == "The media path is not allowed"  # the path is not echoed
    assert (await repository.search(LessonQuery(owner_id=OWNER_ID))).total == 0


@pytest.mark.parametrize(
    "media_path",
    [
        pytest.param("talk.mp3", id="no-owner-folder"),
        pytest.param(f"{OWNER_ID}", id="the-folder-not-a-file"),
        pytest.param(f"{OWNER_ID}/", id="empty-name"),
        pytest.param(f"{OWNER_ID}/../{OTHER_USER_ID}/talk.mp3", id="climbing-out"),
        pytest.param(f"{OWNER_ID}/..", id="dot-dot"),
        pytest.param(f"{OWNER_ID}/sub/talk.mp3", id="nested-folder"),
        pytest.param(f"{OWNER_ID}\\talk.mp3", id="backslash"),
        pytest.param(f"{OWNER_ID}/talk.mp3\n", id="trailing-newline"),
        pytest.param(f"{OWNER_ID}/.env", id="dotfile"),
        pytest.param(f"{OWNER_ID}/talk", id="no-extension"),
        pytest.param(f"{OWNER_ID}-backup/talk.mp3", id="sibling-with-the-same-prefix"),
        pytest.param(f"/{OWNER_ID}/talk.mp3", id="absolute"),
        pytest.param(f"{str(OWNER_ID).upper()}/talk.mp3", id="other-spelling-of-the-id"),
        pytest.param("", id="empty"),
    ],
)
async def test_a_path_the_server_could_not_have_issued_is_refused(media_path: str) -> None:
    repository = InMemoryLessonRepository()

    with pytest.raises(InvalidMediaError):
        await CreateLesson(repository).execute(command(media_path))

    assert (await repository.search(LessonQuery(owner_id=OWNER_ID))).total == 0


async def test_an_internal_url_is_refused_by_the_use_case_too() -> None:
    """The request schema already says 422; a caller that skips it gets no further."""
    repository = InMemoryLessonRepository()

    with pytest.raises(InvalidMediaError):
        await CreateLesson(repository).execute(
            command("http://169.254.169.254/", source_type=SourceType.YOUTUBE)
        )

    assert (await repository.search(LessonQuery(owner_id=OWNER_ID))).total == 0


async def test_a_public_url_still_creates_a_lesson() -> None:
    lesson = await CreateLesson(InMemoryLessonRepository()).execute(
        command("https://www.youtube.com/watch?v=abc", source_type=SourceType.YOUTUBE)
    )

    assert lesson.media_path == "https://www.youtube.com/watch?v=abc"


# --- the worker agrees ---------------------------------------------------------


class _Factory:
    def __init__(self) -> None:
        self.created: list[tuple[str, object]] = []

    def create(self, kind: str, *args: object, **kwargs: object) -> object:
        self.created.append((kind, args[0]))
        return object()


class _Audio:
    buffer = b"wav"
    format = "wav"
    duration_seconds = 1.0


class _Ingested:
    processed_audio = _Audio()


class _Ingestion:
    async def ingest(self, source: object) -> _Ingested:
        return _Ingested()


async def test_the_worker_reads_an_issued_path_from_the_owners_folder(tmp_path: Path) -> None:
    """What the API issues is exactly what `IngestionMediaPreparer` accepts."""
    media_path = issue_local_media_path(OWNER_ID, "mp3")
    lesson = await CreateLesson(InMemoryLessonRepository()).execute(command(media_path))
    factory = _Factory()
    adapter = IngestionMediaPreparer(factory, _Ingestion(), tmp_path)  # type: ignore[arg-type]

    await adapter.prepare(lesson)

    assert factory.created == [("local_file", tmp_path / media_path)]
    assert validate_owned_media_path(OWNER_ID, media_path) == media_path
