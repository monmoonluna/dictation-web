import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  apiClient,
  ApiError,
  MOCK_ADMIN_CREDENTIALS,
  MOCK_DEMO_CREDENTIALS,
  resetMockHttpClient,
} from '@/patterns/proxy'
import { adminService, authService, lessonService } from '@/services'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import {
  JOB_STATUS,
  LESSON_VISIBILITY,
  USER_ROLES,
  type AdminJobResponseDto,
  type AdminAuditLogResponseDto,
  type JobStatus,
  type UserDto,
} from '@/types'

function makeJobDto(jobId: string, status: JobStatus): AdminJobResponseDto {
  return {
    job_id: jobId,
    lesson_id: 'lesson-1',
    status,
    attempt: 1,
    max_attempts: 3,
    version: 1,
    error: null,
    error_kind: null,
    cancel_requested: false,
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
  } as unknown as AdminJobResponseDto
}

describe('adminService & mock /admin/* RBAC routes', () => {
  beforeEach(() => {
    useAppConfigStore.getState().resetConfig()
    useAuthStore.getState().clearSession()
    resetMockHttpClient()
    apiClient.invalidateCache()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('rejects unauthenticated requests with 401 INVALID_TOKEN', async () => {
    await expect(adminService.listUsers()).rejects.toMatchObject({
      status: 401,
      code: 'INVALID_TOKEN',
    } satisfies Partial<ApiError>)

    await expect(adminService.listPendingLessons()).rejects.toMatchObject({
      status: 401,
      code: 'INVALID_TOKEN',
    } satisfies Partial<ApiError>)

    await expect(adminService.listJobs()).rejects.toMatchObject({
      status: 401,
      code: 'INVALID_TOKEN',
    } satisfies Partial<ApiError>)

    await expect(adminService.listAuditLogs()).rejects.toMatchObject({
      status: 401,
      code: 'INVALID_TOKEN',
    } satisfies Partial<ApiError>)
  })

  it('rejects signed-in non-admin learner with 403 FORBIDDEN on all admin endpoints', async () => {
    await authService.login(
      MOCK_DEMO_CREDENTIALS.email,
      MOCK_DEMO_CREDENTIALS.password,
    )

    await expect(adminService.listUsers()).rejects.toMatchObject({
      status: 403,
      code: 'FORBIDDEN',
    } satisfies Partial<ApiError>)

    await expect(adminService.listPendingLessons()).rejects.toMatchObject({
      status: 403,
      code: 'FORBIDDEN',
    } satisfies Partial<ApiError>)

    await expect(adminService.listJobs()).rejects.toMatchObject({
      status: 403,
      code: 'FORBIDDEN',
    } satisfies Partial<ApiError>)

    await expect(adminService.listAuditLogs()).rejects.toMatchObject({
      status: 403,
      code: 'FORBIDDEN',
    } satisfies Partial<ApiError>)
  })

  it('paginates users, enforces self-lockout/self-demotion guard, and blocks locked learner login with 403 USER_INACTIVE', async () => {
    const adminSession = await authService.login(
      MOCK_ADMIN_CREDENTIALS.email,
      MOCK_ADMIN_CREDENTIALS.password,
    )
    expect(adminSession.user.role).toBe(USER_ROLES.ADMIN)

    const page1 = await adminService.listUsers({ page: 1, pageSize: 2 })
    expect(page1.limit).toBe(2)
    expect(page1.offset).toBe(0)
    expect(page1.total).toBeGreaterThanOrEqual(4)
    expect(page1.items).toHaveLength(2)

    const page2 = await adminService.listUsers({ page: 2, pageSize: 2 })
    expect(page2.limit).toBe(2)
    expect(page2.offset).toBe(2)
    expect(page2.items).toHaveLength(2)

    const allUsers = await adminService.listUsers({ page: 1, pageSize: 20 })
    const learner = allUsers.items.find(
      (u) => u.email === MOCK_DEMO_CREDENTIALS.email,
    )
    expect(learner).toBeDefined()
    expect(learner?.isActive).toBe(true)

    // Self-lockout and self-demotion must be rejected with 403 FORBIDDEN
    await expect(
      adminService.updateUser(adminSession.user.id, { isActive: false }),
    ).rejects.toMatchObject({
      status: 403,
      code: 'FORBIDDEN',
    } satisfies Partial<ApiError>)

    await expect(
      adminService.updateUser(adminSession.user.id, { role: USER_ROLES.USER }),
    ).rejects.toMatchObject({
      status: 403,
      code: 'FORBIDDEN',
    } satisfies Partial<ApiError>)

    // Lock learner account -> refresh fails with 403 USER_INACTIVE and subsequent login fails with 403 USER_INACTIVE
    const locked = await adminService.updateUser(learner!.id, {
      isActive: false,
    })
    expect(locked.isActive).toBe(false)

    await expect(
      apiClient.post(
        '/auth/refresh',
        { refresh_token: `mock-refresh-token:${MOCK_DEMO_CREDENTIALS.email}` },
        { skipAuth: true, silentError: true },
      ),
    ).rejects.toMatchObject({
      status: 403,
      code: 'USER_INACTIVE',
    } satisfies Partial<ApiError>)

    await expect(
      apiClient.post(
        '/auth/refresh',
        { refresh_token: 'mock-refresh-token:ghost@example.com' },
        { skipAuth: true, silentError: true },
      ),
    ).rejects.toMatchObject({
      status: 401,
      code: 'INVALID_TOKEN',
    } satisfies Partial<ApiError>)

    authService.logout()
    await expect(
      authService.login(
        MOCK_DEMO_CREDENTIALS.email,
        MOCK_DEMO_CREDENTIALS.password,
      ),
    ).rejects.toMatchObject({
      status: 403,
      code: 'USER_INACTIVE',
    } satisfies Partial<ApiError>)
  })

  it('lists only pending_review lessons, approves them to public, and invalidates /lessons cache immediately', async () => {
    await authService.login(
      MOCK_ADMIN_CREDENTIALS.email,
      MOCK_ADMIN_CREDENTIALS.password,
    )

    // Prime the library GET cache before approval
    const { lessons: lessonsBefore } = await lessonService.listLibraryLessons()
    const pendingPage = await adminService.listPendingLessons()
    expect(pendingPage.items.length).toBeGreaterThan(0)
    expect(
      pendingPage.items.every(
        (lesson) => lesson.visibility === LESSON_VISIBILITY.PENDING_REVIEW,
      ),
    ).toBe(true)

    const target = pendingPage.items[0]!
    // Another user's pending lesson is neither the admin's own nor public yet.
    expect(lessonsBefore.some((lesson) => lesson.id === target.id)).toBe(false)

    const approved = await adminService.approveLesson(target.id)
    expect(approved.id).toBe(target.id)
    expect(approved.visibility).toBe(LESSON_VISIBILITY.PUBLIC)

    const auditPage = await adminService.listAuditLogs({
      action: 'lesson.approved',
      forceRefresh: true,
    })
    expect(auditPage.items[0]?.details).toEqual({ owner_id: target.ownerId })

    // Cache must be invalidated so the library immediately shows the approved lesson
    const { lessons: lessonsAfter } = await lessonService.listLibraryLessons()
    expect(
      lessonsAfter.find((lesson) => lesson.id === target.id)?.visibility,
    ).toBe(LESSON_VISIBILITY.PUBLIC)

    const pendingAfter = await adminService.listPendingLessons()
    expect(
      pendingAfter.items.some((lesson) => lesson.id === target.id),
    ).toBe(false)
  })

  it('lists active and stalled monitor jobs and filters by stalledOnly', async () => {
    await authService.login(
      MOCK_ADMIN_CREDENTIALS.email,
      MOCK_ADMIN_CREDENTIALS.password,
    )

    const getSpy = vi.spyOn(apiClient, 'get')
    const allJobs = await adminService.listJobs({ page: 2, pageSize: 5 })
    expect(getSpy).toHaveBeenLastCalledWith(
      '/admin/jobs',
      expect.objectContaining({ query: { limit: 5, offset: 5 } }),
    )
    expect(allJobs.limit).toBe(5)
    expect(allJobs.offset).toBe(5)

    const firstPage = await adminService.listJobs()
    expect(firstPage.total).toBeGreaterThanOrEqual(2)
    expect(firstPage.items.some((job) => !job.isStalled)).toBe(true)
    expect(firstPage.items.some((job) => job.isStalled)).toBe(true)

    const stalledJobs = await adminService.listJobs({ stalledOnly: true })
    expect(getSpy).toHaveBeenLastCalledWith(
      '/admin/jobs',
      expect.objectContaining({
        query: { limit: 20, offset: 0, stalled: true },
      }),
    )
    expect(stalledJobs.items.length).toBeGreaterThanOrEqual(1)
    expect(stalledJobs.items.every((job) => job.isStalled)).toBe(true)
  })

  it('approves any pending_review lesson regardless of processing status, like Lesson.approve()', async () => {
    await authService.login(
      MOCK_ADMIN_CREDENTIALS.email,
      MOCK_ADMIN_CREDENTIALS.password,
    )
    await expect(
      adminService.approveLesson('daily-coffee-talk'),
    ).rejects.toMatchObject({ status: 400, code: 'INVALID_LESSON' })
    await expect(
      adminService.approveLesson('interview-prep-behavioral'),
    ).resolves.toMatchObject({ visibility: LESSON_VISIBILITY.PUBLIC })
  })

  it('keeps job items and total consistent by using the page as returned', async () => {
    vi.spyOn(apiClient, 'get').mockResolvedValueOnce({
      items: [
        makeJobDto('job-running', JOB_STATUS.TRANSCRIBING),
        makeJobDto('job-pending', JOB_STATUS.PENDING),
      ],
      total: 12,
      limit: 2,
      offset: 4,
    })

    const page = await adminService.listJobs({ page: 3, pageSize: 2 })
    expect(page.items.map((job) => job.jobId)).toEqual([
      'job-running',
      'job-pending',
    ])
    expect(page).toMatchObject({ total: 12, limit: 2, offset: 4 })
  })

  it('never lists finished jobs from the mock /admin/jobs, so totals match rows', async () => {
    await authService.login(
      MOCK_ADMIN_CREDENTIALS.email,
      MOCK_ADMIN_CREDENTIALS.password,
    )
    const page = await adminService.listJobs({ pageSize: 100 })
    expect(page.items).toHaveLength(page.total)
    expect(
      page.items.every(
        (job) =>
          job.status !== JOB_STATUS.DONE &&
          job.status !== JOB_STATUS.FAILED &&
          job.status !== JOB_STATUS.CANCELLED,
      ),
    ).toBe(true)
  })

  it('keeps Next reachable when the backend returns a bare full-page array', async () => {
    const fullPage: UserDto[] = Array.from({ length: 10 }, (_, index) => ({
      id: `user-${index}`,
      email: `user-${index}@example.com`,
      full_name: `User ${index}`,
      is_active: true,
      role: USER_ROLES.USER,
      created_at: '2026-01-01T00:00:00Z',
    }))
    vi.spyOn(apiClient, 'get').mockResolvedValueOnce(fullPage)

    const page = await adminService.listUsers({ page: 1, pageSize: 10 })
    expect(page.items).toHaveLength(10)
    expect(page.total).toBeGreaterThan(10)

    vi.spyOn(apiClient, 'get').mockResolvedValueOnce(fullPage.slice(0, 3))
    const lastPage = await adminService.listUsers({ page: 2, pageSize: 10 })
    expect(lastPage.total).toBe(13)
  })

  it('maps and filters paginated audit log entries', async () => {
    await authService.login(
      MOCK_ADMIN_CREDENTIALS.email,
      MOCK_ADMIN_CREDENTIALS.password,
    )
    const getSpy = vi.spyOn(apiClient, 'get').mockResolvedValueOnce({
      items: [
        {
          id: 'audit-1',
          occurred_at: '2026-12-01T00:00:00Z',
          action: 'user.access_changed',
          actor_id: 'admin-1',
          actor_email: 'admin@example.com',
          target_type: 'user',
          target_id: 'user-1',
          target_label: 'learner@example.com',
          details: { is_active: { from: true, to: false } },
          request_id: 'request-1',
        } satisfies AdminAuditLogResponseDto,
      ],
      total: 1,
      limit: 5,
      offset: 5,
    })

    const page = await adminService.listAuditLogs({
      page: 2,
      pageSize: 5,
      action: 'user.access_changed',
    })

    expect(getSpy).toHaveBeenLastCalledWith(
      '/admin/audit-logs',
      expect.objectContaining({
        query: { limit: 5, offset: 5, action: 'user.access_changed' },
      }),
    )
    expect(page).toMatchObject({
      total: 1,
      limit: 5,
      offset: 5,
      items: [
        {
          id: 'audit-1',
          occurredAt: '2026-12-01T00:00:00Z',
          actorEmail: 'admin@example.com',
          targetLabel: 'learner@example.com',
          requestId: 'request-1',
        },
      ],
    })
  })
})
