import { SAMPLE_LESSONS } from '@/features/library/sampleLessons'
import {
  DIFFICULTY_LEVELS,
  LESSON_VISIBILITY,
  MEDIA_SOURCE_KINDS,
  USER_ROLES,
  type LessonDetail,
  type LessonSummary,
  type LoginRequestDto,
  type RefreshRequestDto,
  type RegisterRequestDto,
  type TokenPairResponseDto,
  type UserDto,
} from '@/types'
import { ApiError } from './ApiError'
import type { IApiClient, RequestConfig } from './IApiClient'

interface MockUserRecord {
  user: UserDto
  password: string
}

export interface MockHttpClientOptions {
  latencyMs?: number
}

const DEFAULT_MOCK_LATENCY_MS = import.meta.env.MODE === 'test' ? 0 : 120
const MOCK_ACCESS_PREFIX = 'mock-access-token:'
const MOCK_REFRESH_PREFIX = 'mock-refresh-token:'

function readAuthHeader(config?: RequestConfig): string | null {
  if (!config?.headers) {
    return null
  }
  const entry = Object.entries(config.headers).find(
    ([key]) => key.toLowerCase() === 'authorization',
  )
  return entry ? entry[1] : null
}

function normalizePath(path: string): string {
  const withoutQuery = path.split('?')[0] ?? path
  const withLeadingSlash = withoutQuery.startsWith('/')
    ? withoutQuery
    : `/${withoutQuery}`
  return withLeadingSlash.length > 1
    ? withLeadingSlash.replace(/\/+$/, '')
    : withLeadingSlash
}

function buildMockLessonDetail(summary: LessonSummary): LessonDetail {
  return {
    ...summary,
    audioUrl: `/mock-audio/${summary.id}.mp3`,
    sentences: [
      {
        id: `${summary.id}-s1`,
        index: 0,
        text: `Welcome to "${summary.title}". Listen carefully and type each phrase at your own pace.`,
        startSeconds: 0,
        endSeconds: 6.2,
      },
      {
        id: `${summary.id}-s2`,
        index: 1,
        text: 'Notice how natural speakers link words together across short pauses.',
        startSeconds: 6.2,
        endSeconds: 11.8,
      },
      {
        id: `${summary.id}-s3`,
        index: 2,
        text: 'Replay the sentence whenever you need to catch subtle articles or endings.',
        startSeconds: 11.8,
        endSeconds: 17.5,
      },
    ],
  }
}

/**
 * MockSubject in the Proxy Pattern (#15).
 * Mirrors backend auth and lesson routes in memory so Frontend works offline
 * and during independent module development.
 */
export class MockHttpClient implements IApiClient {
  private readonly latencyMs: number
  private readonly lessons: LessonSummary[]
  private readonly usersByEmail: Map<string, MockUserRecord>

  constructor(options?: MockHttpClientOptions) {
    this.latencyMs = options?.latencyMs ?? DEFAULT_MOCK_LATENCY_MS
    this.lessons = SAMPLE_LESSONS.map((lesson) => ({
      ...lesson,
      tags: [...lesson.tags],
    }))
    this.usersByEmail = new Map<string, MockUserRecord>()
  }

  public async get<T>(path: string, config?: RequestConfig): Promise<T> {
    await this.delay()
    const normalized = normalizePath(path)

    if (normalized === '/health') {
      return { status: 'ok', mode: 'mock' } as T
    }

    if (normalized === '/auth/me') {
      return this.handleGetCurrentUser(config) as T
    }

    if (normalized === '/lessons') {
      return this.lessons.map((lesson) => ({
        ...lesson,
        tags: [...lesson.tags],
      })) as T
    }

    if (normalized.startsWith('/lessons/')) {
      const lessonId = normalized.slice('/lessons/'.length)
      const found = this.lessons.find((lesson) => lesson.id === lessonId)
      if (!found) {
        throw new ApiError({
          status: 404,
          code: 'LESSON_NOT_FOUND',
          message: `Lesson "${lessonId}" was not found.`,
        })
      }
      return buildMockLessonDetail(found) as T
    }

    throw new ApiError({
      status: 404,
      code: 'MOCK_ROUTE_NOT_FOUND',
      message: `Mock route GET ${normalized} is not implemented.`,
    })
  }

