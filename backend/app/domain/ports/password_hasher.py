"""Port for password hashing.

The use cases must not import argon2 directly, otherwise the application
layer would depend on an infrastructure library.
"""

from abc import ABC, abstractmethod

from app.domain.value_objects.password_hash import PasswordHash


class PasswordHasher(ABC):
    @abstractmethod
    def hash(self, plain_password: str) -> PasswordHash:
        """Hash a plaintext password."""

    @abstractmethod
    def verify(self, plain_password: str, password_hash: PasswordHash) -> bool:
        """Check a plaintext password against a stored hash."""

    @abstractmethod
    def dummy_hash(self) -> PasswordHash:
        """A hash of no real password, to verify against when no user was found.

        Login must cost the same whether or not the email exists; without this,
        the missing-user path skips the hash and answers an order of magnitude
        faster, which tells a caller the address is registered.
        """
