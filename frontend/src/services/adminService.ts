import { apiClient, type QueryParams } from '@/patterns/proxy'
import {
  LESSON_VISIBILITY,
  pageToOffset,
  type AdminJob,
  type AdminJobResponseDto,
  type AdminJobsPage,
  type AdminAuditAction,
  type AdminAuditLogEntry,
  type AdminAuditLogResponseDto,
  type AdminAuditLogsPage,
  type AdminLessonsPage,
  type AdminUsersPage,
  type LessonResponseDto,
  type LessonSummary,
  type PaginatedResponse,
  type UpdateAdminUserInput,
  type UpdateAdminUserRequestDto,
  type User,
  type UserDto,
} from '@/types'
import { mapUserDtoToUser } from './authService'
import { mapLessonDtoToLessonSummary } from './lessonService'

const ADMIN_CACHE_TTL_MS = 15_000
const DEFAULT_ADMIN_PAGE_SIZE = 20

export interface AdminPaginationOptions {
  page?: number
  pageSize?: number
  signal?: AbortSignal
  forceRefresh?: boolean
}

export interface ListAdminJobsOptions extends AdminPaginationOptions {
  stalledOnly?: boolean
}

export interface ListAdminAuditLogsOptions extends AdminPaginationOptions {
  action?: AdminAuditAction
}

/**
 * Normalizes an admin list response into a page. Contract section 4.4 promises
 * `{ items, total, limit, offset }`; a bare array carries no `total`, so a
 * full page is treated as "there may be more" to keep Next reachable.
 */
function toPage<TDto, TItem>(
  response: PaginatedResponse<TDto> | TDto[],
  pagination: { limit: number; offset: number },
  mapItem: (dto: TDto) => TItem,
): PaginatedResponse<TItem> {
  if (Array.isArray(response)) {
    const mayHaveMore = response.length >= pagination.limit
    return {
      items: response.map(mapItem),
      total: pagination.offset + response.length + (mayHaveMore ? 1 : 0),
      limit: pagination.limit,
      offset: pagination.offset,
    }
  }

  return {
    items: response.items.map(mapItem),
    total: response.total,
    limit: response.limit,
    offset: response.offset,
  }
}

/**
 * Anti-corruption mapper converting snake_case `AdminJobResponseDto`
 * into Frontend camelCase `AdminJob`.
 */
export function mapAdminJobDtoToAdminJob(dto: AdminJobResponseDto): AdminJob {
  return {
    jobId: dto.job_id,
    lessonId: dto.lesson_id,
    lessonTitle: dto.lesson_title ?? null,
    ownerEmail: dto.owner_email ?? null,
    status: dto.status,
    attempt: dto.attempt,
    maxAttempts: dto.max_attempts,
    version: dto.version,
    error: dto.error ?? null,
    errorKind: dto.error_kind ?? null,
    cancelRequested: Boolean(dto.cancel_requested),
    isStalled: Boolean(dto.is_stalled),
    createdAt: dto.created_at,
    updatedAt: dto.updated_at,
  }
}

export function mapAdminAuditLogDtoToEntry(
  dto: AdminAuditLogResponseDto,
): AdminAuditLogEntry {
  return {
    id: dto.id,
    occurredAt: dto.occurred_at,
    action: dto.action,
    actorId: dto.actor_id,
    actorEmail: dto.actor_email,
    targetType: dto.target_type,
    targetId: dto.target_id,
    targetLabel: dto.target_label,
    details: dto.details,
    requestId: dto.request_id,
  }
}

/**
 * Admin domain service backed exclusively by `apiClient` (Proxy Pattern #15).
 * Contract-aligned with `docs/api-contract.md` §4.4 (`/admin/*` endpoints).
 */
