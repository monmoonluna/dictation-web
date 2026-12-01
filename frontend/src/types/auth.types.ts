import type { DifficultyLevel } from './lesson.types'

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

/** Matches UserResponse in backend/app/api/schemas/auth.py */
export interface UserDto {
  id: string
  email: string
  full_name: string | null
  is_active: boolean
  role?: UserRole
  created_at: string
  updated_at?: string
}

/** Matches TokenPairResponse in backend/app/api/schemas/auth.py */
export interface TokenPairResponseDto {
  access_token: string
  refresh_token: string
  token_type: string
}

export interface LoginRequestDto {
  email: string
  password: string
}

export interface RegisterRequestDto {
  email: string
  password: string
  full_name?: string | null
}

export interface RefreshRequestDto {
  refresh_token: string
}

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
  preferredDifficulty: DifficultyLevel
  uiLanguage: UiLanguage
}
