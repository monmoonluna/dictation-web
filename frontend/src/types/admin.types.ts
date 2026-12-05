import type { User, UserRole } from './auth.types'
import type { PaginatedResponse } from './common.types'
import type { JobResponseDto, JobStatus } from './job.types'
import type { LessonSummary } from './lesson.types'

export type AdminAuditAction =
  | 'user.access_changed'
  | 'user.password_changed'
  | 'lesson.approved'

export interface AdminAuditLogResponseDto {
  id: string
  occurred_at: string
  action: AdminAuditAction
  actor_id: string | null
  actor_email: string | null
  target_type: string
  target_id: string | null
  target_label: string | null
  details: Record<string, unknown>
  request_id: string | null
}

export interface AdminAuditLogEntry {
  id: string
  occurredAt: string
  action: AdminAuditAction
  actorId: string | null
  actorEmail: string | null
  targetType: string
  targetId: string | null
  targetLabel: string | null
  details: Record<string, unknown>
  requestId: string | null
}

/** Wire payload for `PATCH /admin/users/{id}` (`docs/api-contract.md` §4.4). */
export interface UpdateAdminUserRequestDto {
  is_active?: boolean
  role?: UserRole
}

/** Frontend camelCase input for updating an account from the Admin Console. */
export interface UpdateAdminUserInput {
  isActive?: boolean
  role?: UserRole
}

/** Wire DTO for `GET /admin/jobs` extending `JobResponseDto` with monitor metadata. */
export type AdminJobResponseDto = JobResponseDto & {
  lesson_title?: string | null
  owner_email?: string | null
  is_stalled?: boolean
}

/** Frontend camelCase domain model for an active or stalled background job in Admin Monitor. */
export interface AdminJob {
  jobId: string
  lessonId: string
  lessonTitle: string | null
  ownerEmail: string | null
  status: JobStatus
  attempt: number
  maxAttempts: number
  version: number
  error: string | null
  errorKind: string | null
  cancelRequested: boolean
  isStalled: boolean
  createdAt: string
  updatedAt: string
}

export type AdminUsersPage = PaginatedResponse<User>
export type AdminLessonsPage = PaginatedResponse<LessonSummary>
export type AdminJobsPage = PaginatedResponse<AdminJob>
export type AdminAuditLogsPage = PaginatedResponse<AdminAuditLogEntry>
