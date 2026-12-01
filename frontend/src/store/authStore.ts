import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import type { AuthTokens, User } from '@/types'

interface AuthState {
  user: User | null
  /** Kept strictly in memory — never persisted to localStorage. */
  accessToken: string | null
  /**
   * Kept strictly in memory. Sent as `refresh_token` in the JSON body of
   * `POST /auth/refresh` (backend/app/api/schemas/auth.py `RefreshRequest`).
   */
  refreshToken: string | null
  isAuthenticated: boolean
  setSession: (user: User, tokens: AuthTokens) => void
  updateTokens: (tokens: AuthTokens) => void
  clearSession: () => void
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      user: null,
      accessToken: null,
      refreshToken: null,
      isAuthenticated: false,
      setSession: (user, tokens) =>
        set({
          user,
          accessToken: tokens.accessToken,
          refreshToken: tokens.refreshToken,
          isAuthenticated: Boolean(tokens.accessToken),
        }),
      updateTokens: (tokens) =>
        set((state) => ({
          accessToken: tokens.accessToken,
          refreshToken: tokens.refreshToken,
          isAuthenticated: Boolean(tokens.accessToken && state.user),
        })),
      clearSession: () =>
        set({
          user: null,
          accessToken: null,
          refreshToken: null,
          isAuthenticated: false,
        }),
    }),
    {
      name: 'dictation-web-auth',
      version: 2,
      /**
       * Persist only non-sensitive display profile state; never write access or
       * refresh tokens or `isAuthenticated` into localStorage (mitigates XSS
       * token exfiltration and prevents phantom authenticated UI after reload).
       */
      partialize: (state) => ({
        user: state.user,
      }),
      migrate: (persistedState) => {
        const record = (persistedState ?? {}) as { user?: User | null }
        return {
          user: record.user ?? null,
        }
      },
      merge: (persistedState, currentState) => {
        const record = (persistedState ?? {}) as Partial<AuthState>
        const nextUser =
          'user' in record ? (record.user ?? null) : currentState.user
        const hasValidToken = Boolean(currentState.accessToken)
        return {
          ...currentState,
          user: nextUser,
          isAuthenticated: Boolean(hasValidToken && nextUser),
        }
      },
    },
  ),
)
