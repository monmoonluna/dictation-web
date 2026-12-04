"""Root API router. Each module registers its own sub-router here."""

from fastapi import APIRouter

from app.api.endpoints import (
    admin,
    auth,
    health,
    job_control,
    jobs,
    lessons,
    practice,
    stats,
    users,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(lessons.router)
api_router.include_router(practice.router)
api_router.include_router(practice.lessons_router)
api_router.include_router(stats.router)
# Two routers, one feature: POST /lessons/{id}/jobs and GET /jobs/{id}.
api_router.include_router(jobs.lesson_jobs_router)
api_router.include_router(jobs.router)
api_router.include_router(admin.router)
api_router.include_router(job_control.router)
