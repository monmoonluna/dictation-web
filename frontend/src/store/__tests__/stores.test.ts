import { beforeEach, describe, expect, it } from 'vitest'
import { API_MODES } from '@/config/env'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { TOAST_VARIANTS, useToastStore } from '@/store/toastStore'
import { USER_ROLES } from '@/types'

describe('appConfigStore', () => {
  beforeEach(() => {
    useAppConfigStore.getState().resetConfig()
  })

  it('toggles between mock and real API modes', () => {
    expect(useAppConfigStore.getState().apiMode).toBe(API_MODES.MOCK)
    useAppConfigStore.getState().toggleApiMode()
    expect(useAppConfigStore.getState().apiMode).toBe(API_MODES.REAL)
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
    useAuthStore.getState().clearSession()
  })

  it('stores, updates, and clears auth session tokens', () => {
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
})

describe('toastStore', () => {
  beforeEach(() => {
    useToastStore.getState().clearToasts()
  })

  it('pushes and dismisses notifications', () => {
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
  })
})
