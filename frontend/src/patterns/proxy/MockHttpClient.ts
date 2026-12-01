import { SAMPLE_LESSONS } from '@/features/library/sampleLessons'
import {
  JOB_STATUS,
  LESSON_LEVELS,
  LESSON_STATUS,
  LESSON_VISIBILITY,
  MEDIA_SOURCE_KINDS,
  USER_ROLES,
  type CreateJobRequestDto,
  type CreateJobResponseDto,
  type LessonDetailResponseDto,
  type LessonLevel,
  type LessonResponseDto,
  type LessonStatus,
  type LessonSummary,
  type LessonVisibility,
  type LoginRequestDto,
  type MediaSourceKind,
  type RefreshRequestDto,
  type RegisterRequestDto,
  type TokenPairResponseDto,
  type UserDto,
} from '@/types'
import { ApiError, createAbortError } from './ApiError'
import type { IApiClient, RequestConfig } from './IApiClient'

/** Writable lesson fields accepted by mock POST/PUT/PATCH `/lessons` (backend `snake_case`). */
type LessonWriteDto = Partial<
  Omit<LessonResponseDto, 'id' | 'owner_id' | 'created_at' | 'updated_at'>
> & { id?: string }

interface MockUserRecord {
  user: UserDto
  password: string
}

export interface MockHttpClientOptions {
  latencyMs?: number
}

export const MOCK_DEMO_CREDENTIALS = {
  email: 'learner@example.com',
  password: 'password123',
  fullName: 'Demo Learner',
} as const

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

function extractLessonId(normalizedPath: string): string {
  const raw = normalizedPath.slice('/lessons/'.length)
  try {
    return decodeURIComponent(raw)
  } catch {
    return raw
  }
}

function toLessonResponseDto(summary: LessonSummary): LessonResponseDto {
  return {
    id: summary.id,
    title: summary.title,
    description: summary.description,
    source_type: summary.sourceKind,
    source_url: summary.sourceUrl ?? null,
    language: summary.language,
    level: summary.level,
    visibility: summary.visibility,
    status: summary.status,
    tags: [...summary.tags],
    duration_seconds: summary.durationSeconds,
    sentence_count: summary.sentenceCount,
    owner_id: summary.ownerId,
    created_at: summary.createdAt,
    updated_at: summary.updatedAt ?? summary.createdAt,
  }
}

/**
 * Merges a `snake_case` lesson write body onto an existing mock lesson so request
 * and response payloads share the backend contract.
 */
function applyLessonWriteDto(
  base: LessonSummary,
  body: unknown,
): LessonSummary {
  const dto = (body ?? {}) as LessonWriteDto
  return {
    ...base,
    title: dto.title ?? base.title,
    description: dto.description ?? base.description,
    sourceKind: (dto.source_type as MediaSourceKind | null) ?? base.sourceKind,
    sourceUrl:
      dto.source_url === undefined
        ? base.sourceUrl
        : (dto.source_url ?? undefined),
    language: dto.language ?? base.language,
    level: (dto.level as LessonLevel | null) ?? base.level,
    visibility: (dto.visibility as LessonVisibility | null) ?? base.visibility,
    status: (dto.status as LessonStatus | null) ?? base.status,
    tags: dto.tags ? [...dto.tags] : base.tags,
    durationSeconds: dto.duration_seconds ?? base.durationSeconds,
    sentenceCount: dto.sentence_count ?? base.sentenceCount,
  }
}

function buildMockLessonDetailDto(
  summary: LessonSummary,
): LessonDetailResponseDto {
  return {
    ...toLessonResponseDto(summary),
    audio_url: `/api/v1/lessons/${summary.id}/media`,
    error_message: null,
    sentences: [
      {
        index: 0,
        text: `Welcome to "${summary.title}". Listen carefully and type each phrase at your own pace.`,
        start_seconds: 0,
        end_seconds: 6.2,
      },
      {
        index: 1,
        text: 'Notice how natural speakers link words together across short pauses.',
        start_seconds: 6.2,
        end_seconds: 11.8,
      },
      {
        index: 2,
        text: 'Replay the sentence whenever you need to catch subtle articles or endings.',
        start_seconds: 11.8,
        end_seconds: 17.5,
      },
    ],
  }
}