export const adminService = {
  async listUsers(options?: AdminPaginationOptions): Promise<AdminUsersPage> {
    if (options?.forceRefresh) {
      apiClient.invalidateCache('/admin/users')
    }

    const pagination = pageToOffset(
      options?.page ?? 1,
      options?.pageSize ?? DEFAULT_ADMIN_PAGE_SIZE,
    )

    const response = await apiClient.get<
      PaginatedResponse<UserDto> | UserDto[]
    >('/admin/users', {
      query: { limit: pagination.limit, offset: pagination.offset },
      cacheTtlMs: ADMIN_CACHE_TTL_MS,
      retries: 1,
      signal: options?.signal,
      silentError: true,
    })

    return toPage(response, pagination, mapUserDtoToUser)
  },

  async updateUser(
    userId: string,
    input: UpdateAdminUserInput,
    options?: { signal?: AbortSignal },
  ): Promise<User> {
    const payload: UpdateAdminUserRequestDto = {}
    if (input.isActive !== undefined) {
      payload.is_active = input.isActive
    }
    if (input.role !== undefined) {
      payload.role = input.role
    }

    const dto = await apiClient.patch<UserDto>(
      `/admin/users/${encodeURIComponent(userId)}`,
      payload,
      {
        signal: options?.signal,
        silentError: true,
      },
    )
    apiClient.invalidateCache('/admin')
    return mapUserDtoToUser(dto)
  },

  async listPendingLessons(
    options?: AdminPaginationOptions,
  ): Promise<AdminLessonsPage> {
    if (options?.forceRefresh) {
      apiClient.invalidateCache('/admin/lessons')
    }

    const pagination = pageToOffset(
      options?.page ?? 1,
      options?.pageSize ?? DEFAULT_ADMIN_PAGE_SIZE,
    )

    const response = await apiClient.get<
      PaginatedResponse<LessonResponseDto> | LessonResponseDto[]
    >('/admin/lessons', {
      query: {
        visibility: LESSON_VISIBILITY.PENDING_REVIEW,
        limit: pagination.limit,
        offset: pagination.offset,
      },
      cacheTtlMs: ADMIN_CACHE_TTL_MS,
      retries: 1,
      signal: options?.signal,
      silentError: true,
    })

    return toPage(response, pagination, mapLessonDtoToLessonSummary)
  },

  async approveLesson(
    lessonId: string,
    options?: { signal?: AbortSignal },
  ): Promise<LessonSummary> {
    const dto = await apiClient.post<LessonResponseDto>(
      `/admin/lessons/${encodeURIComponent(lessonId)}/approve`,
      undefined,
      {
        signal: options?.signal,
        silentError: true,
      },
    )
    apiClient.invalidateCache('/admin')
    apiClient.invalidateCache('/lessons')
    return mapLessonDtoToLessonSummary(dto)
  },

  /**
   * Running and stalled jobs (contract section 4.4). The response is used as
   * is: filtering after pagination would make `items` disagree with `total`.
   */
  async listJobs(options?: ListAdminJobsOptions): Promise<AdminJobsPage> {
    if (options?.forceRefresh) {
      apiClient.invalidateCache('/admin/jobs')
    }

    const pagination = pageToOffset(
      options?.page ?? 1,
      options?.pageSize ?? DEFAULT_ADMIN_PAGE_SIZE,
    )
    const query: QueryParams = {
      limit: pagination.limit,
      offset: pagination.offset,
    }
    if (options?.stalledOnly) {
      query.stalled = true
    }

    const response = await apiClient.get<
      PaginatedResponse<AdminJobResponseDto> | AdminJobResponseDto[]
    >('/admin/jobs', {
      query,
      cacheTtlMs: ADMIN_CACHE_TTL_MS,
      retries: 1,
      signal: options?.signal,
      silentError: true,
    })

    return toPage(response, pagination, mapAdminJobDtoToAdminJob)
  },

  async listAuditLogs(
    options?: ListAdminAuditLogsOptions,
  ): Promise<AdminAuditLogsPage> {
    if (options?.forceRefresh) {
      apiClient.invalidateCache('/admin/audit-logs')
    }

    const pagination = pageToOffset(
      options?.page ?? 1,
      options?.pageSize ?? DEFAULT_ADMIN_PAGE_SIZE,
    )
    const query: QueryParams = {
      limit: pagination.limit,
      offset: pagination.offset,
    }
    if (options?.action) {
      query.action = options.action
    }

    const response = await apiClient.get<
      PaginatedResponse<AdminAuditLogResponseDto> | AdminAuditLogResponseDto[]
    >('/admin/audit-logs', {
      query,
      cacheTtlMs: ADMIN_CACHE_TTL_MS,
      retries: 1,
      signal: options?.signal,
      silentError: true,
    })

    return toPage(response, pagination, mapAdminAuditLogDtoToEntry)
  },
}
