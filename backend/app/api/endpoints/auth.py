"""Auth endpoints.

Paths are relative: the /api/v1 prefix is added once in app/main.py.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse

from app.api.dependencies.auth import (
    AuditLogDep,
    CurrentUserDep,
    get_authenticate_user,
    get_refresh_tokens,
    get_register_user,
)
from app.api.dependencies.rate_limit import (
    LoginAddressRateLimitDep,
    LoginRateLimitDep,
    client_address,
)
from app.api.middleware.error_handlers import domain_error_response
from app.api.schemas.auth import (
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPairResponse,
    UserResponse,
)
from app.api.schemas.errors import (
    AUTH_RESPONSES,
    CONFLICT_RESPONSE,
    CREDENTIALS_RESPONSE,
    RATE_LIMIT_RESPONSE,
    REFRESH_RESPONSE,
    VALIDATION_RESPONSE,
)
from app.application.use_cases.authenticate_user import AuthenticateUser
from app.application.use_cases.refresh_tokens import RefreshTokens
from app.application.use_cases.register_user import RegisterUser, RegisterUserCommand
from app.domain.entities.audit_entry import AuditEntry
from app.domain.exceptions import InactiveUserError, InvalidCredentialsError
from app.domain.value_objects.audit_action import AuditAction

router = APIRouter(
    prefix="/auth",
    tags=["auth"],
    # 422 is declared per route, not here: a GET with no body cannot
    # return one, and claiming it would be the same kind of lie this
    # file exists to remove.
)


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an account",
    responses={**CONFLICT_RESPONSE, **VALIDATION_RESPONSE},
)
async def register(
    request: RegisterRequest,
    use_case: Annotated[RegisterUser, Depends(get_register_user)],
) -> UserResponse:
    user = await use_case.execute(
        RegisterUserCommand(
            email=request.email,
            password=request.password,
            full_name=request.full_name,
        )
    )
    return UserResponse(
        id=user.id,
        email=user.email.value,
        full_name=user.full_name,
        is_active=user.is_active,
        role=user.role,
        created_at=user.created_at,
    )


@router.post(
    "/login",
    response_model=TokenPairResponse,
    summary="Exchange email and password for an access/refresh pair",
    responses={
        **CREDENTIALS_RESPONSE,
        **RATE_LIMIT_RESPONSE,
        **VALIDATION_RESPONSE,
        403: AUTH_RESPONSES[403],
    },
)
async def login(
    request: LoginRequest,
    http_request: Request,
    rate_limit: LoginRateLimitDep,
    address_rate_limit: LoginAddressRateLimitDep,
    use_case: Annotated[AuthenticateUser, Depends(get_authenticate_user)],
    audit: AuditLogDep,
) -> TokenPairResponse | JSONResponse:
    """Apply per-address and per-address/email budgets to every login attempt.

    Check the pair first, so calls already refused for one email do not spend
    the shared address budget. The address budget limits audit growth when an
    attacker rotates emails; its higher threshold accounts for clients behind
    a NAT.
    """
    address = client_address(http_request)
    await rate_limit.check(f"{address}|{request.email.strip().lower()}")
    await address_rate_limit.check(address)
    try:
        tokens = await use_case.execute(request.email, request.password)
    except (InvalidCredentialsError, InactiveUserError) as exc:
        await audit.record(
            AuditEntry.of(
                AuditAction.AUTH_LOGIN_FAILED,
                actor_id=None,
                actor_email=None,
                target_id=None,
                target_label=request.email.strip().lower(),
            )
        )
        # Return rather than raise so the audit write commits with the request.
        # Use the shared mapper to keep this response aligned with the handler.
        return domain_error_response(exc)
    return TokenPairResponse(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
    )


@router.post(
    "/refresh",
    response_model=TokenPairResponse,
    summary="Exchange a refresh token for a new pair",
    responses={**REFRESH_RESPONSE, **VALIDATION_RESPONSE},
)
async def refresh(
    request: RefreshRequest,
    use_case: Annotated[RefreshTokens, Depends(get_refresh_tokens)],
) -> TokenPairResponse:
    tokens = await use_case.execute(request.refresh_token)
    return TokenPairResponse(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
    )


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Deprecated: use GET /users/me",
    deprecated=True,
    responses={**AUTH_RESPONSES},
)
async def me(current_user: CurrentUserDep) -> UserResponse:
    return UserResponse(
        id=current_user.id,
        email=current_user.email.value,
        full_name=current_user.full_name,
        is_active=current_user.is_active,
        role=current_user.role,
        created_at=current_user.created_at,
    )
