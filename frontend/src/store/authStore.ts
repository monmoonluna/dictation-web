import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import type { AuthTokens, User } from '@/types'

interface AuthState {
  user: User | null
  /** Kept strictly in memory — never persisted to localStorage. */
  accessToken: string | null
  /** Kept strictly in memory for local mock mode; real auth uses httpOnly cookies. */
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
          isAuthenticated: true,
        }),
      updateTokens: (tokens) =>
        set({
          accessToken: tokens.accessToken,
          refreshToken: tokens.refreshToken,
        }),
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
      version: 1,
      /**
       * Persist only non-sensitive display profile state; never write access or
       * refresh tokens into localStorage (mitigates XSS token exfiltration).
       */
      partialize: (state) => ({
        user: state.user,
        isAuthenticated: state.isAuthenticated,
      }),
    },
  ),
)
