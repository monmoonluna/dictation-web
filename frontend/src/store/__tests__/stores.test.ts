import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { API_MODES } from '@/config/env'
import { jobProgressSubject } from '@/patterns/observer'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { useJobStore } from '@/store/jobStore'
import { TOAST_VARIANTS, useToastStore } from '@/store/toastStore'
import { JOB_STATUS, USER_ROLES } from '@/types'

describe('appConfigStore', () => {
  beforeEach(() => {
    localStorage.clear()
    useAppConfigStore.getState().resetConfig()
  })

  it('toggles between mock and real API modes without persisting apiMode to localStorage', () => {
    expect(useAppConfigStore.getState().apiMode).toBe(API_MODES.MOCK)
    useAppConfigStore.getState().toggleApiMode()
    expect(useAppConfigStore.getState().apiMode).toBe(API_MODES.REAL)

    const rawStored = localStorage.getItem('dictation-web-app-config')
    expect(rawStored).not.toBeNull()
    const parsed = JSON.parse(rawStored || '{}') as {
      state?: Record<string, unknown>
    }
    expect(parsed.state).not.toHaveProperty('apiMode')

    useAppConfigStore.getState().toggleApiMode()
    expect(useAppConfigStore.getState().apiMode).toBe(API_MODES.MOCK)
  })

  it('manages paw cursor, focus mode, and boop counter state', () => {
    expect(useAppConfigStore.getState().pawCursorEnabled).toBe(true)
    expect(useAppConfigStore.getState().focusMode).toBe(false)
    expect(useAppConfigStore.getState().boopCount).toBe(0)

    useAppConfigStore.getState().togglePawCursor()
    useAppConfigStore.getState().toggleFocusMode()
    useAppConfigStore.getState().incrementBoop()
    useAppConfigStore.getState().incrementBoop()

    expect(useAppConfigStore.getState().pawCursorEnabled).toBe(false)
    expect(useAppConfigStore.getState().focusMode).toBe(true)
    expect(useAppConfigStore.getState().boopCount).toBe(2)
  })
})

describe('authStore', () => {
  beforeEach(() => {
    localStorage.clear()
    useAuthStore.getState().clearSession()
  })

  it('stores tokens in memory only and never persists them to localStorage', () => {
    const sampleUser = {
      id: 'user-1',
      email: 'learner@example.com',
      fullName: 'Dictation Learner',
      isActive: true,
      role: USER_ROLES.USER,
      createdAt: '2026-01-01T00:00:00Z',
      updatedAt: '2026-01-01T00:00:00Z',
    }

    useAuthStore.getState().setSession(sampleUser, {
      accessToken: 'access-1',
      refreshToken: 'refresh-1',
    })

    expect(useAuthStore.getState().isAuthenticated).toBe(true)
    expect(useAuthStore.getState().accessToken).toBe('access-1')

    const rawStored = localStorage.getItem('dictation-web-auth')
    expect(rawStored).not.toBeNull()
    expect(rawStored).not.toContain('access-1')
    expect(rawStored).not.toContain('refresh-1')
    expect(rawStored).not.toContain('isAuthenticated')

    useAuthStore.getState().updateTokens({
      accessToken: 'access-2',
      refreshToken: 'refresh-2',
    })
    expect(useAuthStore.getState().accessToken).toBe('access-2')
    expect(useAuthStore.getState().refreshToken).toBe('refresh-2')

    useAuthStore.getState().clearSession()
    expect(useAuthStore.getState().isAuthenticated).toBe(false)
    expect(useAuthStore.getState().user).toBeNull()
  })

  it('enforces the invariant that rehydrating without an in-memory accessToken is never authenticated', async () => {
    const sampleUser = {
      id: 'user-1',
      email: 'learner@example.com',
      fullName: 'Dictation Learner',
      isActive: true,
      role: USER_ROLES.USER,
      createdAt: '2026-01-01T00:00:00Z',
      updatedAt: '2026-01-01T00:00:00Z',
    }

    useAuthStore.getState().setSession(sampleUser, {
      accessToken: 'access-live',
      refreshToken: 'refresh-live',
    })
    const persistedAfterLogin = localStorage.getItem('dictation-web-auth')
    expect(persistedAfterLogin).not.toBeNull()

    // Simulate a full page reload: RAM resets to initial state while the pre-reload localStorage blob remains
    useAuthStore.setState({
      user: null,
      accessToken: null,
      refreshToken: null,
      isAuthenticated: false,
    })
    localStorage.setItem('dictation-web-auth', persistedAfterLogin!)
    await useAuthStore.persist.rehydrate()

    expect(useAuthStore.getState().accessToken).toBeNull()
    expect(useAuthStore.getState().refreshToken).toBeNull()
    expect(useAuthStore.getState().isAuthenticated).toBe(false)
    expect(useAuthStore.getState().user?.email).toBe('learner@example.com')

    // Also verify legacy v1 blobs containing `isAuthenticated: true` cannot forge an active session
    localStorage.setItem(
      'dictation-web-auth',
      JSON.stringify({
        state: {
          user: sampleUser,
          isAuthenticated: true,
          accessToken: 'injected-token',
        },
        version: 1,
      }),
    )
    useAuthStore.setState({
      user: null,
      accessToken: null,
      refreshToken: null,
      isAuthenticated: false,
    })
    await useAuthStore.persist.rehydrate()

    expect(useAuthStore.getState().accessToken).toBeNull()
    expect(useAuthStore.getState().refreshToken).toBeNull()
    expect(useAuthStore.getState().isAuthenticated).toBe(false)
  })
})

