import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, MOCK_DEMO_CREDENTIALS, apiClient } from '@/patterns/proxy'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { USER_ROLES } from '@/types'
import {
  authService,
  mapTokenPairDtoToTokens,
  mapUserDtoToUser,
} from '../authService'

describe('authService DTO mappers', () => {
  it('maps snake_case UserDto with role and fallback updated_at', () => {
    const user = mapUserDtoToUser({
      id: 'u-1',
      email: 'alice@example.com',
      full_name: 'Alice',
      is_active: true,
      role: USER_ROLES.USER,
      created_at: '2026-11-30T10:00:00Z',
    })

    expect(user).toEqual({
      id: 'u-1',
      email: 'alice@example.com',
      fullName: 'Alice',
      isActive: true,
      role: USER_ROLES.USER,
      createdAt: '2026-11-30T10:00:00Z',
      updatedAt: '2026-11-30T10:00:00Z',
    })
  })

  it('maps TokenPairResponseDto to AuthTokens', () => {
    expect(
      mapTokenPairDtoToTokens({
        access_token: 'acc-1',
        refresh_token: 'ref-1',
        token_type: 'bearer',
      }),
    ).toEqual({
      accessToken: 'acc-1',
      refreshToken: 'ref-1',
      tokenType: 'bearer',
    })
  })
})

describe('authService lifecycle invariants', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    useAppConfigStore.getState().resetConfig()
    useAuthStore.getState().clearSession()
    apiClient.invalidateCache()
  })

  it('commits authStore atomically after /users/me succeeds and invalidates cached responses', async () => {
    const invalidateSpy = vi.spyOn(apiClient, 'invalidateCache')

    const result = await authService.login(
      MOCK_DEMO_CREDENTIALS.email,
      MOCK_DEMO_CREDENTIALS.password,
    )

    expect(result.user.email).toBe(MOCK_DEMO_CREDENTIALS.email)
    expect(useAuthStore.getState().isAuthenticated).toBe(true)
    expect(useAuthStore.getState().user?.email).toBe(
      MOCK_DEMO_CREDENTIALS.email,
    )
    expect(useAuthStore.getState().accessToken).toBe(result.tokens.accessToken)
    expect(invalidateSpy).toHaveBeenCalledWith()

    authService.logout()
    expect(useAuthStore.getState().isAuthenticated).toBe(false)
    expect(useAuthStore.getState().accessToken).toBeNull()
    expect(useAuthStore.getState().user).toBeNull()
  })

  it('does not flash or mutate authStore if GET /users/me fails during login', async () => {
    // Seed a stale persisted profile from a previous user before User B logs in
    useAuthStore.setState({
      user: {
        id: 'old-user',
        email: 'previous@example.com',
        fullName: 'Previous User',
        isActive: true,
        role: USER_ROLES.USER,
        createdAt: '2026-01-01T00:00:00Z',
        updatedAt: '2026-01-01T00:00:00Z',
      },
      accessToken: null,
      refreshToken: null,
      isAuthenticated: false,
    })

    const getSpy = vi.spyOn(apiClient, 'get').mockRejectedValueOnce(
      new ApiError({
        status: 500,
        code: 'INTERNAL_ERROR',
        message: 'Profile lookup failed.',
      }),
    )

    await expect(
      authService.login(
        MOCK_DEMO_CREDENTIALS.email,
        MOCK_DEMO_CREDENTIALS.password,
      ),
    ).rejects.toMatchObject({ status: 500 })

    expect(getSpy).toHaveBeenCalledWith(
      '/users/me',
      expect.objectContaining({ skipAuth: true, silentError: true }),
    )
    expect(useAuthStore.getState().isAuthenticated).toBe(false)
    expect(useAuthStore.getState().accessToken).toBeNull()
    expect(useAuthStore.getState().refreshToken).toBeNull()
  })
})
