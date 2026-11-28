"""Root API router. Each module registers its own sub-router here."""

from fastapi import APIRouter

from app.api.endpoints import health, practice, stats

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(practice.router)
api_router.include_router(stats.router)
