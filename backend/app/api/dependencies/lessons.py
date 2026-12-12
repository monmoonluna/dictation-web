"""Dependency wiring for the lesson library."""

from typing import Annotated

from fastapi import Depends

from app.api.dependencies.auth import AuditLogDep
from app.api.dependencies.jobs import UnitOfWorkDep
from app.api.dependencies.transcription import LessonRepositoryDep
from app.application.decorators import timed
from app.application.ports.media_storage import MediaStoragePort
from app.application.use_cases.manage_lessons import (
    CreateLesson,
    DeleteLesson,
    GetLesson,
    ListLessons,
    ListPublicLessons,
    SetVisibility,
    UpdateLesson,
)
from app.application.use_cases.read_lesson_media import ReadLessonMedia
from app.application.use_cases.upload_lesson import UploadLesson
from app.container import MediaStorageDep, Settings, SettingsDep


def get_list_lessons(lessons: LessonRepositoryDep) -> ListLessons:
    return timed(ListLessons(lessons))


def get_list_public_lessons(lessons: LessonRepositoryDep) -> ListPublicLessons:
    return timed(ListPublicLessons(lessons))


def get_get_lesson(lessons: LessonRepositoryDep) -> GetLesson:
    return timed(GetLesson(lessons))


def get_read_lesson_media(
    lessons: LessonRepositoryDep,
    storage: Annotated[MediaStoragePort, MediaStorageDep],
) -> ReadLessonMedia:
    return timed(ReadLessonMedia(lessons, storage))


def get_create_lesson(lessons: LessonRepositoryDep) -> CreateLesson:
    return timed(CreateLesson(lessons))


def get_update_lesson(lessons: LessonRepositoryDep) -> UpdateLesson:
    return timed(UpdateLesson(lessons))


def get_set_visibility(lessons: LessonRepositoryDep) -> SetVisibility:
    return timed(SetVisibility(lessons))


def get_delete_lesson(
    lessons: LessonRepositoryDep,
    storage: Annotated[MediaStoragePort, MediaStorageDep],
    uow: UnitOfWorkDep,
    audit: AuditLogDep,
) -> DeleteLesson:
    return timed(DeleteLesson(lessons, storage, uow, audit))


def get_upload_lesson(
    create_lesson: Annotated[CreateLesson, Depends(get_create_lesson)],
    storage: Annotated[MediaStoragePort, MediaStorageDep],
    uow: UnitOfWorkDep,
    settings: Annotated[Settings, SettingsDep],
) -> UploadLesson:
    return timed(
        UploadLesson(
            create_lesson=create_lesson,
            storage=storage,
            uow=uow,
            max_size_bytes=settings.max_upload_size_mb * 1024 * 1024,
        )
    )


ListLessonsDep = Annotated[ListLessons, Depends(get_list_lessons)]
ListPublicLessonsDep = Annotated[ListPublicLessons, Depends(get_list_public_lessons)]
GetLessonDep = Annotated[GetLesson, Depends(get_get_lesson)]
ReadLessonMediaDep = Annotated[ReadLessonMedia, Depends(get_read_lesson_media)]
CreateLessonDep = Annotated[CreateLesson, Depends(get_create_lesson)]
UpdateLessonDep = Annotated[UpdateLesson, Depends(get_update_lesson)]
SetVisibilityDep = Annotated[SetVisibility, Depends(get_set_visibility)]
DeleteLessonDep = Annotated[DeleteLesson, Depends(get_delete_lesson)]
UploadLessonDep = Annotated[UploadLesson, Depends(get_upload_lesson)]
