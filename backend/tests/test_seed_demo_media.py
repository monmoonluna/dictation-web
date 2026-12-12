"""The seeded demo lessons must be playable, not just present.

A seeded lesson is `ready` and `local_file`, so `GET /lessons/{id}` advertises
an `audio_url` for it unconditionally. The frontend fetches that URL with
`silentError: true` and, on any failure, falls back to `SpeechClockSegmentEngine`
-- browser speech synthesis reading the sentence out loud. Nothing appears on
screen. So a seeded lesson whose audio cannot be fetched does not look broken:
it quietly recites the answer the learner is supposed to be transcribing.

That is exactly what the seed used to produce. Its `media_path` was
`seed/<name>.mp3`, which is not `<owner_id>/<name>`, so the guard rejected it
with 400 before the file was ever looked for -- and the file did not exist
either. These tests pin both halves of the fix: the path the seed issues is one
the route will serve, and the bytes it writes are real audio of the right
length.
"""

import array
import io
import uuid
import wave

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_audit_log, get_current_user
from app.api.dependencies.jobs import get_unit_of_work
from app.api.dependencies.transcription import get_lesson_repository
from app.container import get_media_storage
from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.exceptions import InvalidMediaError
from app.domain.services.media_source_guard import validate_owned_media_path
from app.infrastructure.memory.in_memory_audit_log import InMemoryAuditLog
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.memory.in_memory_unit_of_work import InMemoryUnitOfWork
from app.infrastructure.storage.local_media_storage import LocalMediaStorage
from app.main import create_app
from scripts._demo_audio import SAMPLE_RATE, build_cue_wav
from scripts.seed_demo_data import DEMO_LESSONS, MAX_DEMO_AUDIO_BYTES, _write_demo_audio
from tests.test_lesson_media_api import a_user

OWNER_ID = uuid.uuid4()

SPEC_IDS = [spec.file_name for spec in DEMO_LESSONS]


def lesson_from(spec, owner_id: uuid.UUID = OWNER_ID) -> Lesson:
    """The lesson row the seed would create, as an entity.

    Only the fields the media route reads matter here -- `source_type`,
    `media_path`, and enough sentences to be `ready` -- and `media_path` comes
    from the spec itself, which is the thing under test.
    """
    lesson = Lesson.create(
        owner_id=owner_id,
        title=spec.title,
        source_type="local_file",
        media_path=spec.media_path_for(owner_id),
        language="en",
    )
    lesson.attach_sentences(
        [
            Sentence(
                index=index,
                text=sentence.text,
                start_seconds=sentence.start_seconds,
                end_seconds=sentence.end_seconds,
            )
            for index, sentence in enumerate(spec.sentences)
        ],
        duration_seconds=spec.duration_seconds,
    )
    lesson.visibility = spec.visibility
    return lesson


def client_for(repository: InMemoryLessonRepository, storage: LocalMediaStorage) -> TestClient:
    app = create_app()
    audit = InMemoryAuditLog()
    app.dependency_overrides[get_lesson_repository] = lambda: repository
    app.dependency_overrides[get_unit_of_work] = InMemoryUnitOfWork
    app.dependency_overrides[get_media_storage] = lambda: storage
    app.dependency_overrides[get_audit_log] = lambda: audit
    app.dependency_overrides[get_current_user] = lambda: a_user(OWNER_ID)
    app.state.audit_log = audit
    return TestClient(app)


def decode(wav_bytes: bytes) -> tuple[array.array, int, int, int]:
    """`(samples, channels, sample_width, frame_rate)` from a WAV in memory."""
    with wave.open(io.BytesIO(wav_bytes)) as source:
        frames = source.readframes(source.getnframes())
        return (
            array.array("h", frames),
            source.getnchannels(),
            source.getsampwidth(),
            source.getframerate(),
        )


# --- the path the seed issues --------------------------------------------


@pytest.mark.parametrize("spec", DEMO_LESSONS, ids=SPEC_IDS)
def test_every_seeded_path_passes_the_guard_that_serves_it(spec) -> None:
    """The regression test for the bug: `seed/<name>.mp3` never passed this."""
    path = spec.media_path_for(OWNER_ID)

    assert validate_owned_media_path(OWNER_ID, path) == path
    assert path.startswith(f"{OWNER_ID}/")


def test_the_shape_the_seed_used_to_write_is_still_rejected() -> None:
    """What the bug looked like, kept as a statement rather than a memory."""
    with pytest.raises(InvalidMediaError):
        validate_owned_media_path(OWNER_ID, "seed/morning-routine.mp3")


@pytest.mark.parametrize("spec", DEMO_LESSONS, ids=SPEC_IDS)
def test_a_seeded_path_is_owner_relative_so_the_same_spec_suits_any_owner(spec) -> None:
    other_owner = uuid.uuid4()

    assert spec.media_path_for(other_owner) != spec.media_path_for(OWNER_ID)
    assert spec.media_path_for(other_owner).endswith(f"/{spec.file_name}")


