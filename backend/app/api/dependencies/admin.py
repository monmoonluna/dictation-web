"""Dependency wiring for the admin endpoints."""

from datetime import timedelta
from typing import Annotated

from fastapi import Depends

from app.api.dependencies.auth import AuditLogDep, UserRepositoryDep
from app.api.dependencies.jobs import JobRepositoryDep
from app.api.dependencies.transcription import LessonRepositoryDep
from app.application.decorators import timed
from app.application.use_cases.manage_admin import (
    ApproveLesson,
    ListActiveJobs,
    ListAuditLog,
    ListLessonsForAdmin,
    ListUsers,
    UpdateUserAccess,
)
from app.infrastructure.config.settings import Settings, get_settings


def get_list_users(users: UserRepositoryDep) -> ListUsers:
    return timed(ListUsers(users))


def get_update_user_access(users: UserRepositoryDep, audit: AuditLogDep) -> UpdateUserAccess:
    return timed(UpdateUserAccess(users, audit))


def get_list_lessons_for_admin(lessons: LessonRepositoryDep) -> ListLessonsForAdmin:
    return timed(ListLessonsForAdmin(lessons))


def get_approve_lesson(lessons: LessonRepositoryDep, audit: AuditLogDep) -> ApproveLesson:
    return timed(ApproveLesson(lessons, audit))


def get_list_audit_log(audit: AuditLogDep) -> ListAuditLog:
    return timed(ListAuditLog(audit))


def get_list_active_jobs(
    jobs: JobRepositoryDep,
    settings: Annotated[Settings, Depends(get_settings)],
) -> ListActiveJobs:
    return timed(
        ListActiveJobs(jobs, stalled_after=timedelta(seconds=settings.job_stalled_after_seconds))
    )


ListUsersDep = Annotated[ListUsers, Depends(get_list_users)]
UpdateUserAccessDep = Annotated[UpdateUserAccess, Depends(get_update_user_access)]
ListLessonsForAdminDep = Annotated[ListLessonsForAdmin, Depends(get_list_lessons_for_admin)]
ApproveLessonDep = Annotated[ApproveLesson, Depends(get_approve_lesson)]
ListActiveJobsDep = Annotated[ListActiveJobs, Depends(get_list_active_jobs)]
ListAuditLogDep = Annotated[ListAuditLog, Depends(get_list_audit_log)]
