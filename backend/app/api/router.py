"""Root API router. Each module registers its own sub-router here."""

from fastapi import APIRouter

from app.api.endpoints import auth, health, lessons, practice, stats, users

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(lessons.router)
api_router.include_router(practice.router)
api_router.include_router(practice.lessons_router)
api_router.include_router(stats.router)