describe('toastStore', () => {
  beforeEach(() => {
    useToastStore.getState().clearToasts()
  })

  it('pushes, caps at 5 visible toasts, and dismisses notifications cleanly', () => {
    const id = useToastStore.getState().pushToast({
      title: 'Job finished',
      description: 'Lesson is ready to practice.',
      variant: TOAST_VARIANTS.SUCCESS,
      durationMs: 0,
    })

    expect(useToastStore.getState().toasts).toHaveLength(1)
    expect(useToastStore.getState().toasts[0]?.title).toBe('Job finished')

    useToastStore.getState().dismissToast(id)
    expect(useToastStore.getState().toasts).toHaveLength(0)

    for (let i = 1; i <= 7; i += 1) {
      useToastStore.getState().pushToast({
        title: `Toast ${i}`,
        durationMs: 5000,
      })
    }
    expect(useToastStore.getState().toasts).toHaveLength(5)
    expect(useToastStore.getState().toasts[0]?.title).toBe('Toast 3')
    expect(useToastStore.getState().toasts[4]?.title).toBe('Toast 7')

    useToastStore.getState().clearToasts()
    expect(useToastStore.getState().toasts).toHaveLength(0)
  })
})

describe('jobStore eviction & session/mode isolation', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    useAppConfigStore.getState().resetConfig()
    useAuthStore.getState().clearSession()
    jobProgressSubject.reset()
    useJobStore.getState().resetJobs()
    vi.restoreAllMocks()
  })

  afterEach(() => {
    jobProgressSubject.reset()
    useJobStore.getState().resetJobs()
    vi.useRealTimers()
  })

  it('evicts oldest terminal jobs before active jobs and returns evicted IDs', () => {
    const store = useJobStore.getState()

    // Oldest job (#1) is still DOWNLOADING
    store.upsertJob({
      jobId: 'job-1',
      lessonId: 'lesson-1',
      status: JOB_STATUS.DOWNLOADING,
      progress: 30,
      updatedAt: '2026-12-01T00:00:00Z',
    })

    // Job #2 finished DONE
    store.upsertJob({
      jobId: 'job-2',
      lessonId: 'lesson-2',
      status: JOB_STATUS.DONE,
      progress: 100,
      updatedAt: '2026-12-01T00:00:01Z',
    })

    // Fill up to 12 total jobs with active jobs (#3..#12)
    for (let i = 3; i <= 12; i += 1) {
      store.upsertJob({
        jobId: `job-${i}`,
        lessonId: `lesson-${i}`,
        status: JOB_STATUS.TRANSCRIBING,
        progress: 50,
        updatedAt: `2026-12-01T00:00:${String(i).padStart(2, '0')}Z`,
      })
    }

    // Adding 13th job must evict terminal `job-2`, NOT active `job-1`
    const evicted = store.upsertJob({
      jobId: 'job-13',
      lessonId: 'lesson-13',
      status: JOB_STATUS.PENDING,
      progress: 0,
      updatedAt: '2026-12-01T00:00:13Z',
    })

    expect(evicted).toEqual(['job-2'])
    expect(useJobStore.getState().jobs['job-1']).toBeDefined()
    expect(useJobStore.getState().jobs['job-2']).toBeUndefined()
    expect(useJobStore.getState().jobOrder).toHaveLength(12)
  })

  it('evicts an active job via evictJob when all tracked jobs are active', () => {
    const evictSpy = vi.spyOn(jobProgressSubject, 'evictJob')

    for (let i = 1; i <= 13; i += 1) {
      jobProgressSubject.startTracking(`active-job-${i}`, {
        title: `Active ${i}`,
        lessonId: `lesson-${i}`,
      })
    }

    expect(evictSpy).toHaveBeenCalledWith('active-job-1')
    expect(useJobStore.getState().jobs['active-job-1']).toBeUndefined()
    expect(jobProgressSubject.getSnapshot('active-job-1')).toBeUndefined()
  })

  it('resets active jobs and streams when user signs out or switches API mode', () => {
    useAuthStore.getState().setSession(
      {
        id: 'user-a',
        email: 'a@example.com',
        fullName: 'User A',
        isActive: true,
        role: USER_ROLES.USER,
        createdAt: '2026-01-01T00:00:00Z',
        updatedAt: '2026-01-01T00:00:00Z',
      },
      { accessToken: 'tok-a', refreshToken: 'ref-a' },
    )

    jobProgressSubject.startTracking('user-a-job', {
      title: 'Private Lesson A',
      lessonId: 'lesson-a',
    })
    expect(useJobStore.getState().jobs['user-a-job']).toBeDefined()

    // Sign out must clear all tracked jobs and stop streams
    useAuthStore.getState().clearSession()
    expect(useJobStore.getState().jobs).toEqual({})
    expect(jobProgressSubject.getSnapshot('user-a-job')).toBeUndefined()

    // Switching API mode mid-job must also clear all tracked jobs and stop streams
    jobProgressSubject.startTracking('mode-job', {
      title: 'Mock Lesson',
      lessonId: 'lesson-m',
    })
    expect(useJobStore.getState().jobs['mode-job']).toBeDefined()

    useAppConfigStore.getState().setApiMode(API_MODES.REAL)
    expect(useJobStore.getState().jobs).toEqual({})
    expect(jobProgressSubject.getSnapshot('mode-job')).toBeUndefined()
  })
})
