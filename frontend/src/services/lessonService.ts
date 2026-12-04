import { apiClient } from '@/patterns/proxy'
import {
  LESSON_LEVELS,
  LESSON_STATUS,
  LESSON_VISIBILITY,
  MEDIA_SOURCE_KINDS,
  pageToOffset,
  type LessonDetail,
  type LessonDetailResponseDto,
  type LessonLevel,
  type LessonResponseDto,
  type LessonStatus,
  type LessonSummary,
  type LessonVisibility,
  type MediaSourceKind,
  type PaginatedResponse,
  type SentenceResponseDto,
  type SentenceSegment,
} from '@/types'

export interface ListLessonsOptions {
  signal?: AbortSignal
  forceRefresh?: boolean
  page?: number
  pageSize?: number
  limit?: number
  offset?: number
}

export interface UpdateLessonInput {
  title?: string
  level?: LessonLevel | null
  tags?: string[]
}

const LESSON_LIST_CACHE_TTL_MS = 30_000
const LESSON_DETAIL_CACHE_TTL_MS = 60_000

const VALID_LEVELS = new Set<string>(Object.values(LESSON_LEVELS))
const VALID_SOURCE_KINDS = new Set<string>(Object.values(MEDIA_SOURCE_KINDS))
const VALID_VISIBILITIES = new Set<string>(Object.values(LESSON_VISIBILITY))
const VALID_LESSON_STATUSES = new Set<string>(Object.values(LESSON_STATUS))

function normalizeLevel(raw?: string | null): LessonLevel | null {
  const upper = raw?.trim().toUpperCase()
  if (upper && VALID_LEVELS.has(upper)) {
    return upper as LessonLevel
  }
  return null
}

function normalizeSourceKind(raw?: string | null): MediaSourceKind {
  const lower = raw?.trim().toLowerCase()
  if (lower && VALID_SOURCE_KINDS.has(lower)) {
    return lower as MediaSourceKind
  }
  return MEDIA_SOURCE_KINDS.LOCAL_FILE
}

function normalizeVisibility(raw?: string | null): LessonVisibility {
  const lower = raw?.trim().toLowerCase()
  if (lower && VALID_VISIBILITIES.has(lower)) {
    return lower as LessonVisibility
  }
  return LESSON_VISIBILITY.PRIVATE
}

function normalizeLessonStatus(raw?: string | null): LessonStatus {
  const lower = raw?.trim().toLowerCase()
  if (lower && VALID_LESSON_STATUSES.has(lower)) {
    return lower as LessonStatus
  }
  return LESSON_STATUS.READY
}

function mapSentenceDtoToSegment(dto: SentenceResponseDto): SentenceSegment {
  return {
    index: dto.index,
    text: dto.text,
    startSeconds: dto.start_seconds,
    endSeconds: dto.end_seconds,
  }
}

/**
 * Anti-corruption mapper converting OpenAPI `LessonSummaryResponse`
 * (`docs/openapi.json`) into Frontend `LessonSummary`.
 */
export function mapLessonDtoToLessonSummary(
  dto: LessonResponseDto,
): LessonSummary {
  const tags = Array.isArray(dto.tags)
    ? dto.tags.filter((tag): tag is string => typeof tag === 'string')
    : []
  const durationSeconds =
    typeof dto.duration_seconds === 'number' &&
    Number.isFinite(dto.duration_seconds)
      ? dto.duration_seconds
      : 0
  const sentenceCount =
    typeof dto.sentence_count === 'number' &&
    Number.isFinite(dto.sentence_count)
      ? dto.sentence_count
      : 0

  return {
    id: String(dto.id),
    title: dto.title,
    sourceKind: normalizeSourceKind(dto.source_type),
    language: dto.language || 'en',
    level: normalizeLevel(dto.level),
    visibility: normalizeVisibility(dto.visibility),
    status: normalizeLessonStatus(dto.status),
    tags,
    durationSeconds,
    sentenceCount,
    ownerId:
      dto.owner_id !== undefined && dto.owner_id !== null
        ? String(dto.owner_id)
        : '',
    createdAt: dto.created_at?.trim() || undefined,
    updatedAt: dto.updated_at?.trim() || undefined,
  }
}

/**
 * Anti-corruption mapper converting backend `LessonDetailResponse` (`GET /lessons/{id}`)
 * into Frontend `LessonDetail`.
 * Intentionally does NOT fall back to server-side `media_path` for `audioUrl`.
 */
export function mapLessonDtoToLessonDetail(
  dto: LessonDetailResponseDto,
): LessonDetail {
  const summary = mapLessonDtoToLessonSummary(dto)
  const sentences = Array.isArray(dto.sentences)
    ? dto.sentences.map(mapSentenceDtoToSegment)
    : []
  const audioUrl =
    typeof dto.audio_url === 'string' && dto.audio_url.trim().length > 0
      ? dto.audio_url.trim()
      : null

  return {
    ...summary,
    sentenceCount:
      typeof dto.sentence_count === 'number' &&
      Number.isFinite(dto.sentence_count)
        ? dto.sentence_count
        : sentences.length,
    audioUrl,
    sentences,
    errorMessage: dto.error_message ?? null,
  }
}

