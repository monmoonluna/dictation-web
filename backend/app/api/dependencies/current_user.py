"""Temporary debug authentication dependency until Auth module lands."""

from uuid import UUID

from fastapi import Depends, Header, HTTPException, status

from app.infrastructure.config.settings import Settings, get_settings

_ALLOWED_ENVS = {"development", "test"}


async def get_current_user_id(
    debug_user_id: str | None = Header(default=None, alias="X-Debug-User-Id"),
    settings: Settings = Depends(get_settings),
) -> UUID:
    """Resolve user id from X-Debug-User-Id in development/test environments only."""
    if settings.app_env not in _ALLOWED_ENVS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"detail": "Authentication required.", "code": "UNAUTHORIZED"},
        )
    if not debug_user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"detail": "Missing X-Debug-User-Id header.", "code": "UNAUTHORIZED"},
        )
    try:
        return UUID(debug_user_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"detail": "Invalid X-Debug-User-Id header.", "code": "UNAUTHORIZED"},
        ) from exc
