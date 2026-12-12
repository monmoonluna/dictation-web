"""Seed demo data: an admin, a learner, and processed lessons ready to practice.

The demo needs accounts that can actually log in and lessons that are already
`ready`, so the audience is not waiting on the worker. Everything is written
through the same SQLAlchemy models the app uses, and the script is idempotent:
running it twice adds nothing.

Usage (from `backend/`, with DATABASE_URL pointing at the target database):

    python -m scripts.seed_demo_data

or inside Docker:

    docker compose exec api python -m scripts.seed_demo_data

Each lesson gets a real audio file, written through the same `MediaStoragePort`
an upload uses, at the same `<owner_id>/<name>` shape the guard enforces. This
is not decoration: a seeded lesson is `ready` and `local_file`, so the API
advertises an `audio_url` for it, and when the file behind that URL is missing
the player silently falls back to reading the sentence aloud with the browser's
speech synthesis — handing the learner the answer. Rows without files are a
demo that gives away its own answers, so the files are written before the rows
are committed, and a storage failure stops the seed instead of warning.

The audio is a generated tone per sentence, not speech; `_demo_audio` explains
why, and what it is therefore not good for. To demo real dictation, upload a
real recording through the app.

Caution: `main()` refuses to run unless `APP_ENV` is development or test, but
`Settings.app_env` defaults to "development", so an environment that simply
never sets `APP_ENV` passes that check and gets an admin whose password is
published in this file. The guard catches a mislabelled environment, not an
unlabelled one. On anything shared, set `APP_ENV` explicitly and override
`--admin-password` / `--learner-password`. `seed_dev_user.py` has the same
weakness.
"""

import argparse
import asyncio
import sys
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

from argon2.exceptions import VerificationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.ports.media_storage import MediaStoragePort
from app.domain.exceptions import InvalidPasswordHashError
from app.domain.services.media_source_guard import (
    owner_media_prefix,
    validate_owned_media_path,
)
from app.domain.value_objects.lesson_status import LessonStatus
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.domain.value_objects.password_hash import PasswordHash
from app.domain.value_objects.role import Role
from app.domain.value_objects.source_type import SourceType
from app.infrastructure.database.models.lesson_model import LessonModel
from app.infrastructure.database.models.sentence_model import SentenceModel
from app.infrastructure.database.models.user_model import UserModel
from app.infrastructure.security.password_hasher import Argon2PasswordHasher
from scripts._demo_audio import build_cue_wav

# The generated WAV for the longest demo lesson is well under a megabyte; the
# bound is here so a mistake in `_demo_audio` cannot fill the volume, not to
# mirror the upload limit, which governs what users send rather than what this
# script writes.
MAX_DEMO_AUDIO_BYTES = 4 * 1024 * 1024

# `example.com` on purpose, matching the rest of the test suite: the auth
# schemas validate with `EmailStr`, and `email-validator` rejects the
# special-use suffixes (`.local`, `.test`, `.localhost`, `.invalid`) with a 422
# before the password is ever checked, so a `@demo.local` account could not
# log in at all.
DEFAULT_ADMIN_EMAIL = "admin@example.com"
DEFAULT_ADMIN_PASSWORD = "DemoAdmin123!"
DEFAULT_LEARNER_EMAIL = "learner@example.com"
DEFAULT_LEARNER_PASSWORD = "DemoLearner123!"


def _password_matches(password: str, stored_hash: str) -> bool | None:
    """Whether the stored hash is `password`, or None if it cannot be checked.

    `PasswordHash` rejects anything without a modular-crypt prefix, and the
    hasher raises on a prefixed-but-malformed digest. Either way the row cannot
    authenticate, which is worth a warning and not a traceback: a user left
    behind by `seed_dev_user.py` carries the literal string
    "dev-placeholder-not-for-login".
    """
    try:
        return Argon2PasswordHasher().verify(password, PasswordHash(stored_hash))
    except (InvalidPasswordHashError, VerificationError):
        return None


@dataclass(frozen=True)
class SeededAccount:
    """One demo account, reporting the role the database row actually has."""

    email: str
    role: str
    created: bool


@dataclass(frozen=True)
class SeedResult:
    accounts: tuple[SeededAccount, ...]
    lessons_created: int
    warnings: tuple[str, ...] = ()
    audio_files_written: int = 0

    @property
    def users_created(self) -> int:
        return sum(account.created for account in self.accounts)


@dataclass(frozen=True)
class SentenceSpec:
    text: str
    start_seconds: float
    end_seconds: float


@dataclass(frozen=True)
class LessonSpec:
    title: str
    visibility: LessonVisibility
    level: str
    tags: tuple[str, ...]
    file_name: str
    sentences: tuple[SentenceSpec, ...]

    @property
    def duration_seconds(self) -> float:
        return self.sentences[-1].end_seconds

    @property
    def spans(self) -> tuple[tuple[float, float], ...]:
        """The sentence timings, as `_demo_audio` wants them."""
        return tuple((sentence.start_seconds, sentence.end_seconds) for sentence in self.sentences)

    def media_path_for(self, owner_id: uuid.UUID) -> str:
        """Where this lesson's audio lives for `owner_id`.

        Run through `validate_owned_media_path`, the same guard the API applies
        before serving the file, so a `file_name` the guard would reject fails
        here — while seeding — instead of becoming a lesson that answers its own
        `audio_url` with a 400.
        """
        return validate_owned_media_path(
            owner_id, f"{owner_media_prefix(owner_id)}/{self.file_name}"
        )


