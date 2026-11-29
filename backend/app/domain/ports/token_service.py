"""Port for issuing and verifying auth tokens.

Keeps the use cases free of PyJWT: swapping to another token format must
not touch the application layer.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class TokenType(StrEnum):
    ACCESS = "access"
    REFRESH = "refresh"


@dataclass(frozen=True)
class TokenClaims:
    user_id: UUID
    issued_at: datetime


class TokenService(ABC):
    @abstractmethod
    def create_access_token(self, user_id: UUID) -> str:
        """Short-lived token used on every request."""

    @abstractmethod
    def create_refresh_token(self, user_id: UUID) -> str:
        """Long-lived token, only accepted by the refresh endpoint."""

    @abstractmethod
    def decode(self, token: str, expected_type: TokenType) -> TokenClaims:
        """Return the claims, or raise InvalidTokenError."""
