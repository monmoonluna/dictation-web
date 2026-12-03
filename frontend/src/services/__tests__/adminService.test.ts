import { beforeEach, describe, expect, it } from 'vitest'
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
import { LESSON_VISIBILITY, USER_ROLES } from '@/types'

describe('adminService & mock /admin/* RBAC routes', () => {
  beforeEach(() => {
    useAppConfigStore.getState().resetConfig()
    useAuthStore.getState().clearSession()
    resetMockHttpClient()
    apiClient.invalidateCache()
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

    // Self-lockout and self-demotion must be rejected with 400 DOMAIN_ERROR
    await expect(
      adminService.updateUser(adminSession.user.id, { isActive: false }),
    ).rejects.toMatchObject({
      status: 400,
      code: 'DOMAIN_ERROR',
    } satisfies Partial<ApiError>)

    await expect(
      adminService.updateUser(adminSession.user.id, { role: USER_ROLES.USER }),
    ).rejects.toMatchObject({
      status: 400,
      code: 'DOMAIN_ERROR',
    } satisfies Partial<ApiError>)

    // Lock learner account -> subsequent login fails with 403 USER_INACTIVE
    const locked = await adminService.updateUser(learner!.id, {
      isActive: false,
    })
    expect(locked.isActive).toBe(false)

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

    // Prime /lessons GET cache before approval
    const lessonsBefore = await lessonService.listLessons()
    const pendingPage = await adminService.listPendingLessons()
    expect(pendingPage.items.length).toBeGreaterThan(0)
    expect(
      pendingPage.items.every(
        (lesson) => lesson.visibility === LESSON_VISIBILITY.PENDING_REVIEW,
      ),
    ).toBe(true)

    const target = pendingPage.items[0]!
    expect(
      lessonsBefore.find((lesson) => lesson.id === target.id)?.visibility,
    ).toBe(LESSON_VISIBILITY.PENDING_REVIEW)

    const approved = await adminService.approveLesson(target.id)
    expect(approved.id).toBe(target.id)
    expect(approved.visibility).toBe(LESSON_VISIBILITY.PUBLIC)

    // Cache must be invalidated so a normal listLessons() call immediately reflects public
    const lessonsAfter = await lessonService.listLessons()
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

    const allJobs = await adminService.listJobs()
    expect(allJobs.length).toBeGreaterThanOrEqual(2)
    expect(allJobs.some((job) => !job.isStalled)).toBe(true)
    expect(allJobs.some((job) => job.isStalled)).toBe(true)

    const stalledJobs = await adminService.listJobs({ stalledOnly: true })
    expect(stalledJobs.length).toBeGreaterThanOrEqual(1)
    expect(stalledJobs.every((job) => job.isStalled)).toBe(true)
  })
})