  public async post<T>(
    path: string,
    body?: unknown,
    _config?: RequestConfig,
  ): Promise<T> {
    void _config
    await this.delay()
    const normalized = normalizePath(path)

    if (normalized === '/auth/register') {
      return this.handleRegister(body as RegisterRequestDto) as T
    }

    if (normalized === '/auth/login') {
      return this.handleLogin(body as LoginRequestDto) as T
    }

    if (normalized === '/auth/refresh') {
      return this.handleRefresh(body as RefreshRequestDto) as T
    }

    if (normalized === '/lessons') {
      const payload = (body ?? {}) as Partial<LessonSummary>
      const created: LessonSummary = {
        id: payload.id ?? `mock-lesson-${Date.now()}`,
        title: payload.title ?? 'Untitled Dictation Lesson',
        description:
          payload.description ?? 'Created locally in Mock Mode preview.',
        sourceKind: payload.sourceKind ?? MEDIA_SOURCE_KINDS.LOCAL_FILE,
        sourceUrl: payload.sourceUrl,
        language: payload.language ?? 'en',
        difficulty: payload.difficulty ?? DIFFICULTY_LEVELS.B1,
        visibility: payload.visibility ?? LESSON_VISIBILITY.PRIVATE,
        tags: payload.tags ?? ['custom'],
        durationSeconds: payload.durationSeconds ?? 180,
        sentenceCount: payload.sentenceCount ?? 12,
        ownerId: payload.ownerId ?? 'me',
        createdAt: new Date().toISOString(),
      }
      this.lessons.unshift(created)
      return created as T
    }

    throw new ApiError({
      status: 404,
      code: 'MOCK_ROUTE_NOT_FOUND',
      message: `Mock route POST ${normalized} is not implemented.`,
    })
  }

  public async put<T>(
    path: string,
    body?: unknown,
    _config?: RequestConfig,
  ): Promise<T> {
    void _config
    await this.delay()
    const normalized = normalizePath(path)

    if (normalized.startsWith('/lessons/')) {
      const lessonId = normalized.slice('/lessons/'.length)
      const index = this.lessons.findIndex((lesson) => lesson.id === lessonId)
      if (index === -1) {
        throw new ApiError({
          status: 404,
          code: 'LESSON_NOT_FOUND',
          message: `Lesson "${lessonId}" was not found.`,
        })
      }
      const updated: LessonSummary = {
        ...this.lessons[index],
        ...(body as Partial<LessonSummary>),
        id: lessonId,
      }
      this.lessons[index] = updated
      return updated as T
    }

    throw new ApiError({
      status: 404,
      code: 'MOCK_ROUTE_NOT_FOUND',
      message: `Mock route PUT ${normalized} is not implemented.`,
    })
  }

  public async patch<T>(
    path: string,
    body?: unknown,
    config?: RequestConfig,
  ): Promise<T> {
    await this.delay()
    const normalized = normalizePath(path)

    if (normalized === '/users/me') {
      const current = this.handleGetCurrentUser(config)
      const patch = (body ?? {}) as { full_name?: string | null }
      const updatedUser: UserDto = {
        ...current,
        full_name:
          patch.full_name !== undefined ? patch.full_name : current.full_name,
        updated_at: new Date().toISOString(),
      }
      const existing = this.usersByEmail.get(current.email.toLowerCase())
      if (existing) {
        existing.user = updatedUser
      }
      return { ...updatedUser } as T
    }

    if (normalized.startsWith('/lessons/')) {
      const lessonId = normalized.slice('/lessons/'.length)
      const index = this.lessons.findIndex((lesson) => lesson.id === lessonId)
      if (index === -1) {
        throw new ApiError({
          status: 404,
          code: 'LESSON_NOT_FOUND',
          message: `Lesson "${lessonId}" was not found.`,
        })
      }
      const updated: LessonSummary = {
        ...this.lessons[index],
        ...(body as Partial<LessonSummary>),
        id: lessonId,
      }
      this.lessons[index] = updated
      return updated as T
    }

    throw new ApiError({
      status: 404,
      code: 'MOCK_ROUTE_NOT_FOUND',
      message: `Mock route PATCH ${normalized} is not implemented.`,
    })
  }

  public async delete<T>(path: string, _config?: RequestConfig): Promise<T> {
    void _config
    await this.delay()
    const normalized = normalizePath(path)

    if (normalized.startsWith('/lessons/')) {
      const lessonId = normalized.slice('/lessons/'.length)
      const index = this.lessons.findIndex((lesson) => lesson.id === lessonId)
      if (index === -1) {
        throw new ApiError({
          status: 404,
          code: 'LESSON_NOT_FOUND',
          message: `Lesson "${lessonId}" was not found.`,
        })
      }
      this.lessons.splice(index, 1)
      return undefined as T
    }

    throw new ApiError({
      status: 404,
      code: 'MOCK_ROUTE_NOT_FOUND',
      message: `Mock route DELETE ${normalized} is not implemented.`,
    })
  }

