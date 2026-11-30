import { apiClient } from '@/patterns/proxy'
import { useAuthStore } from '@/store/authStore'
import {
  USER_ROLES,
  type AuthTokens,
  type LoginRequestDto,
  type RegisterRequestDto,
  type TokenPairResponseDto,
  type User,
  type UserDto,
} from '@/types'

export interface AuthSessionResult {
  user: User
  tokens: AuthTokens
}

/**
 * Anti-corruption mapper converting FastAPI snake_case `UserResponse`
 * into Frontend camelCase `User` domain model.
 */
export function mapUserDtoToUser(dto: UserDto): User {
  return {
    id: dto.id,
    email: dto.email,
    fullName: dto.full_name,
    isActive: dto.is_active,
    role: dto.role ?? USER_ROLES.USER,
    createdAt: dto.created_at,
    updatedAt: dto.updated_at ?? dto.created_at,
  }
}

export function mapTokenPairDtoToTokens(dto: TokenPairResponseDto): AuthTokens {
  return {
    accessToken: dto.access_token,
    refreshToken: dto.refresh_token,
    tokenType: dto.token_type,
  }
}

/**
 * Authentication domain service backed exclusively by `apiClient` (Proxy Pattern #15).
 * Matches backend/app/api/endpoints/auth.py routes under /api/v1.
 */
export const authService = {
  async login(email: string, password: string): Promise<AuthSessionResult> {
    const payload: LoginRequestDto = {
      email: email.trim(),
      password,
    }

    const tokenDto = await apiClient.post<TokenPairResponseDto>(
      '/auth/login',
      payload,
      {
        skipAuth: true,
        silentError: true,
      },
    )

    const tokens = mapTokenPairDtoToTokens(tokenDto)
    useAuthStore.getState().updateTokens(tokens)

    let userDto: UserDto
    try {
      userDto = await apiClient.get<UserDto>('/auth/me', {
        silentError: true,
      })
    } catch (error: unknown) {
      useAuthStore.getState().clearSession()
      throw error
    }

    const user = mapUserDtoToUser(userDto)
    useAuthStore.getState().setSession(user, tokens)
    // Clear any guest or previous-user cached GET responses (e.g. /lessons)
    apiClient.invalidateCache()
    return { user, tokens }
  },

  async register(
    email: string,
    password: string,
    fullName?: string,
  ): Promise<AuthSessionResult> {
    const payload: RegisterRequestDto = {
      email: email.trim(),
      password,
      full_name: fullName?.trim() || null,
    }

    await apiClient.post<UserDto>('/auth/register', payload, {
      skipAuth: true,
      silentError: true,
    })

    return this.login(payload.email, password)
  },

  async getCurrentUser(): Promise<User> {
    const userDto = await apiClient.get<UserDto>('/auth/me')
    return mapUserDtoToUser(userDto)
  },

  logout(): void {
    useAuthStore.getState().clearSession()
    apiClient.invalidateCache()
  },
}
