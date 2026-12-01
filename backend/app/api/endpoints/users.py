"""Profile and settings endpoints. Every route here requires a valid token."""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.dependencies.auth import (
    CurrentUserDep,
    get_change_password,
    get_read_settings,
    get_update_profile,
    get_update_settings,
)
from app.api.schemas.auth import UserResponse
from app.api.schemas.errors import AUTH_RESPONSES, VALIDATION_RESPONSE
from app.api.schemas.users import (
    ChangePasswordRequest,
    SettingsRequest,
    SettingsResponse,
    UpdateProfileRequest,
)
from app.application.use_cases.manage_profile import (
    ChangePassword,
    ChangePasswordCommand,
    UpdateProfile,
    UpdateProfileCommand,
)
from app.application.use_cases.manage_settings import (
    GetSettings,
    UpdateSettings,
    UpdateSettingsCommand,
)
from app.domain.entities.user import User

router = APIRouter(
    prefix="/users",
    tags=["users"],
    # Every route here needs a token, so 401/403 belong on all of them.
    responses={**AUTH_RESPONSES},
)


def _to_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email.value,
        full_name=user.full_name,
        is_active=user.is_active,
        role=user.role,
        created_at=user.created_at,
    )


@router.get(
    "/me",
    response_model=UserResponse,
    summary="The caller's profile",
)
async def read_me(current_user: CurrentUserDep) -> UserResponse:
    return _to_response(current_user)


@router.patch(
    "/me",
    response_model=UserResponse,
    summary="Update the caller's profile",
    responses={**VALIDATION_RESPONSE},
)
async def update_me(
    request: UpdateProfileRequest,
    current_user: CurrentUserDep,
    use_case: Annotated[UpdateProfile, Depends(get_update_profile)],
) -> UserResponse:
    user = await use_case.execute(
        UpdateProfileCommand(user_id=current_user.id, full_name=request.full_name)
    )
    return _to_response(user)


@router.post(
    "/me/password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change the caller's password",
    responses={**VALIDATION_RESPONSE},
)
async def change_my_password(
    request: ChangePasswordRequest,
    current_user: CurrentUserDep,
    use_case: Annotated[ChangePassword, Depends(get_change_password)],
) -> None:
    """Returns no body: every token issued before now stops working."""
    await use_case.execute(
        ChangePasswordCommand(
            user_id=current_user.id,
            current_password=request.current_password,
            new_password=request.new_password,
        )
    )


@router.get(
    "/me/settings",
    response_model=SettingsResponse,
    summary="The caller's practice settings",
)
async def read_my_settings(
    current_user: CurrentUserDep,
    use_case: Annotated[GetSettings, Depends(get_read_settings)],
) -> SettingsResponse:
    settings = await use_case.execute(current_user.id)
    return SettingsResponse(
        playback_speed=settings.playback_speed,
        difficulty=settings.difficulty,
    )


@router.put(
    "/me/settings",
    response_model=SettingsResponse,
    summary="Replace the caller's practice settings",
    responses={**VALIDATION_RESPONSE},
)
async def update_my_settings(
    request: SettingsRequest,
    current_user: CurrentUserDep,
    use_case: Annotated[UpdateSettings, Depends(get_update_settings)],
) -> SettingsResponse:
    settings = await use_case.execute(
        UpdateSettingsCommand(
            user_id=current_user.id,
            playback_speed=request.playback_speed,
            difficulty=request.difficulty,
        )
    )
    return SettingsResponse(
        playback_speed=settings.playback_speed,
        difficulty=settings.difficulty,
    )