# Three lessons cover the three demo stories: private practice, a public
# lesson in the library, and one waiting in the admin review queue.
# `file_name` is only the name; the folder is the owner's, so the same spec
# seeds correctly whoever owns it. `.wav` because `_demo_audio` writes PCM and
# `audio/wav` is in the allowlist the media route serves from.
DEMO_LESSONS: tuple[LessonSpec, ...] = (
    LessonSpec(
        title="Morning Routine - Daily Conversation",
        visibility=LessonVisibility.PRIVATE,
        level="A2",
        tags=("conversation", "daily-life"),
        file_name="morning-routine.wav",
        sentences=(
            SentenceSpec("I usually wake up at six in the morning.", 0.0, 3.2),
            SentenceSpec("After a quick shower I make myself some coffee.", 3.2, 7.1),
            SentenceSpec("I check my email while I eat breakfast.", 7.1, 10.6),
            SentenceSpec("Then I ride my bike to the office.", 10.6, 13.8),
            SentenceSpec("The ride takes about twenty minutes.", 13.8, 17.0),
        ),
    ),
    LessonSpec(
        title="The Water Cycle - Science Shorts",
        visibility=LessonVisibility.PUBLIC,
        level="B1",
        tags=("science", "nature"),
        file_name="water-cycle.wav",
        sentences=(
            SentenceSpec("Water evaporates from oceans, lakes and rivers.", 0.0, 4.0),
            SentenceSpec("The vapour rises and cools into tiny droplets.", 4.0, 8.3),
            SentenceSpec("Those droplets gather together and form clouds.", 8.3, 12.1),
            SentenceSpec("Finally the water falls back to the ground as rain.", 12.1, 16.5),
        ),
    ),
    LessonSpec(
        title="Street Food Tour - Travel Diary",
        visibility=LessonVisibility.PENDING_REVIEW,
        level="B1",
        tags=("travel", "food"),
        file_name="street-food-tour.wav",
        sentences=(
            SentenceSpec("The night market opens just after sunset.", 0.0, 3.5),
            SentenceSpec("Every stall sells something I have never tried before.", 3.5, 7.9),
            SentenceSpec("My favourite dish was a bowl of spicy noodle soup.", 7.9, 12.4),
        ),
    ),
)


async def _upsert_user(
    session: AsyncSession,
    email: str,
    password: str,
    full_name: str,
    role: Role,
) -> tuple[uuid.UUID, SeededAccount, tuple[str, ...]]:
    """Return the user's id, what the row now looks like, and any warnings."""
    normalized = email.strip().lower()
    existing = await session.scalar(select(UserModel).where(UserModel.email == normalized))
    if existing is not None:
        # Users are matched by email alone, so an account that predates the seed
        # keeps its own role, password and active flag. Report what is really
        # there rather than what the seed would have given it, and warn only
        # about what would actually stop someone logging in -- a re-run over the
        # seed's own rows has nothing to say and must stay quiet.
        warnings: list[str] = []
        if existing.role != role.value:
            warnings.append(
                f"{normalized} already exists with role {existing.role!r}, not "
                f"{role.value!r}; the seed left it alone. Delete the user (or pass "
                f"a different email) if the demo needs a {role.value}."
            )
        if not existing.is_active:
            warnings.append(
                f"{normalized} already exists but is deactivated; the seed left it "
                "alone, so logging in will fail. Reactivate the user or delete it "
                "and seed again."
            )
        matches = _password_matches(password, existing.hashed_password)
        if matches is None:
            warnings.append(
                f"{normalized} already exists with a password hash this app cannot "
                "verify (`seed_dev_user.py` writes a placeholder that is not a hash "
                "at all); logging in will fail. Delete the user and seed again."
            )
        elif not matches:
            warnings.append(
                f"{normalized} already exists with a different password; the seed "
                "does not reset it, so the password above will not work."
            )
        account = SeededAccount(email=normalized, role=existing.role, created=False)
        return existing.id, account, tuple(warnings)

    user = UserModel(
        id=uuid.uuid4(),
        email=normalized,
        hashed_password=Argon2PasswordHasher().hash(password).value,
        full_name=full_name,
        is_active=True,
        role=role.value,
    )
    session.add(user)
    await session.flush()
    return user.id, SeededAccount(email=normalized, role=role.value, created=True), ()


