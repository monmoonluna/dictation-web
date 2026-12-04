"""Argon2id password hasher."""

from functools import lru_cache

from argon2 import PasswordHasher as Argon2Hasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.domain.ports.password_hasher import PasswordHasher
from app.domain.value_objects.password_hash import PasswordHash

# One hasher for the whole process: argon2-cffi keeps no per-call state, and a
# new instance per request would also mean a fresh dummy hash per request.
_HASHER = Argon2Hasher()

# Not a secret and not a password anyone can log in with: every account holds a
# hash of its own password, never this one.
_DUMMY_PASSWORD = "an unusable password, only ever hashed to spend the same time"


@lru_cache(maxsize=1)
def _dummy_hash() -> PasswordHash:
    """Hashed once per process, so a login against it costs one verify, not two."""
    return PasswordHash(_HASHER.hash(_DUMMY_PASSWORD))


class Argon2PasswordHasher(PasswordHasher):
    def __init__(self) -> None:
        self._hasher = _HASHER

    def hash(self, plain_password: str) -> PasswordHash:
        return PasswordHash(self._hasher.hash(plain_password))

    def verify(self, plain_password: str, password_hash: PasswordHash) -> bool:
        try:
            return self._hasher.verify(password_hash.value, plain_password)
        except (VerifyMismatchError, InvalidHashError):
            return False

    def dummy_hash(self) -> PasswordHash:
        """Carries the live Argon2 parameters, so verifying it costs a real verify."""
        return _dummy_hash()
