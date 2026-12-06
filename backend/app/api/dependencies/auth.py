"""Dependency wiring for auth and profile."""

from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.middleware.request_context import request_id_var
from app.application.decorators import timed
from app.application.use_cases.authenticate_user import AuthenticateUser
from app.application.use_cases.manage_profile import ChangePassword, UpdateProfile
from app.application.use_cases.manage_settings import GetSettings, UpdateSettings
from app.application.use_cases.refresh_tokens import RefreshTokens
from app.application.use_cases.register_user import RegisterUser
from app.domain.entities.user import User
from app.domain.exceptions import DomainError
from app.domain.ports.password_hasher import PasswordHasher
from app.domain.ports.token_service import TokenService, TokenType
from app.domain.repositories.audit_log import AuditLog
from app.domain.repositories.user_repository import UserRepository
from app.domain.repositories.user_settings_repository import UserSettingsRepository
from app.domain.value_objects.role import Role
from app.infrastructure.config.settings import Settings, get_settings
from app.infrastructure.database.repositories.sqlalchemy_audit_log import SqlAlchemyAuditLog
from app.infrastructure.database.repositories.sqlalchemy_user_repository import (
    SqlAlchemyUserRepository,
)
from app.infrastructure.database.repositories.sqlalchemy_user_settings_repository import (
    SqlAlchemyUserSettingsRepository,
)
from app.infrastructure.database.session import get_db
from app.infrastructure.security.jwt_service import JWTService
from app.infrastructure.security.password_hasher import Argon2PasswordHasher

bearer_scheme = HTTPBearer(auto_error=False)


# --- providers -------------------------------------------------------------


def get_user_repository(session: Annotated[AsyncSession, Depends(get_db)]) -> UserRepository:
    return SqlAlchemyUserRepository(session)


def get_settings_repository(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> UserSettingsRepository:
    return SqlAlchemyUserSettingsRepository(session)


def get_audit_log(session: Annotated[AsyncSession, Depends(get_db)]) -> AuditLog:
    """On the request's own session, so an entry commits with the change it
    describes or not at all. Each entry carries the request id, which is what
    ties it to the access log line."""
    request_id = request_id_var.get()
    return SqlAlchemyAuditLog(session, request_id=None if request_id == "-" else request_id)


def get_password_hasher() -> PasswordHasher:
    return Argon2PasswordHasher()


def get_jwt_service(settings: Annotated[Settings, Depends(get_settings)]) -> TokenService:
    return JWTService(settings)


UserRepositoryDep = Annotated[UserRepository, Depends(get_user_repository)]
SettingsRepositoryDep = Annotated[UserSettingsRepository, Depends(get_settings_repository)]
AuditLogDep = Annotated[AuditLog, Depends(get_audit_log)]
PasswordHasherDep = Annotated[PasswordHasher, Depends(get_password_hasher)]
TokenServiceDep = Annotated[TokenService, Depends(get_jwt_service)]


# --- current user ----------------------------------------------------------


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
        claims = jwt_service.decode(credentials.credentials, TokenType.ACCESS)
        user = await users.find_by_id(claims.user_id)
        if user is None:
            raise unauthorised
        if user.was_issued_before_password_change(claims.issued_at):
            raise unauthorised
        user.ensure_can_log_in()
    except DomainError as exc:
        raise unauthorised from exc

    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]


def require_role(*allowed: Role):
    """Role is read from the database, never from the token.

    Putting the role in the JWT would keep a demoted admin privileged until
    their token expired.
    """

    async def checker(current_user: CurrentUserDep) -> User:
        if current_user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "FORBIDDEN",
                    "message": "This action requires a different role",
                },
            )
        return current_user

    return checker


AdminDep = Annotated[User, Depends(require_role(Role.ADMIN))]


# --- use cases -------------------------------------------------------------


def get_register_user(users: UserRepositoryDep, hasher: PasswordHasherDep) -> RegisterUser:
    return timed(RegisterUser(users, hasher))


def get_authenticate_user(
    users: UserRepositoryDep,
    hasher: PasswordHasherDep,
    jwt_service: TokenServiceDep,
) -> AuthenticateUser:
    return timed(AuthenticateUser(users, hasher, jwt_service))


def get_refresh_tokens(users: UserRepositoryDep, jwt_service: TokenServiceDep) -> RefreshTokens:
    return timed(RefreshTokens(users, jwt_service))


def get_update_profile(users: UserRepositoryDep) -> UpdateProfile:
    return timed(UpdateProfile(users))


def get_change_password(
    users: UserRepositoryDep, hasher: PasswordHasherDep, audit: AuditLogDep
) -> ChangePassword:
    return timed(ChangePassword(users, hasher, audit))


def get_read_settings(settings: SettingsRepositoryDep) -> GetSettings:
    return timed(GetSettings(settings))


def get_update_settings(settings: SettingsRepositoryDep) -> UpdateSettings:
    return timed(UpdateSettings(settings))
