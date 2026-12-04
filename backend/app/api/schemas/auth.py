"""Request and response bodies for the auth endpoints."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

from app.api.schemas.validation import NameText
from app.domain.value_objects.role import Role

MIN_PASSWORD_LENGTH = 8


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=128)
    full_name: NameText | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    # No min_length here on purpose: login must not hint at the password policy.
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class UserResponse(BaseModel):
    id: UUID
    email: EmailStr
    full_name: str | None
    is_active: bool
    # Without this the client cannot tell an admin from a user, so the
    # admin screens of task 7.5 have nothing to branch on.
    role: Role
    created_at: datetime

    model_config = {"from_attributes": True}


class TokenPairResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