/**
 * MockSubject in the Proxy Pattern (#15).
 * Mirrors backend auth and lesson routes in memory (emitting backend `snake_case` DTOs
 * and honoring `AbortSignal`) so Frontend works offline and during parallel development.
 */
export class MockHttpClient implements IApiClient {
  private readonly latencyMs: number
  private readonly lessons: LessonSummary[]
  private readonly usersByEmail: Map<string, MockUserRecord>
  private idSequence = 0

  constructor(options?: MockHttpClientOptions) {
    this.latencyMs = options?.latencyMs ?? DEFAULT_MOCK_LATENCY_MS
    this.lessons = SAMPLE_LESSONS.map((lesson) => ({
      ...lesson,
      tags: [...lesson.tags],
    }))
    this.usersByEmail = new Map<string, MockUserRecord>([
      [
        MOCK_DEMO_CREDENTIALS.email,
        {
          user: {
            id: 'mock-user-demo',
            email: MOCK_DEMO_CREDENTIALS.email,
            full_name: MOCK_DEMO_CREDENTIALS.fullName,
            is_active: true,
            role: USER_ROLES.USER,
            created_at: '2026-01-01T00:00:00.000Z',
          },
          password: MOCK_DEMO_CREDENTIALS.password,
        },
      ],
    ])
  }

