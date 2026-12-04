/**
 * Lesson field limits enforced by the backend, mirrored here so the edit
 * form can reject input before a 422 comes back.
 * - `MAX_TITLE_LENGTH` in backend/app/api/schemas/lessons.py
 * - `MAX_TAGS` in backend/app/domain/entities/lesson.py
 */
export const LESSON_TITLE_MAX_LENGTH = 200
export const LESSON_MAX_TAGS = 10
