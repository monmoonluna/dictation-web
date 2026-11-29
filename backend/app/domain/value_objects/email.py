"""Email value object: immutable, always valid, always normalised."""

import re
from dataclasses import dataclass

from app.domain.exceptions import InvalidEmailError

_EMAIL_PATTERN = re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$")
MAX_EMAIL_LENGTH = 255


@dataclass(frozen=True)
class Email:
    value: str

    def __post_init__(self) -> None:
        normalised = self.value.strip().lower()

        if not normalised or len(normalised) > MAX_EMAIL_LENGTH:
            raise InvalidEmailError(f"Invalid email address: {self.value!r}")

        if _EMAIL_PATTERN.match(normalised) is None:
            raise InvalidEmailError(f"Invalid email address: {self.value!r}")

        # frozen dataclass: assign through object.__setattr__
        object.__setattr__(self, "value", normalised)

    def __str__(self) -> str:
        return self.value
