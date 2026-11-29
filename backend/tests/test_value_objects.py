from dataclasses import FrozenInstanceError

import pytest

from app.domain.exceptions import InvalidEmailError, InvalidPasswordHashError
from app.domain.value_objects.email import Email
from app.domain.value_objects.password_hash import PasswordHash

ARGON2_SAMPLE = "$argon2id$v=19$m=65536,t=3,p=4$c29tZXNhbHQ$abcdefghijklmnopqrstuvwxyz"


@pytest.mark.parametrize("raw", ["a@b.co", "first.last+tag@example.com", "x_1@sub.domain.vn"])
def test_valid_emails(raw: str) -> None:
    assert Email(raw).value == raw.lower()


@pytest.mark.parametrize("raw", ["", "   ", "no-at-sign", "a@b", "a@@b.co", "a b@c.co"])
def test_invalid_emails(raw: str) -> None:
    with pytest.raises(InvalidEmailError):
        Email(raw)


def test_email_is_normalised_and_frozen() -> None:
    email = Email("  USER@Example.COM ")

    assert email.value == "user@example.com"
    assert Email("user@example.com") == email

    with pytest.raises(FrozenInstanceError):
        email.value = "other@example.com"  # type: ignore[misc]


def test_password_hash_accepts_argon2() -> None:
    assert PasswordHash(ARGON2_SAMPLE).value == ARGON2_SAMPLE


def test_password_hash_rejects_plaintext() -> None:
    with pytest.raises(InvalidPasswordHashError):
        PasswordHash("hunter2")


def test_password_hash_never_leaks_in_repr() -> None:
    password_hash = PasswordHash(ARGON2_SAMPLE)

    assert "argon2" not in repr(password_hash)
    assert repr(password_hash) == "PasswordHash(value='***')"
