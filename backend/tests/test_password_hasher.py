from app.infrastructure.security.password_hasher import Argon2PasswordHasher


def test_hash_then_verify() -> None:
    hasher = Argon2PasswordHasher()
    password_hash = hasher.hash("correct horse battery")

    assert hasher.verify("correct horse battery", password_hash)
    assert not hasher.verify("wrong password", password_hash)


def test_same_password_hashes_differently() -> None:
    """Argon2 salts every hash, so two runs must not match."""
    hasher = Argon2PasswordHasher()

    assert hasher.hash("same").value != hasher.hash("same").value


def test_hash_does_not_contain_the_password() -> None:
    hasher = Argon2PasswordHasher()

    assert "s3cret-value" not in hasher.hash("s3cret-value").value