/** Contract cap for `limit` on lesson list endpoints. */
const LIBRARY_FETCH_LIMIT = 100

/** Contract cap for `q` on `ListLessonsQuery` (`max_length=200`). */
export const MAX_SEARCH_QUERY_LENGTH = 200

/**
 * Hard cap on sequential pages walked per lesson list endpoint so the library
 * never issues unbounded serial round-trips against a large global catalog.
 */
export const MAX_LIBRARY_PAGES = 5

export interface ListLibraryLessonsOptions {
  signal?: AbortSignal
  forceRefresh?: boolean
  /** Skip `GET /lessons/public` when false (e.g. "My Lessons" filter). Defaults to true. */
  includePublic?: boolean
  /** Server-side title search query (`ListLessonsQuery.q`, max 200 chars). */
  q?: string
  /** Server-side tag filter (`ListLessonsQuery.tags`, comma-separated). */
  tags?: string[]
  /** Override the per-endpoint page cap (defaults to `MAX_LIBRARY_PAGES`). */
  maxPages?: number
}

export interface LibraryLessonsResult {
  lessons: LessonSummary[]
  /** True when either `/lessons` or `/lessons/public` stopped at the page cap before `total`. */
  truncated: boolean
  /** True when `/lessons` (the caller's own list) stopped at the page cap before `total`. */
  truncatedOwn: boolean
  /** True when `/lessons/public` stopped at the page cap before `total`. */
  truncatedPublic: boolean
}

type LessonListPath = '/lessons' | '/lessons/public'

function normalizeSearchQuery(raw?: string): string | undefined {
  if (!raw) {
    return undefined
  }
  const trimmed = raw.trim().slice(0, MAX_SEARCH_QUERY_LENGTH).trim()
  return trimmed.length > 0 ? trimmed : undefined
}

