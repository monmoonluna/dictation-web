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

type LessonListPath = '/lessons' | '/lessons/public'

async function requestLessonPage(
  path: LessonListPath,
  query: { limit: number; offset: number } | undefined,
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
 * Walks every page of a lesson list so the library never silently stops at
 * the first `LIBRARY_FETCH_LIMIT` rows. Stops on a short page, on the
 * reported `total`, or when the server returns a bare array (no `total`).
 */
async function fetchAllLessons(
  path: LessonListPath,
  signal?: AbortSignal,
): Promise<LessonSummary[]> {
  const lessons: LessonSummary[] = []
  let offset = 0
  for (;;) {
    const page = await requestLessonPage(
      path,
      { limit: LIBRARY_FETCH_LIMIT, offset },
      signal,
    )
    lessons.push(...page.items)
    offset += page.items.length
    if (
      page.total === null ||
      page.items.length < LIBRARY_FETCH_LIMIT ||
      offset >= page.total
    ) {
      return lessons
    }
  }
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
   * Library view: the caller's own lessons plus the public catalog, merged
   * by id. Own rows win because they carry the caller's latest edits.
   */
  async listLibraryLessons(options?: {
    signal?: AbortSignal
    forceRefresh?: boolean
  }): Promise<LessonSummary[]> {
    if (options?.forceRefresh) {
      apiClient.invalidateCache('/lessons')
    }
    const [own, publicLessons] = await Promise.all([
      fetchAllLessons('/lessons', options?.signal),
      fetchAllLessons('/lessons/public', options?.signal),
    ])

    const merged = new Map<string, LessonSummary>()
    for (const lesson of [...own, ...publicLessons]) {
      if (!merged.has(lesson.id)) {
        merged.set(lesson.id, lesson)
      }
    }
    return Array.from(merged.values())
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
