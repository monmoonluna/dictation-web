import { beforeEach, describe, expect, it } from 'vitest'
import { API_MODES } from '@/config/env'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { TOAST_VARIANTS, useToastStore } from '@/store/toastStore'
import { USER_ROLES } from '@/types'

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
