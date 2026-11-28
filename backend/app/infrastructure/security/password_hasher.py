"""Argon2id password hasher."""

from argon2 import PasswordHasher as Argon2Hasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.domain.ports.password_hasher import PasswordHasher
from app.domain.value_objects.password_hash import PasswordHash


class Argon2PasswordHasher(PasswordHasher):
    def __init__(self) -> None:
        self._hasher = Argon2Hasher()

    def hash(self, plain_password: str) -> PasswordHash:
        return PasswordHash(self._hasher.hash(plain_password))

    def verify(self, plain_password: str, password_hash: PasswordHash) -> bool:
        try:
            return self._hasher.verify(password_hash.value, plain_password)
        except (VerifyMismatchError, InvalidHashError):
            return False