  private handleRegister(payload?: RegisterRequestDto): UserDto {
    const email = payload?.email?.trim().toLowerCase() ?? ''
    const password = payload?.password ?? ''

    if (!email || password.length < 8) {
      throw new ApiError({
        status: 422,
        code: 'VALIDATION_ERROR',
        message: 'Email is required and password must be at least 8 characters.',
      })
    }

    if (this.usersByEmail.has(email)) {
      throw new ApiError({
        status: 409,
        code: 'EMAIL_ALREADY_EXISTS',
        message: 'An account with this email already exists.',
      })
    }

    const now = new Date().toISOString()
    const user: UserDto = {
      id: `mock-user-${Date.now()}`,
      email,
      full_name: payload?.full_name?.trim() || email.split('@')[0] || 'Learner',
      is_active: true,
      role: USER_ROLES.USER,
      created_at: now,
    }

    this.usersByEmail.set(email, { user, password })
    return { ...user }
  }

  private handleLogin(payload?: LoginRequestDto): TokenPairResponseDto {
    const email = payload?.email?.trim().toLowerCase() ?? ''
    const password = payload?.password ?? ''

    if (!email || !password || password === 'wrong-password') {
      throw new ApiError({
        status: 401,
        code: 'INVALID_CREDENTIALS',
        message: 'Invalid email or password.',
      })
    }

    const existing = this.usersByEmail.get(email)
    if (existing) {
      if (existing.password !== password) {
        throw new ApiError({
          status: 401,
          code: 'INVALID_CREDENTIALS',
          message: 'Invalid email or password.',
        })
      }
    } else {
      const now = new Date().toISOString()
      const user: UserDto = {
        id: `mock-user-${Date.now()}`,
        email,
        full_name: email.split('@')[0] || 'Learner',
        is_active: true,
        role: USER_ROLES.USER,
        created_at: now,
      }
      this.usersByEmail.set(email, { user, password })
    }

    return {
      access_token: `${MOCK_ACCESS_PREFIX}${email}`,
      refresh_token: `${MOCK_REFRESH_PREFIX}${email}`,
      token_type: 'bearer',
    }
  }

  private handleRefresh(payload?: RefreshRequestDto): TokenPairResponseDto {
    const token = payload?.refresh_token ?? ''
    if (!token || token === 'revoked') {
      throw new ApiError({
        status: 401,
        code: 'INVALID_TOKEN',
        message: 'Refresh token is invalid or expired.',
      })
    }

    const email = token.startsWith(MOCK_REFRESH_PREFIX)
      ? token.slice(MOCK_REFRESH_PREFIX.length)
      : 'learner@example.com'

    return {
      access_token: `${MOCK_ACCESS_PREFIX}${email}`,
      refresh_token: `${MOCK_REFRESH_PREFIX}${email}`,
      token_type: 'bearer',
    }
  }

  private handleGetCurrentUser(config?: RequestConfig): UserDto {
    const authHeader = readAuthHeader(config)
    if (!authHeader || !authHeader.startsWith('Bearer ')) {
      throw new ApiError({
        status: 401,
        code: 'INVALID_TOKEN',
        message: 'Missing bearer access token.',
      })
    }

    const token = authHeader.slice('Bearer '.length).trim()
    if (!token || token === 'expired-token') {
      throw new ApiError({
        status: 401,
        code: 'INVALID_TOKEN',
        message: 'Access token has expired.',
      })
    }

    const email = token.startsWith(MOCK_ACCESS_PREFIX)
      ? token.slice(MOCK_ACCESS_PREFIX.length)
      : 'learner@example.com'

    const existing = this.usersByEmail.get(email)
    if (existing) {
      return { ...existing.user }
    }

    const now = new Date().toISOString()
    return {
      id: 'mock-user-preview',
      email,
      full_name: email.split('@')[0] || 'Learner',
      is_active: true,
      role: USER_ROLES.USER,
      created_at: now,
    }
  }

  private delay(): Promise<void> {
    if (this.latencyMs <= 0) {
      return Promise.resolve()
    }
    return new Promise((resolve) => {
      globalThis.setTimeout(resolve, this.latencyMs)
    })
  }
}