function normalizeTagFilter(raw?: string[]): string | undefined {
  if (!raw || raw.length === 0) {
    return undefined
  }
  const cleaned = Array.from(
    new Set(
      raw
        .map((tag) => tag.trim().replace(/^#+/, ''))
        .filter((tag) => tag.length > 0),
    ),
  )
  return cleaned.length > 0 ? cleaned.join(',') : undefined
}

async function requestLessonPage(
  path: LessonListPath,
  query: { limit: number; offset: number; q?: string; tags?: string } | undefined,
  signal?: AbortSignal,
): Promise<{ items: LessonSummary[]; total: number | null }> {
  const response = await apiClient.get<
    PaginatedResponse<LessonResponseDto> | LessonResponseDto[]
  >(path, {
    query,
    cacheTtlMs: LESSON_LIST_CACHE_TTL_MS,
    retries: 1,
    signal,
    silentError: true,
  })

  if (Array.isArray(response)) {
    return { items: response.map(mapLessonDtoToLessonSummary), total: null }
  }
  return {
    items: response.items.map(mapLessonDtoToLessonSummary),
    total: response.total,
  }
}

async function fetchLessonPage(
  path: LessonListPath,
  options?: ListLessonsOptions,
): Promise<LessonSummary[]> {
  if (options?.forceRefresh) {
    apiClient.invalidateCache('/lessons')
  }

  const paginationQuery =
    options?.page !== undefined
      ? pageToOffset(options.page, options.pageSize ?? 20)
      : options?.limit !== undefined || options?.offset !== undefined
        ? {
            limit: options.limit ?? 20,
            offset: options.offset ?? 0,
          }
        : undefined

  const page = await requestLessonPage(
    path,
    paginationQuery
      ? { limit: paginationQuery.limit, offset: paginationQuery.offset }
      : undefined,
    options?.signal,
  )
  return page.items
}

/**
 * Walks up to `maxPages` pages of a lesson list, stopping early on a short
 * page, on the reported `total`, or when the server returns a bare array.
 * Reports `truncated: true` if more rows remain beyond the page cap.
 */
async function fetchBoundedLessons(
  path: LessonListPath,
  maxPages: number,
  filters: { q?: string; tags?: string },
  signal?: AbortSignal,
): Promise<{ items: LessonSummary[]; truncated: boolean }> {
  const effectiveMaxPages = Math.max(1, Math.floor(maxPages))
  const lessons: LessonSummary[] = []
  let offset = 0
  for (let pageIndex = 0; pageIndex < effectiveMaxPages; pageIndex += 1) {
    const query: { limit: number; offset: number; q?: string; tags?: string } = {
      limit: LIBRARY_FETCH_LIMIT,
      offset,
    }
    if (filters.q) {
      query.q = filters.q
    }
    if (filters.tags) {
      query.tags = filters.tags
    }
    const page = await requestLessonPage(path, query, signal)
    lessons.push(...page.items)
    offset += page.items.length
    if (
      page.total === null ||
      page.items.length < LIBRARY_FETCH_LIMIT ||
      offset >= page.total
    ) {
      return { items: lessons, truncated: false }
    }
  }
  return { items: lessons, truncated: true }
}

/**
 * Lesson domain service backed exclusively by `apiClient` (Proxy Pattern #15).
 * Leverages ApiClientProxy GET caching so navigating between Home and Library
 * avoids redundant network requests within the TTL window.
 */
export const lessonService = {
  /** `GET /lessons`: the caller's own lessons, whatever their visibility. */
  async listLessons(options?: ListLessonsOptions): Promise<LessonSummary[]> {
    return fetchLessonPage('/lessons', options)
  },

  /** `GET /lessons/public`: approved lessons from every user. */
  async listPublicLessons(
    options?: ListLessonsOptions,
  ): Promise<LessonSummary[]> {
    return fetchLessonPage('/lessons/public', options)
  },

  /**
   * Library view: the caller's own lessons plus (optionally) the public
   * catalog, bounded to `maxPages` per endpoint and merged by id so own rows
   * win with the caller's latest edits.
   */
  async listLibraryLessons(
    options?: ListLibraryLessonsOptions,
  ): Promise<LibraryLessonsResult> {
    const includePublic = options?.includePublic ?? true
    const maxPages = options?.maxPages ?? MAX_LIBRARY_PAGES
    const serverFilters = {
      q: normalizeSearchQuery(options?.q),
      tags: normalizeTagFilter(options?.tags),
    }
    if (options?.forceRefresh) {
      apiClient.invalidateCache('/lessons')
    }

    const [ownResult, publicResult] = includePublic
      ? await Promise.all([
          fetchBoundedLessons('/lessons', maxPages, serverFilters, options?.signal),
          fetchBoundedLessons(
            '/lessons/public',
            maxPages,
            serverFilters,
            options?.signal,
          ),
        ])
      : [
          await fetchBoundedLessons(
            '/lessons',
            maxPages,
            serverFilters,
            options?.signal,
          ),
          { items: [] as LessonSummary[], truncated: false },
        ]

    const merged = new Map<string, LessonSummary>()
    for (const lesson of [...ownResult.items, ...publicResult.items]) {
      if (!merged.has(lesson.id)) {
        merged.set(lesson.id, lesson)
      }
    }
    return {
      lessons: Array.from(merged.values()),
      truncated: ownResult.truncated || publicResult.truncated,
      truncatedOwn: ownResult.truncated,
      truncatedPublic: publicResult.truncated,
    }
  },

  async getLessonById(
    lessonId: string,
    signal?: AbortSignal,
  ): Promise<LessonDetail> {
    const dto = await apiClient.get<LessonDetailResponseDto>(
      `/lessons/${encodeURIComponent(lessonId)}`,
      {
        cacheTtlMs: LESSON_DETAIL_CACHE_TTL_MS,
        retries: 1,
        signal,
      },
    )

    return mapLessonDtoToLessonDetail(dto)
  },

  async fetchLessonAudioBlob(
    lessonId: string,
    options?: { signal?: AbortSignal },
  ): Promise<Blob> {
    return apiClient.get<Blob>(
      `/lessons/${encodeURIComponent(lessonId)}/media`,
      {
        responseType: 'blob',
        silentError: true,
        signal: options?.signal,
      },
    )
  },

  async updateLesson(
    lessonId: string,
    input: UpdateLessonInput,
    options?: { signal?: AbortSignal },
  ): Promise<LessonDetail> {
    const payload: {
      title?: string
      level?: LessonLevel | null
      tags?: string[]
    } = {}
    if (input.title !== undefined) {
      payload.title = input.title
    }
    if ('level' in input && input.level !== undefined) {
      payload.level = input.level
    }
    if (input.tags !== undefined) {
      payload.tags = input.tags
    }

    const dto = await apiClient.patch<LessonDetailResponseDto>(
      `/lessons/${encodeURIComponent(lessonId)}`,
      payload,
      {
        signal: options?.signal,
        silentError: true,
      },
    )
    apiClient.invalidateCache('/lessons')
    return mapLessonDtoToLessonDetail(dto)
  },

  async setLessonVisibility(
    lessonId: string,
    visibility: LessonVisibility,
    options?: { signal?: AbortSignal },
  ): Promise<LessonDetail> {
    const dto = await apiClient.put<LessonDetailResponseDto>(
      `/lessons/${encodeURIComponent(lessonId)}/visibility`,
      { visibility },
      {
        signal: options?.signal,
        silentError: true,
      },
    )
    apiClient.invalidateCache('/lessons')
    apiClient.invalidateCache('/admin')
    return mapLessonDtoToLessonDetail(dto)
  },

  async deleteLesson(
    lessonId: string,
    options?: { signal?: AbortSignal },
  ): Promise<void> {
    await apiClient.delete<void>(`/lessons/${encodeURIComponent(lessonId)}`, {
      signal: options?.signal,
      silentError: true,
    })
    apiClient.invalidateCache('/lessons')
    apiClient.invalidateCache('/admin')
    // Attempts survive deletion (attempts.lesson_id is ON DELETE SET NULL),
    // so totals stay the same, but per-lesson stats (`lesson_id` filters)
    // change; drop cached figures right away.
    apiClient.invalidateCache('/stats')
  },
}
