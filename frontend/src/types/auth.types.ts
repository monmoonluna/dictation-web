import type { components } from './api.generated'

export const USER_ROLES = {
  USER: 'user',
  ADMIN: 'admin',
} as const

export type UserRole = (typeof USER_ROLES)[keyof typeof USER_ROLES]

export const UI_LANGUAGES = {
  EN: 'en',
  VI: 'vi',
} as const

export type UiLanguage = (typeof UI_LANGUAGES)[keyof typeof UI_LANGUAGES]

/** Practice difficulty for user settings (distinct from Lesson CEFR `level` A1–C1). */
export const PRACTICE_DIFFICULTIES = {
  EASY: 'easy',
  NORMAL: 'normal',
  HARD: 'hard',
} as const

export type PracticeDifficulty = components['schemas']['Difficulty']

/** Generated from docs/openapi.json (`UserResponse`), with forward-compatible optional `role`. */
export type UserDto = components['schemas']['UserResponse'] & {
  role?: UserRole
  updated_at?: string
}

export type TokenPairResponseDto = components['schemas']['TokenPairResponse']
export type LoginRequestDto = components['schemas']['LoginRequest']
export type RegisterRequestDto = components['schemas']['RegisterRequest']
export type RefreshRequestDto = components['schemas']['RefreshRequest']
export type UserSettingsDto = components['schemas']['SettingsResponse']

export interface User {
  id: string
  email: string
  fullName: string | null
  isActive: boolean
  role: UserRole
  createdAt: string
  updatedAt: string
}

export interface AuthTokens {
  accessToken: string
  refreshToken: string
  tokenType?: string
  expiresInSeconds?: number
}

export interface UserPreferences {
  defaultPlaybackSpeed: number
  preferredDifficulty: PracticeDifficulty
  uiLanguage: UiLanguage
}