async def _upsert_lesson(session: AsyncSession, owner_id: uuid.UUID, spec: LessonSpec) -> bool:
    """Create the lesson with its sentences unless the owner already has it."""
    existing = await session.scalar(
        select(LessonModel.id).where(
            LessonModel.owner_id == owner_id,
            LessonModel.title == spec.title,
        )
    )
    if existing is not None:
        return False

    session.add(
        LessonModel(
            id=uuid.uuid4(),
            owner_id=owner_id,
            title=spec.title,
            status=LessonStatus.READY.value,
            source_type=SourceType.LOCAL_FILE.value,
            media_path=spec.media_path_for(owner_id),
            language="en",
            duration_seconds=spec.duration_seconds,
            visibility=spec.visibility.value,
            level=spec.level,
            tags=list(spec.tags),
            sentences=[
                SentenceModel(
                    index=index,
                    text=sentence.text,
                    start_seconds=sentence.start_seconds,
                    end_seconds=sentence.end_seconds,
                )
                for index, sentence in enumerate(spec.sentences)
            ],
        )
    )
    return True


async def _one_chunk(data: bytes) -> AsyncIterator[bytes]:
    """`save_stream` takes an async iterator; the WAV is already in memory."""
    yield data


async def _write_demo_audio(
    storage: MediaStoragePort,
    owner_id: uuid.UUID,
    spec: LessonSpec,
) -> None:
    """Write (or overwrite) the lesson's audio, built from its own timings."""
    await storage.save_stream(
        spec.media_path_for(owner_id),
        _one_chunk(build_cue_wav(spec.spans)),
        max_size_bytes=MAX_DEMO_AUDIO_BYTES,
    )


async def seed_demo_data(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    admin_email: str = DEFAULT_ADMIN_EMAIL,
    admin_password: str = DEFAULT_ADMIN_PASSWORD,
    learner_email: str = DEFAULT_LEARNER_EMAIL,
    learner_password: str = DEFAULT_LEARNER_PASSWORD,
    media_storage: MediaStoragePort | None = None,
) -> SeedResult:
    """Seed the demo accounts and lessons; safe to run more than once.

    `media_storage` is where each lesson's audio is written. Without it the rows
    still appear, but their `audio_url` leads nowhere and the player reads the
    answers aloud, so the omission is reported as a warning rather than passing
    quietly.
    """
    async with session_factory() as session:
        _, admin, admin_warnings = await _upsert_user(
            session, admin_email, admin_password, "Demo Admin", Role.ADMIN
        )

        learner_id, learner, learner_warnings = await _upsert_user(
            session, learner_email, learner_password, "Demo Learner", Role.USER
        )

        lessons_created = 0
        for spec in DEMO_LESSONS:
            lessons_created += int(await _upsert_lesson(session, learner_id, spec))

        # Before the commit: if the audio cannot be written, no rows appear,
        # rather than rows that advertise audio nobody can play. Written for
        # every spec, not only the new ones, so a seed over a wiped media
        # volume puts the files back.
        audio_warnings: tuple[str, ...] = ()
        audio_files_written = 0
        if media_storage is None:
            audio_warnings = (
                "no media storage was given, so the demo lessons have no audio file; "
                "the player will fall back to reading each sentence aloud",
            )
        else:
            for spec in DEMO_LESSONS:
                await _write_demo_audio(media_storage, learner_id, spec)
                audio_files_written += 1

        await session.commit()
        return SeedResult(
            accounts=(admin, learner),
            lessons_created=lessons_created,
            warnings=admin_warnings + learner_warnings + audio_warnings,
            audio_files_written=audio_files_written,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed demo accounts and processed lessons.")
    parser.add_argument("--admin-email", default=DEFAULT_ADMIN_EMAIL)
    parser.add_argument("--admin-password", default=DEFAULT_ADMIN_PASSWORD)
    parser.add_argument("--learner-email", default=DEFAULT_LEARNER_EMAIL)
    parser.add_argument("--learner-password", default=DEFAULT_LEARNER_PASSWORD)
    args = parser.parse_args()

    # Imported here so the integration test can use the module without a
    # configured application environment.
    from app.infrastructure.config.settings import get_settings
    from app.infrastructure.database.session import get_session_factory
    from app.infrastructure.storage.local_media_storage import LocalMediaStorage

    settings = get_settings()
    if settings.app_env not in {"development", "test"}:
        print(
            f"Error: refusing to seed demo data when APP_ENV={settings.app_env!r} "
            "(allowed: development, test).",
            file=sys.stderr,
        )
        raise SystemExit(1)

    result = asyncio.run(
        seed_demo_data(
            get_session_factory(),
            admin_email=args.admin_email,
            admin_password=args.admin_password,
            learner_email=args.learner_email,
            learner_password=args.learner_password,
            media_storage=LocalMediaStorage(Path(settings.media_storage_path)),
        )
    )

    for warning in result.warnings:
        print(f"Warning: {warning}", file=sys.stderr)

    accounts = ", ".join(f"{account.email} ({account.role})" for account in result.accounts)
    print(
        f"Seeded {result.users_created} user(s) and {result.lessons_created} lesson(s), "
        f"{result.audio_files_written} audio file(s). Accounts: {accounts}."
    )


if __name__ == "__main__":
    main()
