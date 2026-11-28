"""Dependency wiring for the auth module."""

from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.use_cases.authenticate_user import AuthenticateUser
from app.application.use_cases.refresh_tokens import RefreshTokens
from app.application.use_cases.register_user import RegisterUser
from app.domain.entities.user import User
from app.domain.exceptions import DomainError
from app.domain.ports.password_hasher import PasswordHasher
from app.domain.ports.token_service import TokenService, TokenType
from app.domain.repositories.user_repository import UserRepository
from app.infrastructure.config.settings import Settings, get_settings
from app.infrastructure.database.repositories.sqlalchemy_user_repository import (
    SqlAlchemyUserRepository,
)
from app.infrastructure.database.session import get_db
from app.infrastructure.security.jwt_service import JWTService
from app.infrastructure.security.password_hasher import Argon2PasswordHasher

bearer_scheme = HTTPBearer(auto_error=False)


def get_user_repository(session: Annotated[AsyncSession, Depends(get_db)]) -> UserRepository:
    return SqlAlchemyUserRepository(session)


def get_password_hasher() -> PasswordHasher:
    return Argon2PasswordHasher()


def get_jwt_service(settings: Annotated[Settings, Depends(get_settings)]) -> TokenService:
    return JWTService(settings)


UserRepositoryDep = Annotated[UserRepository, Depends(get_user_repository)]
PasswordHasherDep = Annotated[PasswordHasher, Depends(get_password_hasher)]
TokenServiceDep = Annotated[TokenService, Depends(get_jwt_service)]


def get_register_user(users: UserRepositoryDep, hasher: PasswordHasherDep) -> RegisterUser:
    return RegisterUser(users, hasher)


def get_authenticate_user(
    users: UserRepositoryDep,
    hasher: PasswordHasherDep,
    jwt_service: TokenServiceDep,
) -> AuthenticateUser:
    return AuthenticateUser(users, hasher, jwt_service)


def get_refresh_tokens(users: UserRepositoryDep, jwt_service: TokenServiceDep) -> RefreshTokens:
    return RefreshTokens(users, jwt_service)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    users: UserRepositoryDep,
    jwt_service: TokenServiceDep,
) -> User:
    unauthorised = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "INVALID_TOKEN", "message": "Invalid or expired token"},
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None:
        raise unauthorised

    try:
        user_id = jwt_service.decode(credentials.credentials, TokenType.ACCESS)
        user = await users.find_by_id(user_id)
        if user is None:
            raise unauthorised
        user.ensure_can_log_in()
    except DomainError as exc:
        raise unauthorised from exc

    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]
