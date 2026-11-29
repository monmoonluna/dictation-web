"""Root API router. Each module registers its own sub-router here."""

from fastapi import APIRouter

from app.api.endpoints import auth, health, users

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
