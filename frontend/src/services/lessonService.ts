import { apiClient } from '@/patterns/proxy'
import type { LessonDetail, LessonSummary } from '@/types'

export interface ListLessonsOptions {
  signal?: AbortSignal
  forceRefresh?: boolean
}

const LESSON_LIST_CACHE_TTL_MS = 30_000
const LESSON_DETAIL_CACHE_TTL_MS = 60_000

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

    return apiClient.get<LessonSummary[]>('/lessons', {
      cacheTtlMs: LESSON_LIST_CACHE_TTL_MS,
      retries: 1,
      signal: options?.signal,
      silentError: true,
    })
  },

  async getLessonById(
    lessonId: string,
    signal?: AbortSignal,
  ): Promise<LessonDetail> {
    return apiClient.get<LessonDetail>(
      `/lessons/${encodeURIComponent(lessonId)}`,
      {
        cacheTtlMs: LESSON_DETAIL_CACHE_TTL_MS,
        retries: 1,
        signal,
      },
    )
  },
}