  public async get<T>(path: string, config?: RequestConfig): Promise<T> {
    await this.delay(config?.signal)
    const normalized = normalizePath(path)

    if (normalized === '/health') {
      return { status: 'ok', mode: 'mock' } as T
    }

    if (normalized === '/users/me') {
      return this.handleGetCurrentUser(config) as T
    }

    if (normalized === '/lessons') {
      const rawLimit = Number(config?.query?.limit)
      const rawOffset = Number(config?.query?.offset)
      const limit =
        Number.isFinite(rawLimit) && rawLimit > 0
          ? Math.min(100, Math.floor(rawLimit))
          : 20
      const offset =
        Number.isFinite(rawOffset) && rawOffset >= 0 ? Math.floor(rawOffset) : 0
      const items = this.lessons
        .slice(offset, offset + limit)
        .map(toLessonResponseDto)
      return {
        items,
        total: this.lessons.length,
        limit,
        offset,
      } as T
    }

    if (normalized.startsWith('/lessons/')) {
      const lessonId = extractLessonId(normalized)
      const found = this.lessons.find((lesson) => lesson.id === lessonId)
      if (!found) {
        throw new ApiError({
          status: 404,
          code: 'LESSON_NOT_FOUND',
          message: `Lesson "${lessonId}" was not found.`,
        })
      }
      return buildMockLessonDetailDto(found) as T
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
    config?: RequestConfig,
  ): Promise<T> {
    await this.delay(config?.signal)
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
      const payload: LessonWriteDto & Partial<CreateJobRequestDto> =
        body instanceof FormData
          ? {
              title:
                typeof body.get('title') === 'string'
                  ? (body.get('title') as string)
                  : undefined,
              source_type:
                typeof body.get('source_type') === 'string'
                  ? (body.get('source_type') as MediaSourceKind)
                  : MEDIA_SOURCE_KINDS.LOCAL_FILE,
              level:
                typeof body.get('level') === 'string'
                  ? (body.get('level') as LessonLevel)
                  : undefined,
              language:
                typeof body.get('language') === 'string'
                  ? (body.get('language') as string)
                  : undefined,
              file_name:
                body.get('file') instanceof File
                  ? (body.get('file') as File).name
                  : undefined,
              simulate_failure: body.get('simulate_failure') === 'true',
            }
          : ((body ?? {}) as LessonWriteDto & Partial<CreateJobRequestDto>)
      const requestedId = payload.id
      this.idSequence += 1
      const uniqueSuffix = `${Date.now()}-${this.idSequence}`
      const created = applyLessonWriteDto(
        {
          id: requestedId ?? `mock-lesson-${uniqueSuffix}`,
          title:
            payload.title?.trim() ||
            payload.file_name?.trim() ||
            'Untitled Dictation Lesson',
          description: 'Created locally in Mock Mode preview.',
          sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
          sourceUrl: undefined,
          language: 'en',
          level: LESSON_LEVELS.B1,
          visibility: LESSON_VISIBILITY.PRIVATE,
          status: LESSON_STATUS.READY,
          tags: ['custom'],
          durationSeconds: 180,
          sentenceCount: 12,
          ownerId: 'me',
          createdAt: new Date().toISOString(),
        },
        payload,
      )
      this.lessons.unshift(created)

      const jobId = payload.simulate_failure
        ? `mock-job-fail-${uniqueSuffix}`
        : `mock-job-${uniqueSuffix}`

      const jobFields: CreateJobResponseDto = {
        job_id: jobId,
        lesson_id: created.id,
        title: created.title,
        status: JOB_STATUS.PENDING,
        created_at: created.createdAt ?? new Date().toISOString(),
      }
      return {
        ...toLessonResponseDto(created),
        ...jobFields,
      } as T
    }

    if (normalized.startsWith('/jobs/') && normalized.endsWith('/cancel')) {
      return undefined as T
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
    config?: RequestConfig,
  ): Promise<T> {
    await this.delay(config?.signal)
    const normalized = normalizePath(path)

    if (normalized.startsWith('/lessons/')) {
      const lessonId = extractLessonId(normalized)
      const index = this.lessons.findIndex((lesson) => lesson.id === lessonId)
      if (index === -1) {
        throw new ApiError({
          status: 404,
          code: 'LESSON_NOT_FOUND',
          message: `Lesson "${lessonId}" was not found.`,
        })
      }
      const updated = this.updateLessonAt(index, body)
      return toLessonResponseDto(updated) as T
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
    await this.delay(config?.signal)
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
      const lessonId = extractLessonId(normalized)
      const index = this.lessons.findIndex((lesson) => lesson.id === lessonId)
      if (index === -1) {
        throw new ApiError({
          status: 404,
          code: 'LESSON_NOT_FOUND',
          message: `Lesson "${lessonId}" was not found.`,
        })
      }
      const updated = this.updateLessonAt(index, body)
      return toLessonResponseDto(updated) as T
    }

    throw new ApiError({
      status: 404,
      code: 'MOCK_ROUTE_NOT_FOUND',
      message: `Mock route PATCH ${normalized} is not implemented.`,
    })
  }

  public async delete<T>(path: string, config?: RequestConfig): Promise<T> {
    await this.delay(config?.signal)
    const normalized = normalizePath(path)

    if (normalized.startsWith('/lessons/')) {
      const lessonId = extractLessonId(normalized)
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

  private updateLessonAt(index: number, body: unknown): LessonSummary {
    const current = this.lessons[index]!
    const updated: LessonSummary = {
      ...applyLessonWriteDto(current, body),
      id: current.id,
    }
    this.lessons[index] = updated
    return updated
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
    const existing = this.usersByEmail.get(email)

    if (!email || !password || !existing || existing.password !== password) {
      throw new ApiError({
        status: 401,
        code: 'INVALID_CREDENTIALS',
        message: 'Invalid email or password.',
      })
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
      : MOCK_DEMO_CREDENTIALS.email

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
      : MOCK_DEMO_CREDENTIALS.email

    const existing = this.usersByEmail.get(email)
    if (!existing) {
      throw new ApiError({
        status: 401,
        code: 'INVALID_TOKEN',
        message: 'Access token does not match an active account.',
      })
    }

    return { ...existing.user }
  }

  private delay(signal?: AbortSignal): Promise<void> {
    if (signal?.aborted) {
      return Promise.reject(createAbortError())
    }

    if (this.latencyMs <= 0) {
      return Promise.resolve()
    }

    return new Promise((resolve, reject) => {
      const onAbort = () => {
        globalThis.clearTimeout(timerId)
        reject(createAbortError())
      }

      const timerId = globalThis.setTimeout(() => {
        signal?.removeEventListener('abort', onAbort)
        resolve()
      }, this.latencyMs)

      signal?.addEventListener('abort', onAbort, { once: true })
    })
  }
}
