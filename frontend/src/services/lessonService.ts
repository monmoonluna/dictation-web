import { apiClient } from '@/patterns/proxy'
import {
  DIFFICULTY_LEVELS,
  LESSON_VISIBILITY,
  MEDIA_SOURCE_KINDS,
  type DifficultyLevel,
  type LessonDetail,
  type LessonDetailResponseDto,
  type LessonResponseDto,
  type LessonSummary,
  type LessonVisibility,
  type MediaSourceKind,
  type SentenceResponseDto,
  type SentenceSegment,
} from '@/types'

export interface ListLessonsOptions {
  signal?: AbortSignal
  forceRefresh?: boolean
}

const LESSON_LIST_CACHE_TTL_MS = 30_000
const LESSON_DETAIL_CACHE_TTL_MS = 60_000

const VALID_DIFFICULTIES = new Set<string>(Object.values(DIFFICULTY_LEVELS))
const VALID_SOURCE_KINDS = new Set<string>(Object.values(MEDIA_SOURCE_KINDS))
const VALID_VISIBILITIES = new Set<string>(Object.values(LESSON_VISIBILITY))

function normalizeDifficulty(raw?: string | null): DifficultyLevel {
  const upper = raw?.trim().toUpperCase()
  if (upper && VALID_DIFFICULTIES.has(upper)) {
    return upper as DifficultyLevel
  }
  return DIFFICULTY_LEVELS.B1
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
  return LESSON_VISIBILITY.PUBLIC
}

function mapSentenceDtoToSegment(
  lessonId: string,
  dto: SentenceResponseDto,
): SentenceSegment {
  return {
    id: dto.id !== undefined ? String(dto.id) : `${lessonId}-s${dto.index}`,
    index: dto.index,
    text: dto.text,
    startSeconds: dto.start_seconds,
    endSeconds: dto.end_seconds,
    clozeIndexes: dto.cloze_indexes,
  }
}

/**
 * Anti-corruption mapper converting backend Lesson DTO payloads (minimal or full)
 * into Frontend `LessonSummary` domain models with safe defaults for UI filtering.
 */
export function mapLessonDtoToLessonSummary(
  dto: LessonResponseDto,
): LessonSummary {
  const sentences = Array.isArray(dto.sentences) ? dto.sentences : []
  const description = (dto.description ?? dto.content ?? '').trim()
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
      : sentences.length

  return {
    id: String(dto.id),
    title: dto.title,
    description,
    sourceKind: normalizeSourceKind(dto.source_type),
    sourceUrl: dto.source_url ?? undefined,
    language: dto.language || 'en',
    difficulty: normalizeDifficulty(dto.difficulty),
    visibility: normalizeVisibility(dto.visibility),
    tags,
    durationSeconds,
    sentenceCount,
    ownerId:
      dto.owner_id !== undefined && dto.owner_id !== null
        ? String(dto.owner_id)
        : 'public',
    createdAt: dto.created_at || new Date(0).toISOString(),
  }
}

/**
 * Anti-corruption mapper converting backend Lesson detail DTO into Frontend `LessonDetail`.
 */
export function mapLessonDtoToLessonDetail(
  dto: LessonDetailResponseDto,
): LessonDetail {
  const summary = mapLessonDtoToLessonSummary(dto)
  const sentences = Array.isArray(dto.sentences)
    ? dto.sentences.map((segment) =>
        mapSentenceDtoToSegment(summary.id, segment),
      )
    : []

  return {
    ...summary,
    audioUrl: dto.audio_url ?? dto.media_path ?? '',
    sentences,
  }
}

/**
 * Lesson domain service backed exclusively by `apiClient` (Proxy Pattern #15).
 * Leverages ApiClientProxy GET caching so navigating between Home and Library
 * avoids redundant network requests within the TTL window.
 */
export const lessonService = {
  async listLessons(options?: ListLessonsOptions): Promise<LessonSummary[]> {
    if (options?.forceRefresh) {
      apiClient.invalidateCache('/lessons')
    }

    const dtos = await apiClient.get<LessonResponseDto[]>('/lessons', {
      cacheTtlMs: LESSON_LIST_CACHE_TTL_MS,
      retries: 1,
      signal: options?.signal,
      silentError: true,
    })

    return dtos.map(mapLessonDtoToLessonSummary)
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
}
