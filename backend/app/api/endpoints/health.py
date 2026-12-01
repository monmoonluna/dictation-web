"""Liveness and readiness endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.config.settings import Settings, get_settings
from app.infrastructure.database.session import get_db

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Declared rather than returning a bare dict, so the contract shows the keys."""

    status: str
    app: str
    env: str


class DatabaseHealthResponse(BaseModel):
    status: str
    database: str


@router.get("/health", response_model=HealthResponse, summary="Liveness check")
async def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Cheap check that the process is up."""
    return HealthResponse(status="ok", app=settings.app_name, env=settings.app_env)


@router.get(
    "/health/db",
    response_model=DatabaseHealthResponse,
    summary="Readiness check (database reachable)",
)
async def health_db(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> DatabaseHealthResponse:
    """Check that the database accepts queries."""
    await session.execute(text("SELECT 1"))
    return DatabaseHealthResponse(status="ok", database="reachable")
