export const MISTAKE_ERROR_TYPES = {
  WRONG: 'wrong',
  MISSING: 'missing',
  EXTRA: 'extra',
} as const

export type MistakeErrorType =
  (typeof MISTAKE_ERROR_TYPES)[keyof typeof MISTAKE_ERROR_TYPES]

/** Wire DTOs matching `origin/feature/stats-api` (`backend/app/api/schemas/stats_schemas.py`) */
export interface OverviewStatsResponseDto {
  total_attempts: number
  skipped_count: number
  average_score: number
  best_score: number
  total_sessions: number
  finished_sessions: number
  current_streak: number
  longest_streak: number
}

export interface ProgressPointDto {
  date: string
  average_score: number
  attempts: number
}

export interface ProgressHistoryResponseDto {
  points: ProgressPointDto[]
}

export interface MistakeStatDto {
  word: string
  count: number
  top_error_type: MistakeErrorType
}

export interface MistakesReportResponseDto {
  mistakes: MistakeStatDto[]
  error_breakdown: Record<MistakeErrorType, number>
}

/** Frontend camelCase domain models */
export interface StatsOverview {
  totalAttempts: number
  skippedCount: number
  averageScore: number
  averageScorePercent: number
  bestScore: number
  bestScorePercent: number
  totalSessions: number
  finishedSessions: number
  currentStreak: number
  longestStreak: number
}

export interface ProgressPoint {
  date: string
  averageScore: number
  averageScorePercent: number
  attempts: number
}

export interface MistakeStat {
  word: string
  count: number
  topErrorType: MistakeErrorType
}

export type ErrorBreakdown = Record<MistakeErrorType, number>

export interface MistakesReport {
  mistakes: MistakeStat[]
  errorBreakdown: ErrorBreakdown
}

export interface StatsHistoryFilter {
  from?: string
  to?: string
  lessonId?: string
  signal?: AbortSignal
  forceRefresh?: boolean
}

export interface StatsMistakesFilter {
  limit?: number
  errorType?: MistakeErrorType | null
  signal?: AbortSignal
  forceRefresh?: boolean
}
