import { apiClient, type QueryParams } from '@/patterns/proxy'
import {
  MISTAKE_ERROR_TYPES,
  type ErrorBreakdown,
  type MistakeErrorType,
  type MistakesReport,
  type MistakesReportResponseDto,
  type OverviewStatsResponseDto,
  type ProgressHistoryResponseDto,
  type ProgressPoint,
  type StatsHistoryFilter,
  type StatsMistakesFilter,
  type StatsOverview,
} from '@/types'

const STATS_CACHE_TTL_MS = 30_000

const VALID_MISTAKE_ERROR_TYPES = new Set<string>(
  Object.values(MISTAKE_ERROR_TYPES),
)

function clampScore(value: number): number {
  if (!Number.isFinite(value)) {
    return 0
  }
  return Math.max(0, Math.min(1, value))
}

function normalizeCount(value: number): number {
  if (!Number.isFinite(value) || value <= 0) {
    return 0
  }
  return Math.floor(value)
}

function normalizeMistakeErrorType(raw: string): MistakeErrorType {
  if (VALID_MISTAKE_ERROR_TYPES.has(raw)) {
    return raw as MistakeErrorType
  }
  return MISTAKE_ERROR_TYPES.WRONG
}

export function mapOverviewStatsDto(
  dto: OverviewStatsResponseDto,
): StatsOverview {
  const averageScore = clampScore(dto.average_score)
  const bestScore = clampScore(dto.best_score)

  return {
    totalAttempts: normalizeCount(dto.total_attempts),
    skippedCount: normalizeCount(dto.skipped_count),
    averageScore,
    averageScorePercent: Math.round(averageScore * 100),
    bestScore,
    bestScorePercent: Math.round(bestScore * 100),
    totalSessions: normalizeCount(dto.total_sessions),
    finishedSessions: normalizeCount(dto.finished_sessions),
    currentStreak: normalizeCount(dto.current_streak),
    longestStreak: normalizeCount(dto.longest_streak),
  }
}

export function mapProgressHistoryDto(
  dto: ProgressHistoryResponseDto,
): ProgressPoint[] {
  const points = Array.isArray(dto.points) ? dto.points : []
  return points.map((point) => {
    const averageScore = clampScore(point.average_score)
    return {
      date: point.date,
      averageScore,
      averageScorePercent: Math.round(averageScore * 100),
      attempts: normalizeCount(point.attempts),
    }
  })
}

export function mapMistakesReportDto(
  dto: MistakesReportResponseDto,
): MistakesReport {
  const mistakes = Array.isArray(dto.mistakes)
    ? dto.mistakes.map((item) => ({
        word: item.word,
        count: normalizeCount(item.count),
        topErrorType: normalizeMistakeErrorType(item.top_error_type),
      }))
    : []

  const breakdown = dto.error_breakdown ?? ({} as Partial<ErrorBreakdown>)
  const errorBreakdown: ErrorBreakdown = {
    [MISTAKE_ERROR_TYPES.WRONG]: normalizeCount(
      breakdown[MISTAKE_ERROR_TYPES.WRONG] ?? 0,
    ),
    [MISTAKE_ERROR_TYPES.MISSING]: normalizeCount(
      breakdown[MISTAKE_ERROR_TYPES.MISSING] ?? 0,
    ),
    [MISTAKE_ERROR_TYPES.EXTRA]: normalizeCount(
      breakdown[MISTAKE_ERROR_TYPES.EXTRA] ?? 0,
    ),
  }

  return {
    mistakes,
    errorBreakdown,
  }
}

/**
 * Learning statistics service backed exclusively by `apiClient` (Proxy Pattern #15).
 * Aligned with backend `/stats/overview`, `/stats/me`, `/stats/history`, and `/stats/mistakes`.
 */
export const statsService = {
  async getOverview(options?: {
    signal?: AbortSignal
    forceRefresh?: boolean
  }): Promise<StatsOverview> {
    if (options?.forceRefresh) {
      apiClient.invalidateCache('/stats')
    }

    const dto = await apiClient.get<OverviewStatsResponseDto>(
      '/stats/overview',
      {
        cacheTtlMs: STATS_CACHE_TTL_MS,
        retries: 1,
        silentError: true,
        signal: options?.signal,
      },
    )
    return mapOverviewStatsDto(dto)
  },

  async getMe(options?: {
    signal?: AbortSignal
    forceRefresh?: boolean
  }): Promise<StatsOverview> {
    if (options?.forceRefresh) {
      apiClient.invalidateCache('/stats')
    }

    const dto = await apiClient.get<OverviewStatsResponseDto>('/stats/me', {
      cacheTtlMs: STATS_CACHE_TTL_MS,
      retries: 1,
      silentError: true,
      signal: options?.signal,
    })
    return mapOverviewStatsDto(dto)
  },

  async getHistory(filter?: StatsHistoryFilter): Promise<ProgressPoint[]> {
    if (filter?.forceRefresh) {
      apiClient.invalidateCache('/stats')
    }

    const query: QueryParams = {}
    const from = filter?.from?.trim()
    const to = filter?.to?.trim()
    const lessonId = filter?.lessonId?.trim()
    if (from) {
      query.from = from
    }
    if (to) {
      query.to = to
    }
    if (lessonId) {
      query.lesson_id = lessonId
    }

    const dto = await apiClient.get<ProgressHistoryResponseDto>(
      '/stats/history',
      {
        query: Object.keys(query).length > 0 ? query : undefined,
        cacheTtlMs: STATS_CACHE_TTL_MS,
        retries: 1,
        silentError: true,
        signal: filter?.signal,
      },
    )
    return mapProgressHistoryDto(dto)
  },

  async getMistakes(filter?: StatsMistakesFilter): Promise<MistakesReport> {
    if (filter?.forceRefresh) {
      apiClient.invalidateCache('/stats')
    }

    const query: QueryParams = {}
    if (filter?.limit !== undefined) {
      query.limit = filter.limit
    }
    if (filter?.errorType !== undefined && filter?.errorType !== null) {
      query.error_type = filter.errorType
    }

    const dto = await apiClient.get<MistakesReportResponseDto>(
      '/stats/mistakes',
      {
        query: Object.keys(query).length > 0 ? query : undefined,
        cacheTtlMs: STATS_CACHE_TTL_MS,
        retries: 1,
        silentError: true,
        signal: filter?.signal,
      },
    )
    return mapMistakesReportDto(dto)
  },
}
