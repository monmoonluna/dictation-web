"""Password hash value object.

Holds an already-hashed password. A plaintext password must never reach it.
"""

from dataclasses import dataclass

from app.domain.exceptions import InvalidPasswordHashError

# Modular-crypt prefixes we accept. argon2id is the default hasher.
SUPPORTED_PREFIXES = ("$argon2", "$2a$", "$2b$", "$2y$")


@dataclass(frozen=True)
class PasswordHash:
    value: str

    def __post_init__(self) -> None:
        if not self.value.startswith(SUPPORTED_PREFIXES):
            raise InvalidPasswordHashError("Value is not a supported password hash")

    def __str__(self) -> str:
        return self.value

    def __repr__(self) -> str:
        # Never let the digest reach a log or a traceback.
        return "PasswordHash(value='***')"