def test_a_file_name_the_guard_would_reject_fails_while_seeding() -> None:
    """Better a failed seed than a lesson that 400s its own advertised audio."""
    from dataclasses import replace

    broken = replace(DEMO_LESSONS[0], file_name="../escape.wav")

    with pytest.raises(InvalidMediaError):
        broken.media_path_for(OWNER_ID)


# --- the bytes the seed writes -------------------------------------------


@pytest.mark.parametrize("spec", DEMO_LESSONS, ids=SPEC_IDS)
def test_the_generated_audio_is_as_long_as_the_lesson(spec) -> None:
    """Short audio would cut off the last sentence of the dictation."""
    samples, channels, width, rate = decode(build_cue_wav(spec.spans))

    assert (channels, width, rate) == (1, 2, SAMPLE_RATE)
    assert len(samples) / rate == pytest.approx(spec.duration_seconds, abs=0.01)


@pytest.mark.parametrize("spec", DEMO_LESSONS, ids=SPEC_IDS)
def test_the_generated_audio_is_not_silence(spec) -> None:
    """Silence would play, so it would pass every other test here while being
    indistinguishable to the audience from audio that failed to load."""
    samples, _, _, _ = decode(build_cue_wav(spec.spans))

    assert max(abs(sample) for sample in samples) > 1000


def test_the_pitch_changes_on_a_sentence_boundary() -> None:
    """What the tones are for: hearing the segment boundaries the pipeline
    computed. Counted by zero crossings, which rise with frequency."""
    spec = DEMO_LESSONS[0]
    samples, _, _, rate = decode(build_cue_wav(spec.spans))

    def crossings(sentence_index: int) -> int:
        sentence = spec.sentences[sentence_index]
        # A window inside the sentence, clear of the fades at either edge.
        first = int((sentence.start_seconds + 0.3) * rate)
        last = int((sentence.end_seconds - 0.3) * rate)
        window = samples[first:last]
        return sum(
            1 for index in range(1, len(window)) if (window[index - 1] < 0) != (window[index] < 0)
        )

    assert crossings(0) != crossings(1)


def test_audio_is_built_from_the_timings_not_a_fixed_length() -> None:
    """Two lessons of different lengths must not get the same file."""
    shortest, longest = (
        min(DEMO_LESSONS, key=lambda s: s.duration_seconds),
        max(DEMO_LESSONS, key=lambda s: s.duration_seconds),
    )

    assert len(build_cue_wav(shortest.spans)) < len(build_cue_wav(longest.spans))


def test_empty_spans_are_refused_rather_than_writing_an_empty_file() -> None:
    with pytest.raises(ValueError):
        build_cue_wav(())


def test_a_span_that_ends_before_it_starts_is_refused() -> None:
    with pytest.raises(ValueError):
        build_cue_wav(((0.0, 2.0), (4.0, 3.0)))


@pytest.mark.parametrize("spec", DEMO_LESSONS, ids=SPEC_IDS)
def test_the_generated_audio_stays_under_the_bound_the_seed_enforces(spec) -> None:
    assert len(build_cue_wav(spec.spans)) < MAX_DEMO_AUDIO_BYTES


# --- the two halves together ---------------------------------------------


@pytest.mark.parametrize("spec", DEMO_LESSONS, ids=SPEC_IDS)
async def test_a_seeded_lesson_plays_through_the_media_route(spec, tmp_path) -> None:
    """The test that would have caught it, end to end.

    Real `LocalMediaStorage`, the real route, the seed's own writer: the only
    place a disagreement between the path the seed records and the path the
    route resolves can surface.
    """
    storage = LocalMediaStorage(tmp_path)
    repository = InMemoryLessonRepository()
    lesson = await repository.save(lesson_from(spec))
    await _write_demo_audio(storage, OWNER_ID, spec)

    response = client_for(repository, storage).get(f"/api/v1/lessons/{lesson.id}/media")

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.content == build_cue_wav(spec.spans)


@pytest.mark.parametrize("spec", DEMO_LESSONS, ids=SPEC_IDS)
async def test_the_advertised_audio_url_is_the_one_that_works(spec, tmp_path) -> None:
    """The player follows `audio_url`; nothing else is guaranteed to be tried."""
    storage = LocalMediaStorage(tmp_path)
    repository = InMemoryLessonRepository()
    lesson = await repository.save(lesson_from(spec))
    await _write_demo_audio(storage, OWNER_ID, spec)
    client = client_for(repository, storage)

    detail = client.get(f"/api/v1/lessons/{lesson.id}")
    audio_url = detail.json()["audio_url"]

    assert audio_url is not None
    assert client.get(audio_url).status_code == 200


async def test_seeding_twice_leaves_one_playable_file(tmp_path) -> None:
    """The seed is idempotent, and so is putting the audio back after a
    `docker compose down -v` wiped the volume."""
    spec = DEMO_LESSONS[0]
    storage = LocalMediaStorage(tmp_path)

    await _write_demo_audio(storage, OWNER_ID, spec)
    await _write_demo_audio(storage, OWNER_ID, spec)

    written = list((tmp_path / str(OWNER_ID)).iterdir())
    assert [path.name for path in written] == [spec.file_name]
    assert path_bytes(written[0]) == build_cue_wav(spec.spans)


def path_bytes(path) -> bytes:
    return path.read_bytes()
