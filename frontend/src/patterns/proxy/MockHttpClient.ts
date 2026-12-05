import {
  MOCK_USER_IDS,
  SAMPLE_LESSONS,
} from '@/features/library/sampleLessons'
import {
  ATTEMPT_STATUS,
  isTerminalJobStatus,
  JOB_ERROR_KINDS,
  JOB_STATUS,
  LESSON_LEVELS,
  LESSON_STATUS,
  LESSON_VISIBILITY,
  MEDIA_SOURCE_KINDS,
  MISTAKE_ERROR_TYPES,
  PRACTICE_MODES,
  SCORING_STRATEGIES,
  USER_ROLES,
  type AdminAuditAction,
  type AdminAuditLogResponseDto,
  type AdminJobResponseDto,
  type AttemptStatus,
  type CreateLessonRequestDto,
  type JobResponseDto,
  type JobStatus,
  type HintLevel,
  type HintResponseDto,
  type LessonAttemptItemDto,
  type LessonAttemptsResponseDto,
  type LessonDetailResponseDto,
  type LessonLevel,
  type LessonResponseDto,
  type LessonStatus,
  type LessonSummary,
  type LessonVisibility,
  type LoginRequestDto,
  type MediaSourceKind,
  type MistakeErrorType,
  type MistakeStatDto,
  type MistakesReportResponseDto,
  type OverviewStatsResponseDto,
  type PaginatedResponse,
  type PracticeDifficulty,
  type PracticeMode,
  type ProgressHistoryResponseDto,
  type ProgressPointDto,
  type RefreshRequestDto,
  type RegisterRequestDto,
  type ScoringStrategyKind,
  type SentenceResponseDto,
  type SentenceResultDto,
  type SessionResultResponseDto,
  type SkipSentenceRequestDto,
  type SkipSentenceResponseDto,
  type StartSessionRequestDto,
  type StartSessionResponseDto,
  type StrategiesResponseDto,
  type SubmitAttemptRequestDto,
  type SubmitAttemptResponseDto,
  type TokenPairResponseDto,
  type UpdateAdminUserRequestDto,
  type UserDto,
  type UserRole,
  type WordDiffItemDto,
} from '@/types'
import { ApiError, createAbortError } from './ApiError'
import type { IApiClient, RequestConfig } from './IApiClient'
import {
  buildMockHint,
  buildMockSentencesForLesson,
  computeClozeIndexes,
  createSilentWavBlob,
  extractDisplayWordTokens,
  scoreAttempt,
} from './mockPracticeEngine'

/** Writable lesson fields accepted by mock POST/PUT/PATCH `/lessons` (backend `snake_case`). */
type LessonWriteDto = Partial<
  Omit<LessonResponseDto, 'id' | 'owner_id' | 'created_at' | 'updated_at'>
> & { id?: string }

interface MockUserRecord {
  user: UserDto
  password: string
}

interface MockPracticeAttemptSummary {
  score: number
  status: (typeof ATTEMPT_STATUS)[keyof typeof ATTEMPT_STATUS]
  attempts: number
  wordDiff: WordDiffItemDto[]
  lastTypedText: string
}

interface MockPracticeSessionRecord {
  sessionId: string
  lessonId: string
  mode: PracticeMode
  strategy: ScoringStrategyKind
  difficulty: PracticeDifficulty | null
  startedAt: string
  finishedAt: string | null
  sentences: SentenceResponseDto[]
  clozeByIndex: Map<number, number[]>
  hintsByIndex: Map<number, number>
  resultsByIndex: Map<number, MockPracticeAttemptSummary>
}

interface MockJobRecord {
  dto: JobResponseDto
  shouldFail: boolean
  createdAtMs: number
}

interface MockStatsSessionRecord {
  sessionId: string
  /** `null` once the lesson is deleted (backend FK is ON DELETE SET NULL). */
  lessonId: string | null
  startedAt: string
  finishedAt: string | null
}

interface MockStatsAttemptRecord {
  /** `null` once the lesson is deleted (backend FK is ON DELETE SET NULL). */
  lessonId: string | null
  status: AttemptStatus
  score: number
  createdAt: string
  wordDiff: WordDiffItemDto[]
}

const VALID_MISTAKE_ERROR_TYPES = new Set<string>(
  Object.values(MISTAKE_ERROR_TYPES),
)
const MISTAKE_ERROR_TYPE_ORDER: readonly MistakeErrorType[] = [
  MISTAKE_ERROR_TYPES.WRONG,
  MISTAKE_ERROR_TYPES.MISSING,
  MISTAKE_ERROR_TYPES.EXTRA,
]
const UTC_DAY_MS = 86_400_000
const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/

function formatUtcDay(date: Date): string {
  const year = date.getUTCFullYear()
  const month = String(date.getUTCMonth() + 1).padStart(2, '0')
  const day = String(date.getUTCDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function parseStrictUtcDate(raw: string): number | null {
  const match = ISO_DATE_RE.exec(raw)
  if (!match) {
    return null
  }
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const timestamp = Date.UTC(year, month - 1, day)
  const parsed = new Date(timestamp)
  if (
    parsed.getUTCFullYear() !== year ||
    parsed.getUTCMonth() !== month - 1 ||
    parsed.getUTCDate() !== day
  ) {
    return null
  }
  return timestamp
}

function toUtcDay(isoString: string): string {
  const parsed = new Date(isoString)
  if (Number.isNaN(parsed.getTime())) {
    return isoString.slice(0, 10)
  }
  return formatUtcDay(parsed)
}

function roundScore(value: number): number {
  return Math.round(value * 10000) / 10000
}

function computeUtcStreaks(
  days: string[],
  todayUtc: string,
): { current: number; longest: number } {
  const uniqueDays = Array.from(
    new Set(days.filter((day) => day <= todayUtc && parseStrictUtcDate(day) !== null)),
  ).sort()

  if (uniqueDays.length === 0) {
    return { current: 0, longest: 0 }
  }

  let longest = 1
  let run = 1
  for (let idx = 1; idx < uniqueDays.length; idx += 1) {
    const prevMs = parseStrictUtcDate(uniqueDays[idx - 1]!)!
    const currMs = parseStrictUtcDate(uniqueDays[idx]!)!
    if (currMs - prevMs === UTC_DAY_MS) {
      run += 1
      if (run > longest) {
        longest = run
      }
    } else {
      run = 1
    }
  }

  const daySet = new Set(uniqueDays)
  const todayMs = parseStrictUtcDate(todayUtc)!
  const yesterdayUtc = formatUtcDay(new Date(todayMs - UTC_DAY_MS))

  let anchorMs: number | null = null
  if (daySet.has(todayUtc)) {
    anchorMs = todayMs
  } else if (daySet.has(yesterdayUtc)) {
    anchorMs = todayMs - UTC_DAY_MS
  }

  let current = 0
  while (anchorMs !== null && daySet.has(formatUtcDay(new Date(anchorMs)))) {
    current += 1
    anchorMs -= UTC_DAY_MS
  }

  return { current, longest }
}

function makeWordDiffError(
  op: MistakeErrorType,
  word: string,
  position: number,
): WordDiffItemDto {
  if (op === MISTAKE_ERROR_TYPES.EXTRA) {
    return { op, expected: null, actual: word, position }
  }
  if (op === MISTAKE_ERROR_TYPES.MISSING) {
    return { op, expected: word, actual: null, position }
  }
  return { op, expected: word, actual: `${word}s`, position }
}

interface BaselineDaySeed {
  offsetDays: number
  lessonId: string
  scores: number[]
  skipped?: number
  errors: Array<[MistakeErrorType, string]>
}

const BASELINE_STATS_SEEDS: readonly BaselineDaySeed[] = [
  {
    offsetDays: -6,
    lessonId: 'daily-coffee-talk',
    scores: [0.68, 0.74],
    skipped: 1,
    errors: [
      [MISTAKE_ERROR_TYPES.WRONG, 'schedule'],
      [MISTAKE_ERROR_TYPES.WRONG, 'pronunciation'],
      [MISTAKE_ERROR_TYPES.MISSING, 'actually'],
    ],
  },
  {
    offsetDays: -5,
    lessonId: 'ted-curious-mind',
    scores: [0.72, 0.79],
    errors: [
      [MISTAKE_ERROR_TYPES.WRONG, 'schedule'],
      [MISTAKE_ERROR_TYPES.WRONG, 'necessary'],
      [MISTAKE_ERROR_TYPES.EXTRA, 'basically'],
    ],
  },
  {
    offsetDays: -4,
    lessonId: 'my-standup-notes',
    scores: [0.76, 0.81, 0.84],
    errors: [
      [MISTAKE_ERROR_TYPES.WRONG, 'colleague'],
      [MISTAKE_ERROR_TYPES.MISSING, 'through'],
      [MISTAKE_ERROR_TYPES.WRONG, 'schedule'],
      [MISTAKE_ERROR_TYPES.EXTRA, 'really'],
    ],
  },
  {
    offsetDays: -3,
    lessonId: 'podcast-sleep-science',
    scores: [0.8, 0.85],
    skipped: 1,
    errors: [
      [MISTAKE_ERROR_TYPES.WRONG, 'necessary'],
      [MISTAKE_ERROR_TYPES.MISSING, 'actually'],
      [MISTAKE_ERROR_TYPES.MISSING, 'however'],
    ],
  },
  {
    offsetDays: -2,
    lessonId: 'airport-checkin-basics',
    scores: [0.83, 0.88],
    errors: [
      [MISTAKE_ERROR_TYPES.WRONG, 'definitely'],
      [MISTAKE_ERROR_TYPES.WRONG, 'pronunciation'],
      [MISTAKE_ERROR_TYPES.EXTRA, 'just'],
    ],
  },
  {
    offsetDays: -1,
    lessonId: 'design-storytelling',
    scores: [0.86, 0.9, 0.92],
    errors: [
      [MISTAKE_ERROR_TYPES.WRONG, 'separate'],
      [MISTAKE_ERROR_TYPES.MISSING, 'through'],
      [MISTAKE_ERROR_TYPES.WRONG, 'necessary'],
      [MISTAKE_ERROR_TYPES.EXTRA, 'basically'],
    ],
  },
  {
    offsetDays: 0,
    lessonId: 'daily-coffee-talk',
    scores: [0.89, 0.95],
    errors: [
      [MISTAKE_ERROR_TYPES.WRONG, 'schedule'],
      [MISTAKE_ERROR_TYPES.MISSING, 'actually'],
    ],
  },
]

function buildBaselineStatsData(now: Date): {
  sessions: MockStatsSessionRecord[]
  attempts: MockStatsAttemptRecord[]
} {
  const todayMidnightMs = Date.UTC(
    now.getUTCFullYear(),
    now.getUTCMonth(),
    now.getUTCDate(),
  )
  const sessions: MockStatsSessionRecord[] = []
  const attempts: MockStatsAttemptRecord[] = []

  for (let dayIdx = 0; dayIdx < BASELINE_STATS_SEEDS.length; dayIdx += 1) {
    const seed = BASELINE_STATS_SEEDS[dayIdx]!
    const dayMs = todayMidnightMs + seed.offsetDays * UTC_DAY_MS
    const dayStr = formatUtcDay(new Date(dayMs))
    const startedAt = `${dayStr}T09:00:00.000Z`
    const finishedAt = `${dayStr}T09:15:00.000Z`

    sessions.push({
      sessionId: `mock-baseline-session-${dayIdx + 1}`,
      lessonId: seed.lessonId,
      startedAt,
      finishedAt,
    })

    const wordDiffs = seed.errors.map(([op, word], pos) =>
      makeWordDiffError(op, word, pos),
    )

    seed.scores.forEach((score, scoreIdx) => {
      const minute = String(2 + scoreIdx * 3).padStart(2, '0')
      attempts.push({
        lessonId: seed.lessonId,
        status: ATTEMPT_STATUS.SUBMITTED,
        score,
        createdAt: `${dayStr}T09:${minute}:00.000Z`,
        wordDiff: scoreIdx === 0 ? wordDiffs : [],
      })
    })

    for (let skipIdx = 0; skipIdx < (seed.skipped ?? 0); skipIdx += 1) {
      const minute = String(12 + skipIdx).padStart(2, '0')
      attempts.push({
        lessonId: seed.lessonId,
        status: ATTEMPT_STATUS.SKIPPED,
        score: 0,
        createdAt: `${dayStr}T09:${minute}:00.000Z`,
        wordDiff: [],
      })
    }
  }

  return { sessions, attempts }
}

function readQueryValue(
  path: string,
  config: RequestConfig | undefined,
  key: string,
): string | number | boolean | null | undefined {
  if (config?.query && Object.prototype.hasOwnProperty.call(config.query, key)) {
    return config.query[key]
  }
  const queryStart = path.indexOf('?')
  if (queryStart === -1) {
    return undefined
  }
  const params = new URLSearchParams(path.slice(queryStart + 1))
  return params.has(key) ? (params.get(key) ?? undefined) : undefined
}

const DEFAULT_MOCK_JOB_STEP_INTERVAL_MS = 1200

const MOCK_JOB_SUCCESS_PIPELINE: readonly JobStatus[] = [
  JOB_STATUS.PENDING,
  JOB_STATUS.DOWNLOADING,
  JOB_STATUS.TRANSCRIBING,
  JOB_STATUS.SEGMENTING,
  JOB_STATUS.DONE,
]

const MOCK_JOB_FAILURE_PIPELINE: readonly JobStatus[] = [
  JOB_STATUS.PENDING,
  JOB_STATUS.DOWNLOADING,
  JOB_STATUS.FAILED,
]

export interface MockHttpClientOptions {
  latencyMs?: number
  /** Wall-clock duration (ms) per simulated pipeline stage for pure GET /jobs/{id} reads. */
  jobStepIntervalMs?: number
}

export const MOCK_DEMO_CREDENTIALS = {
  email: 'learner@example.com',
  password: 'password123',
  fullName: 'Demo Learner',
} as const

export const MOCK_ADMIN_CREDENTIALS = {
  email: 'admin@example.com',
  password: 'admin1234',
  fullName: 'System Admin',
} as const

const STALLED_JOB_THRESHOLD_MS = 15 * 60 * 1000

function buildSeededMonitorJobs(nowMs: number): AdminJobResponseDto[] {
  const twoMinutesAgo = new Date(nowMs - 2 * 60 * 1000).toISOString()
  const thirtySecondsAgo = new Date(nowMs - 30 * 1000).toISOString()
  const twentyFiveMinutesAgo = new Date(nowMs - 25 * 60 * 1000).toISOString()
  const twentyMinutesAgo = new Date(nowMs - 20 * 60 * 1000).toISOString()

  return [
    {
      job_id: 'mock-monitor-job-active',
      lesson_id: 'my-standup-notes',
      lesson_title: 'Engineering Standup & Sprint Demo Phrases',
      owner_email: MOCK_DEMO_CREDENTIALS.email,
      status: JOB_STATUS.TRANSCRIBING,
      attempt: 1,
      max_attempts: 3,
      version: 3,
      error: null,
      error_kind: null,
      cancel_requested: false,
      is_stalled: false,
      created_at: twoMinutesAgo,
      updated_at: thirtySecondsAgo,
    },
    {
      job_id: 'mock-monitor-job-stalled',
      lesson_id: 'airport-checkin-basics',
      lesson_title: 'Navigating Airport Security & Boarding Gates',
      owner_email: 'maya@example.com',
      status: JOB_STATUS.DOWNLOADING,
      attempt: 2,
      max_attempts: 3,
      version: 2,
      error: null,
      error_kind: null,
      cancel_requested: false,
      is_stalled: true,
      created_at: twentyFiveMinutesAgo,
      updated_at: twentyMinutesAgo,
    },
  ]
}

function paginateItems<T>(
  source: T[],
  path: string,
  config?: RequestConfig,
): PaginatedResponse<T> {
  const rawLimit = Number(readQueryValue(path, config, 'limit'))
  const rawOffset = Number(readQueryValue(path, config, 'offset'))
  const limit =
    Number.isFinite(rawLimit) && rawLimit > 0
      ? Math.min(100, Math.floor(rawLimit))
      : 20
  const offset =
    Number.isFinite(rawOffset) && rawOffset >= 0 ? Math.floor(rawOffset) : 0
  return {
    items: source.slice(offset, offset + limit),
    total: source.length,
    limit,
    offset,
  }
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

function readFormString(formData: FormData, key: string): string | undefined {
  const raw = formData.get(key)
  if (typeof raw !== 'string') {
    return undefined
  }
  const trimmed = raw.trim()
  return trimmed.length > 0 ? trimmed : undefined
}

function decodeSegment(raw: string): string {
  try {
    return decodeURIComponent(raw)
  } catch {
    return raw
  }
}

function extractLessonId(normalizedPath: string): string {
  return decodeSegment(normalizedPath.slice('/lessons/'.length))
}

function toLessonResponseDto(summary: LessonSummary): LessonResponseDto {
  const nowIso = new Date().toISOString()
  return {
    id: summary.id,
    title: summary.title,
    source_type: summary.sourceKind,
    language: summary.language,
    level: summary.level,
    visibility: summary.visibility,
    status: summary.status,
    tags: [...summary.tags],
    duration_seconds: summary.durationSeconds,
    sentence_count: summary.sentenceCount,
    owner_id: summary.ownerId,
    created_at: summary.createdAt ?? nowIso,
    updated_at: summary.updatedAt ?? summary.createdAt ?? nowIso,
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
  const trimmedTitle =
    typeof dto.title === 'string' ? dto.title.trim() : undefined
  const nextLevel =
    'level' in dto && dto.level !== undefined
      ? (dto.level as LessonLevel | null)
      : base.level

  return {
    ...base,
    title: trimmedTitle && trimmedTitle.length > 0 ? trimmedTitle : base.title,
    sourceKind: (dto.source_type as MediaSourceKind | null) ?? base.sourceKind,
    language: dto.language ?? base.language,
    level: nextLevel,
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
  const isFailed = summary.status === LESSON_STATUS.FAILED
  const sentences = isFailed
    ? []
    : buildMockSentencesForLesson(summary.id, summary.title)

  return {
    ...toLessonResponseDto(summary),
    sentence_count: sentences.length,
    media_path: `/mock/media/${summary.id}.wav`,
    audio_url: `/api/v1/lessons/${summary.id}/media`,
    error_message: isFailed ? 'Media processing failed in Mock Mode.' : null,
    sentences,
  }
}

function paginateLessons(
  source: LessonSummary[],
  config?: RequestConfig,
): {
  items: LessonResponseDto[]
  total: number
  limit: number
  offset: number
} {
  const rawQuery =
    typeof config?.query?.q === 'string'
      ? config.query.q.trim().toLowerCase()
      : ''
  const requiredTags =
    typeof config?.query?.tags === 'string'
      ? config.query.tags
          .split(',')
          .map((tag) => tag.trim())
          .filter((tag) => tag.length > 0)
      : []

  // Mirror backend LessonRepository.search: `q` matches title only (case-insensitive);
  // `tags` requires every requested tag to be present on the lesson.
  const matched =
    rawQuery.length > 0 || requiredTags.length > 0
      ? source.filter((lesson) => {
          if (
            rawQuery.length > 0 &&
            !lesson.title.toLowerCase().includes(rawQuery)
          ) {
            return false
          }
          if (
            requiredTags.length > 0 &&
            !requiredTags.every((tag) => lesson.tags.includes(tag))
          ) {
            return false
          }
          return true
        })
      : source

  const rawLimit = Number(config?.query?.limit)
  const rawOffset = Number(config?.query?.offset)
  const limit =
    Number.isFinite(rawLimit) && rawLimit > 0
      ? Math.min(100, Math.floor(rawLimit))
      : 20
  const offset =
    Number.isFinite(rawOffset) && rawOffset >= 0 ? Math.floor(rawOffset) : 0
  return {
    items: matched.slice(offset, offset + limit).map(toLessonResponseDto),
    total: matched.length,
    limit,
    offset,
  }
}

/**
 * MockSubject in the Proxy Pattern (#15).
 * Mirrors backend auth and lesson routes in memory (emitting backend `snake_case` DTOs
 * and honoring `AbortSignal`) so Frontend works offline and during parallel development.
 */
export class MockHttpClient implements IApiClient {
  private readonly latencyMs: number
  private readonly jobStepIntervalMs: number
  private lessons: LessonSummary[] = []
  private readonly usersByEmail = new Map<string, MockUserRecord>()
  private readonly practiceSessions = new Map<
    string,
    MockPracticeSessionRecord
  >()
  private readonly lessonAttempts = new Map<string, LessonAttemptItemDto[]>()
  /**
   * Lessons deleted in this mock session. Their attempts and sessions stay in
   * the stats (backend `attempts.lesson_id` / `practice_sessions.lesson_id`
   * are ON DELETE SET NULL and stats filter by user only), but they no longer
   * match a `lesson_id` filter.
   */
  private readonly deletedLessonIds = new Set<string>()
  private readonly jobs = new Map<string, MockJobRecord>()
  private auditEntries: AdminAuditLogResponseDto[] = []
  private seededMonitorJobs: AdminJobResponseDto[] = []
  /** Lessons created with the debug `simulate_failure` flag; their job fails. */
  private readonly lessonsSimulatingJobFailure = new Set<string>()
  private baselineStatsSessions: MockStatsSessionRecord[] = []
  private baselineStatsAttempts: MockStatsAttemptRecord[] = []
  private idSequence = 0

  constructor(options?: MockHttpClientOptions) {
    this.latencyMs = options?.latencyMs ?? DEFAULT_MOCK_LATENCY_MS
    this.jobStepIntervalMs = Math.max(
      1,
      options?.jobStepIntervalMs ?? DEFAULT_MOCK_JOB_STEP_INTERVAL_MS,
    )
    this.resetState()
  }

  /**
   * Restores all in-memory mock collections back to their initial seeded state.
   */
  public resetState(): void {
    this.lessons = SAMPLE_LESSONS.map((lesson) => ({
      ...lesson,
      tags: [...lesson.tags],
    }))
    this.practiceSessions.clear()
    this.lessonAttempts.clear()
    this.deletedLessonIds.clear()
    this.jobs.clear()
    this.auditEntries = []
    this.seededMonitorJobs = buildSeededMonitorJobs(Date.now())
    this.lessonsSimulatingJobFailure.clear()
    const baseline = buildBaselineStatsData(new Date())
    this.baselineStatsSessions = baseline.sessions
    this.baselineStatsAttempts = baseline.attempts
    this.idSequence = 0
    this.usersByEmail.clear()
    this.usersByEmail.set(MOCK_DEMO_CREDENTIALS.email, {
      user: {
        id: MOCK_USER_IDS.DEMO,
        email: MOCK_DEMO_CREDENTIALS.email,
        full_name: MOCK_DEMO_CREDENTIALS.fullName,
        is_active: true,
        role: USER_ROLES.USER,
        created_at: '2026-01-01T00:00:00.000Z',
      },
      password: MOCK_DEMO_CREDENTIALS.password,
    })
    this.usersByEmail.set(MOCK_ADMIN_CREDENTIALS.email, {
      user: {
        id: MOCK_USER_IDS.ADMIN,
        email: MOCK_ADMIN_CREDENTIALS.email,
        full_name: MOCK_ADMIN_CREDENTIALS.fullName,
        is_active: true,
        role: USER_ROLES.ADMIN,
        created_at: '2026-01-01T00:00:00.000Z',
      },
      password: MOCK_ADMIN_CREDENTIALS.password,
    })
    this.usersByEmail.set('maya@example.com', {
      user: {
        id: MOCK_USER_IDS.MAYA,
        email: 'maya@example.com',
        full_name: 'Maya Lin',
        is_active: true,
        role: USER_ROLES.USER,
        created_at: '2026-01-12T08:30:00.000Z',
      },
      password: 'password123',
    })
    this.usersByEmail.set('kenji@example.com', {
      user: {
        id: 'mock-user-kenji',
        email: 'kenji@example.com',
        full_name: 'Kenji Sato',
        is_active: true,
        role: USER_ROLES.USER,
        created_at: '2026-02-04T14:15:00.000Z',
      },
      password: 'password123',
    })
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

    if (normalized === '/admin/users') {
      return this.handleAdminListUsers(path, config) as T
    }

    if (normalized === '/admin/lessons') {
      return this.handleAdminListLessons(path, config) as T
    }

    if (normalized === '/admin/jobs') {
      return this.handleAdminListJobs(path, config) as T
    }

    if (normalized === '/admin/audit-logs') {
      return this.handleAdminListAuditLogs(path, config) as T
    }

    if (normalized.startsWith('/stats/')) {
      // Backend stats routes all depend on CurrentUserDep.
      this.handleGetCurrentUser(config)
    }

    if (normalized === '/stats/overview' || normalized === '/stats/me') {
      return this.handleGetStatsOverview() as T
    }

    if (normalized === '/stats/history') {
      return this.handleGetStatsHistory(path, config) as T
    }

    if (normalized === '/stats/mistakes') {
      return this.handleGetStatsMistakes(path, config) as T
    }

    if (normalized === '/lessons') {
      // Backend `ListLessons`: the caller's own lessons, token required.
      const current = this.handleGetCurrentUser(config)
      const ownLessons = this.lessons.filter(
        (lesson) => lesson.ownerId === current.id,
      )
      return paginateLessons(ownLessons, config) as T
    }

    if (normalized === '/lessons/public') {
      // Backend `ListPublicLessons`: approved lessons only, token required.
      this.handleGetCurrentUser(config)
      const publicLessons = this.lessons.filter(
        (lesson) => lesson.visibility === LESSON_VISIBILITY.PUBLIC,
      )
      return paginateLessons(publicLessons, config) as T
    }

    if (normalized === '/practice/strategies') {
      const strategiesResponse: StrategiesResponseDto = {
        strategies: [
          SCORING_STRATEGIES.WORD_BY_WORD,
          SCORING_STRATEGIES.EXACT_MATCH,
          SCORING_STRATEGIES.LEVENSHTEIN,
          SCORING_STRATEGIES.WER,
        ],
        default: SCORING_STRATEGIES.WORD_BY_WORD,
      }
      return strategiesResponse as T
    }

    const jobMatch = /^\/jobs\/([^/]+)$/.exec(normalized)
    if (jobMatch) {
      return this.handleGetJob(decodeSegment(jobMatch[1]!)) as T
    }

    const hintMatch = /^\/practice\/sessions\/([^/]+)\/hint$/.exec(normalized)
    if (hintMatch) {
      return this.handleGetHint(
        decodeSegment(hintMatch[1]!),
        config,
      ) as T
    }

    const sessionResultMatch = /^\/practice\/sessions\/([^/]+)\/result$/.exec(
      normalized,
    )
    if (sessionResultMatch) {
      return this.buildSessionResultDto(
        this.requireSession(decodeSegment(sessionResultMatch[1]!)),
      ) as T
    }

    const lessonMediaMatch = /^\/lessons\/([^/]+)\/media$/.exec(normalized)
    if (lessonMediaMatch) {
      const lessonId = decodeSegment(lessonMediaMatch[1]!)
      const found = this.lessons.find((lesson) => lesson.id === lessonId)
      if (!found || found.status === LESSON_STATUS.FAILED) {
        throw new ApiError({
          status: 404,
          code: 'LESSON_NOT_FOUND',
          message: `Audio media for lesson "${lessonId}" was not found.`,
        })
      }
      return createSilentWavBlob(0.25) as T
    }

    const lessonAttemptsMatch = /^\/lessons\/([^/]+)\/attempts$/.exec(
      normalized,
    )
    if (lessonAttemptsMatch) {
      const lessonId = decodeSegment(lessonAttemptsMatch[1]!)
      const found = this.lessons.find((lesson) => lesson.id === lessonId)
      if (!found) {
        throw new ApiError({
          status: 404,
          code: 'LESSON_NOT_FOUND',
          message: `Lesson "${lessonId}" was not found.`,
        })
      }
      const response: LessonAttemptsResponseDto = {
        lesson_id: lessonId,
        attempts: [...(this.lessonAttempts.get(lessonId) ?? [])],
      }
      return response as T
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

    const approveLessonMatch = /^\/admin\/lessons\/([^/]+)\/approve$/.exec(
      normalized,
    )
    if (approveLessonMatch) {
      return this.handleAdminApproveLesson(
        decodeSegment(approveLessonMatch[1]!),
        config,
      ) as T
    }

    if (normalized === '/lessons') {
      // Like the backend, `owner_id` comes from the token, never the body.
      // Unlike the backend, a token-less create is still accepted (owned by
      // the demo learner) so guest demo flows keep working in Mock Mode.
      const ownerId = readAuthHeader(config)
        ? this.handleGetCurrentUser(config).id
        : MOCK_USER_IDS.DEMO
      const payload: LessonWriteDto &
        Partial<CreateLessonRequestDto> & { file_name?: string } =
        body instanceof FormData
          ? {
            title: readFormString(body, 'title'),
            source_type:
              (readFormString(body, 'source_type') as
                | MediaSourceKind
                | undefined) ?? MEDIA_SOURCE_KINDS.LOCAL_FILE,
            level: readFormString(body, 'level') as LessonLevel | undefined,
            language: readFormString(body, 'language'),
            file_name:
              body.get('file') instanceof File
                ? (body.get('file') as File).name
                : undefined,
            simulate_failure: body.get('simulate_failure') === 'true',
          }
          : ((body ?? {}) as LessonWriteDto & Partial<CreateLessonRequestDto>)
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
          sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
          language: 'en',
          level: LESSON_LEVELS.B1,
          visibility: LESSON_VISIBILITY.PRIVATE,
          status: payload.simulate_failure
            ? LESSON_STATUS.FAILED
            : LESSON_STATUS.READY,
          tags: ['custom'],
          durationSeconds: 180,
          sentenceCount: 12,
          ownerId,
          createdAt: new Date().toISOString(),
        },
        payload,
      )
      this.lessons.unshift(created)
      if (payload.simulate_failure) {
        this.lessonsSimulatingJobFailure.add(created.id)
      }

      // Like the backend 201 `LessonDetail`, carries no job id: jobs come from
      // POST /lessons/{id}/jobs. Unlike the backend (which starts as `draft`),
      // the mock lesson is READY/FAILED immediately so demos stay practicable.
      return buildMockLessonDetailDto(created) as T
    }

    const submitJobMatch = /^\/lessons\/([^/]+)\/jobs$/.exec(normalized)
    if (submitJobMatch) {
      return this.handleSubmitLessonJob(decodeSegment(submitJobMatch[1]!)) as T
    }

    if (normalized === '/practice/sessions') {
      return this.handleStartSession(body as StartSessionRequestDto) as T
    }

    const submitAttemptMatch =
      /^\/practice\/sessions\/([^/]+)\/attempts$/.exec(normalized)
    if (submitAttemptMatch) {
      return this.handleSubmitAttempt(
        decodeSegment(submitAttemptMatch[1]!),
        body as SubmitAttemptRequestDto,
      ) as T
    }

    const skipSentenceMatch = /^\/practice\/sessions\/([^/]+)\/skip$/.exec(
      normalized,
    )
    if (skipSentenceMatch) {
      return this.handleSkipSentence(
        decodeSegment(skipSentenceMatch[1]!),
        body as SkipSentenceRequestDto,
      ) as T
    }

    const finishSessionMatch = /^\/practice\/sessions\/([^/]+)\/finish$/.exec(
      normalized,
    )
    if (finishSessionMatch) {
      return this.handleFinishSession(
        decodeSegment(finishSessionMatch[1]!),
      ) as T
    }

    const cancelJobMatch = /^\/jobs\/([^/]+)\/cancel$/.exec(normalized)
    if (cancelJobMatch) {
      const jobId = decodeSegment(cancelJobMatch[1]!)
      const record = this.jobs.get(jobId)
      if (record) {
        const current = this.resolveJobDto(record, Date.now())
        if (!isTerminalJobStatus(current.status)) {
          const wasPending = current.status === JOB_STATUS.PENDING
          record.dto = {
            ...current,
            status: JOB_STATUS.CANCELLED,
            // Mirrors backend job_states.py: Pending cancels directly (+1 version,
            // cancel_requested=false); running states raise cancel_requested then
            // confirm_cancel (+2 versions, cancel_requested=true).
            cancel_requested: !wasPending,
            version: current.version + (wasPending ? 1 : 2),
            updated_at: new Date().toISOString(),
          }
          const lesson = this.lessons.find(
            (item) => item.id === current.lesson_id,
          )
          if (lesson) {
            lesson.status = LESSON_STATUS.FAILED
          }
        }
      }
      return undefined as T
    }

    const retryJobMatch = /^\/jobs\/([^/]+)\/retry$/.exec(normalized)
    if (retryJobMatch) {
      const jobId = decodeSegment(retryJobMatch[1]!)
      const record = this.jobs.get(jobId)
      if (!record) {
        throw new ApiError({
          status: 404,
          code: 'JOB_NOT_FOUND',
          message: 'Job not found',
        })
      }
      const nowMs = Date.now()
      const current = this.resolveJobDto(record, nowMs)
      const lesson = this.lessons.find((item) => item.id === current.lesson_id)
      // Mirrors backend retry_media_job.py check order:
      // 1. Lesson already processing / another active job -> 409 JOB_ALREADY_RUNNING
      // 2. Lesson not in `failed` state (e.g. a newer job already made it `ready`) -> 409 INVALID_JOB_TRANSITION
      // 3. Job itself not retryable (not FAILED, PERMANENT, or attempts exhausted) -> 409 INVALID_JOB_TRANSITION
      const hasRunningJob =
        lesson?.status === LESSON_STATUS.PROCESSING ||
        Array.from(this.jobs.values()).some(
          (other) =>
            other.dto.job_id !== jobId &&
            other.dto.lesson_id === current.lesson_id &&
            !isTerminalJobStatus(this.resolveJobDto(other, nowMs).status),
        )
      if (hasRunningJob) {
        throw new ApiError({
          status: 409,
          code: 'JOB_ALREADY_RUNNING',
          message: 'This lesson already has a job in progress.',
        })
      }
      if (lesson && lesson.status !== LESSON_STATUS.FAILED) {
        throw new ApiError({
          status: 409,
          code: 'INVALID_JOB_TRANSITION',
          message: 'Only failed lessons can be retried.',
        })
      }
      if (
        current.status !== JOB_STATUS.FAILED ||
        current.error_kind === JOB_ERROR_KINDS.PERMANENT ||
        current.attempt >= current.max_attempts
      ) {
        throw new ApiError({
          status: 409,
          code: 'INVALID_JOB_TRANSITION',
          message:
            current.status === JOB_STATUS.CANCELLED
              ? 'Cancelled jobs cannot be retried.'
              : current.error_kind === JOB_ERROR_KINDS.PERMANENT
                ? 'Jobs with permanent errors cannot be retried.'
                : current.attempt >= current.max_attempts
                  ? 'Maximum retry attempts have been exhausted.'
                  : 'Only failed jobs can be retried.',
        })
      }
      record.shouldFail = false
      record.createdAtMs = nowMs
      record.dto = {
        ...current,
        status: JOB_STATUS.PENDING,
        attempt: current.attempt + 1,
        version: current.version + 1,
        error: null,
        error_kind: null,
        cancel_requested: false,
        updated_at: new Date(nowMs).toISOString(),
      }
      if (lesson) {
        lesson.status = LESSON_STATUS.PROCESSING
      }
      return { ...record.dto } as T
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

    const visibilityMatch = /^\/lessons\/([^/]+)\/visibility$/.exec(normalized)
    if (visibilityMatch) {
      const rawId = visibilityMatch[1]!
      let lessonId = rawId
      try {
        lessonId = decodeURIComponent(rawId)
      } catch {
        lessonId = rawId
      }
      const index = this.lessons.findIndex((lesson) => lesson.id === lessonId)
      if (index === -1) {
        throw new ApiError({
          status: 404,
          code: 'LESSON_NOT_FOUND',
          message: `Lesson "${lessonId}" was not found.`,
        })
      }
      const current = this.requireLessonAccess(this.lessons[index]!, config, {
        allowAdmin: true,
      })
      const caller = this.handleGetCurrentUser(config)
      const payload = (body ?? {}) as { visibility?: LessonVisibility }
      const nextVisibility = payload.visibility ?? current.visibility
      // Backend SetVisibility: only an admin may go straight to public.
      if (
        nextVisibility === LESSON_VISIBILITY.PUBLIC &&
        caller.role !== USER_ROLES.ADMIN
      ) {
        throw new ApiError({
          status: 400,
          code: 'INVALID_LESSON',
          message: 'A lesson must be reviewed before it becomes public',
        })
      }
      if (
        nextVisibility !== LESSON_VISIBILITY.PRIVATE &&
        current.status !== LESSON_STATUS.READY
      ) {
        throw new ApiError({
          status: 400,
          code: 'INVALID_LESSON',
          message:
            'Only ready lessons can be submitted for review or published.',
        })
      }
      const updated: LessonSummary = {
        ...current,
        visibility: nextVisibility,
        updatedAt: new Date().toISOString(),
      }
      this.lessons[index] = updated
      return buildMockLessonDetailDto(updated) as T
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

    const adminUserMatch = /^\/admin\/users\/([^/]+)$/.exec(normalized)
    if (adminUserMatch) {
      return this.handleAdminUpdateUser(
        decodeSegment(adminUserMatch[1]!),
        body as UpdateAdminUserRequestDto,
        config,
      ) as T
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
      // PATCH is owner-only on the backend (UpdateLesson ignores admin role).
      this.requireLessonAccess(this.lessons[index]!, config, {
        allowAdmin: false,
      })
      const patchPayload = (body ?? {}) as {
        title?: string | null
        level?: LessonLevel | null
        tags?: string[] | null
      }
      const allowedPatch: LessonWriteDto = {}
      if (patchPayload.title !== undefined && patchPayload.title !== null) {
        allowedPatch.title = patchPayload.title
      }
      if ('level' in patchPayload) {
        allowedPatch.level = patchPayload.level ?? null
      }
      if (patchPayload.tags !== undefined && patchPayload.tags !== null) {
        allowedPatch.tags = patchPayload.tags
      }
      const updated = this.updateLessonAt(index, allowedPatch)
      return buildMockLessonDetailDto(updated) as T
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
      this.requireLessonAccess(this.lessons[index]!, config, {
        allowAdmin: true,
      })
      this.lessons.splice(index, 1)
      this.lessonsSimulatingJobFailure.delete(lessonId)
      this.deletedLessonIds.add(lessonId)
      for (const [jobId, record] of this.jobs) {
        if (record.dto.lesson_id === lessonId) {
          this.jobs.delete(jobId)
        }
      }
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
      updatedAt: new Date().toISOString(),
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

    if (!existing.user.is_active) {
      throw new ApiError({
        status: 403,
        code: 'USER_INACTIVE',
        message: 'This account has been deactivated.',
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

    // Backend `RefreshTokens.execute` raises `InvalidTokenError` (401) for an
    // unknown account and calls `user.ensure_can_log_in()` without wrapping
    // `DomainError`, so `InactiveUserError` maps to 403 `USER_INACTIVE`.
    const existing = this.usersByEmail.get(email)
    if (!existing) {
      throw new ApiError({
        status: 401,
        code: 'INVALID_TOKEN',
        message: 'Refresh token is invalid or expired.',
      })
    }

    if (!existing.user.is_active) {
      throw new ApiError({
        status: 403,
        code: 'USER_INACTIVE',
        message: 'This account has been deactivated.',
      })
    }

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

    // Backend `get_current_user` runs `ensure_can_log_in()` and turns the
    // InactiveUserError into 401 INVALID_TOKEN, so a locked account loses
    // every authenticated route at once.
    if (!existing.user.is_active) {
      throw new ApiError({
        status: 401,
        code: 'INVALID_TOKEN',
        message: 'Invalid or expired token',
      })
    }

    return { ...existing.user }
  }

  /**
   * Mirrors backend `_OwnedLessonLoader._owned`: the caller must be signed in
   * and own the lesson; admins pass only where the use case allows them.
   */
  private requireLessonAccess(
    lesson: LessonSummary,
    config: RequestConfig | undefined,
    options: { allowAdmin: boolean },
  ): LessonSummary {
    const current = this.handleGetCurrentUser(config)
    const isOwner = lesson.ownerId === current.id
    const isAdmin = current.role === USER_ROLES.ADMIN
    if (!isOwner && !(options.allowAdmin && isAdmin)) {
      throw new ApiError({
        status: 403,
        code: 'FORBIDDEN',
        message: 'Only the owner can change this lesson',
      })
    }
    return lesson
  }

  private requireAdmin(config?: RequestConfig): UserDto {
    const current = this.handleGetCurrentUser(config)
    if (current.role !== USER_ROLES.ADMIN) {
      throw new ApiError({
        status: 403,
        code: 'FORBIDDEN',
        message: 'Administrator access is required for this endpoint.',
      })
    }
    return current
  }

  private handleAdminListUsers(
    path: string,
    config?: RequestConfig,
  ): PaginatedResponse<UserDto> {
    this.requireAdmin(config)
    const users = Array.from(this.usersByEmail.values()).map((record) => ({
      ...record.user,
    }))
    return paginateItems(users, path, config)
  }

  private handleAdminListAuditLogs(
    path: string,
    config?: RequestConfig,
  ): PaginatedResponse<AdminAuditLogResponseDto> {
    this.requireAdmin(config)
    const rawAction = readQueryValue(path, config, 'action')
    const filtered =
      typeof rawAction === 'string'
        ? this.auditEntries.filter((entry) => entry.action === rawAction)
        : this.auditEntries
    return paginateItems(filtered, path, config)
  }

  private appendAuditEntry(
    actor: UserDto,
    action: AdminAuditAction,
    targetType: string,
    targetId: string,
    targetLabel: string,
    details: Record<string, unknown>,
  ): void {
    this.idSequence += 1
    this.auditEntries.unshift({
      id: `mock-audit-${Date.now()}-${this.idSequence}`,
      occurred_at: new Date().toISOString(),
      action,
      actor_id: actor.id,
      actor_email: actor.email,
      target_type: targetType,
      target_id: targetId,
      target_label: targetLabel,
      details,
      request_id: null,
    })
  }

  private handleAdminUpdateUser(
    userId: string,
    payload?: UpdateAdminUserRequestDto,
    config?: RequestConfig,
  ): UserDto {
    const actor = this.requireAdmin(config)
    const targetRecord = Array.from(this.usersByEmail.values()).find(
      (record) => record.user.id === userId,
    )
    if (!targetRecord) {
      throw new ApiError({
        status: 404,
        code: 'USER_NOT_FOUND',
        message: `User "${userId}" was not found.`,
      })
    }

    const nextIsActive = payload?.is_active
    const nextRole = payload?.role

    if (
      nextRole !== undefined &&
      nextRole !== USER_ROLES.USER &&
      nextRole !== USER_ROLES.ADMIN
    ) {
      throw new ApiError({
        status: 422,
        code: 'VALIDATION_ERROR',
        message: `Invalid role "${String(nextRole)}".`,
      })
    }

    if (targetRecord.user.id === actor.id) {
      if (nextIsActive === false) {
        throw new ApiError({
          status: 403,
          code: 'FORBIDDEN',
          message: 'Administrators cannot deactivate their own account.',
        })
      }
      if (nextRole !== undefined && nextRole !== USER_ROLES.ADMIN) {
        throw new ApiError({
          status: 403,
          code: 'FORBIDDEN',
          message: 'Administrators cannot demote their own role.',
        })
      }
    }

    const updatedUser: UserDto = {
      ...targetRecord.user,
      is_active:
        nextIsActive !== undefined ? nextIsActive : targetRecord.user.is_active,
      role: (nextRole ?? targetRecord.user.role) as UserRole,
      updated_at: new Date().toISOString(),
    }
    const changes: Record<string, unknown> = {}
    if (
      nextIsActive !== undefined &&
      nextIsActive !== targetRecord.user.is_active
    ) {
      changes.is_active = {
        from: targetRecord.user.is_active,
        to: nextIsActive,
      }
    }
    if (nextRole !== undefined && nextRole !== targetRecord.user.role) {
      changes.role = { from: targetRecord.user.role, to: nextRole }
    }
    targetRecord.user = updatedUser
    if (Object.keys(changes).length > 0) {
      this.appendAuditEntry(
        actor,
        'user.access_changed',
        'user',
        updatedUser.id,
        updatedUser.email,
        changes,
      )
    }
    return { ...updatedUser }
  }

  private handleAdminListLessons(
    path: string,
    config?: RequestConfig,
  ): PaginatedResponse<LessonResponseDto> {
    this.requireAdmin(config)
    const rawVisibility = readQueryValue(path, config, 'visibility')
    const visibilityFilter =
      typeof rawVisibility === 'string' && rawVisibility.trim().length > 0
        ? rawVisibility.trim().toLowerCase()
        : null

    const filtered = visibilityFilter
      ? this.lessons.filter((lesson) => lesson.visibility === visibilityFilter)
      : this.lessons
    const page = paginateItems(filtered, path, config)
    return {
      ...page,
      items: page.items.map(toLessonResponseDto),
    }
  }

  private handleAdminApproveLesson(
    lessonId: string,
    config?: RequestConfig,
  ): LessonResponseDto {
    const actor = this.requireAdmin(config)
    const index = this.lessons.findIndex((lesson) => lesson.id === lessonId)
    if (index === -1) {
      throw new ApiError({
        status: 404,
        code: 'LESSON_NOT_FOUND',
        message: `Lesson "${lessonId}" was not found.`,
      })
    }
    const current = this.lessons[index]!
    if (
      // Backend `Lesson.approve()` only checks the review state.
      current.visibility !== LESSON_VISIBILITY.PENDING_REVIEW
    ) {
      throw new ApiError({
        status: 400,
        code: 'INVALID_LESSON',
        message: 'This lesson is not waiting for review',
      })
    }

    const updated: LessonSummary = {
      ...current,
      visibility: LESSON_VISIBILITY.PUBLIC,
      updatedAt: new Date().toISOString(),
    }
    this.lessons[index] = updated
    this.appendAuditEntry(
      actor,
      'lesson.approved',
      'lesson',
      updated.id,
      updated.title,
      { owner_id: updated.ownerId },
    )
    return toLessonResponseDto(updated)
  }

  private handleAdminListJobs(
    path: string,
    config?: RequestConfig,
  ): PaginatedResponse<AdminJobResponseDto> {
    this.requireAdmin(config)
    const nowMs = Date.now()
    const mergedById = new Map<string, AdminJobResponseDto>()

    for (const record of this.jobs.values()) {
      const dto = this.resolveJobDto(record, nowMs)
      const lesson = this.lessons.find((item) => item.id === dto.lesson_id)
      const updatedMs = Date.parse(dto.updated_at)
      const isStalled =
        !isTerminalJobStatus(dto.status) &&
        Number.isFinite(updatedMs) &&
        nowMs - updatedMs >= STALLED_JOB_THRESHOLD_MS

      mergedById.set(dto.job_id, {
        ...dto,
        lesson_title: lesson?.title ?? null,
        owner_email: null,
        is_stalled: isStalled,
      })
    }

    for (const seeded of this.seededMonitorJobs) {
      if (!mergedById.has(seeded.job_id)) {
        mergedById.set(seeded.job_id, { ...seeded })
      }
    }

    const rawStalled = readQueryValue(path, config, 'stalled')
    const stalledOnly =
      rawStalled === true ||
      (typeof rawStalled === 'string' &&
        rawStalled.trim().toLowerCase() === 'true')

    // Contract section 4.4 lists running and stalled jobs only.
    const allJobs = Array.from(mergedById.values()).filter(
      (job) => !isTerminalJobStatus(job.status),
    )
    const filtered = stalledOnly
      ? allJobs.filter((job) => Boolean(job.is_stalled))
      : allJobs

    return paginateItems(filtered, path, config)
  }

  private requireSession(sessionId: string): MockPracticeSessionRecord {
    const session = this.practiceSessions.get(sessionId)
    if (!session) {
      throw new ApiError({
        status: 404,
        code: 'NOT_FOUND',
        message: `Practice session "${sessionId}" was not found.`,
      })
    }
    return session
  }

  /**
   * Synchronizes simulated `MockJobTransport` status updates into the in-memory
   * mock job table so terminal jobs (`DONE`/`FAILED`) unblock subsequent
   * `POST /lessons/{id}/jobs` retries in Mock Mode.
   */
  public syncJobStatus(
    jobId: string,
    status: JobStatus,
    error?: string | null,
    errorKind?: string | null,
  ): void {
    const record = this.jobs.get(jobId)
    if (!record || isTerminalJobStatus(record.dto.status)) {
      return
    }
    if (record.dto.status === status) {
      return
    }
    const failed = status === JOB_STATUS.FAILED
    record.dto = {
      ...record.dto,
      status,
      version: record.dto.version + 1,
      error: failed
        ? (error ?? 'Simulated failure: unable to transcribe audio source.')
        : null,
      error_kind: failed
        ? (errorKind === JOB_ERROR_KINDS.PERMANENT
            ? JOB_ERROR_KINDS.PERMANENT
            : JOB_ERROR_KINDS.TRANSIENT)
        : null,
      updated_at: new Date().toISOString(),
    }
    if (isTerminalJobStatus(status)) {
      const lesson = this.lessons.find(
        (item) => item.id === record.dto.lesson_id,
      )
      if (lesson) {
        lesson.status =
          status === JOB_STATUS.DONE
            ? LESSON_STATUS.READY
            : LESSON_STATUS.FAILED
      }
    }
  }

  /**
   * Pure wall-clock projection of a mock job's pipeline state from `createdAtMs`
   * without mutating `record.dto`, matching real `read_job`'s pure lookup semantics.
   */
  private resolveJobDto(record: MockJobRecord, nowMs: number): JobResponseDto {
    if (isTerminalJobStatus(record.dto.status)) {
      return { ...record.dto }
    }

    const pipeline = record.shouldFail
      ? MOCK_JOB_FAILURE_PIPELINE
      : MOCK_JOB_SUCCESS_PIPELINE
    const elapsedSteps = Math.min(
      pipeline.length - 1,
      Math.floor(Math.max(0, nowMs - record.createdAtMs) / this.jobStepIntervalMs),
    )
    const currentIdx = Math.max(0, pipeline.indexOf(record.dto.status))
    if (elapsedSteps <= currentIdx) {
      return { ...record.dto }
    }

    const scheduledStatus = pipeline[elapsedSteps]!
    const failed = scheduledStatus === JOB_STATUS.FAILED
    return {
      ...record.dto,
      status: scheduledStatus,
      version: 1 + elapsedSteps,
      error: failed
        ? 'Simulated failure: unable to transcribe audio source.'
        : null,
      error_kind: failed ? JOB_ERROR_KINDS.TRANSIENT : null,
      updated_at: new Date(
        record.createdAtMs + elapsedSteps * this.jobStepIntervalMs,
      ).toISOString(),
    }
  }

  /** Mirrors backend `GET /jobs/{id}` -> 200 `JobResponse` (pure wall-clock read). */
  private handleGetJob(jobId: string): JobResponseDto {
    const record = this.jobs.get(jobId)
    if (!record) {
      throw new ApiError({
        status: 404,
        code: 'JOB_NOT_FOUND',
        message: 'Job not found',
      })
    }
    return this.resolveJobDto(record, Date.now())
  }

  /**
   * Mirrors backend `POST /lessons/{id}/jobs` -> 202 `JobResponse`,
   * enforcing 409 `JOB_ALREADY_RUNNING` while an active job exists for the lesson.
   */
  private handleSubmitLessonJob(lessonId: string): JobResponseDto {
    const lesson = this.lessons.find((item) => item.id === lessonId)
    if (!lesson) {
      throw new ApiError({
        status: 404,
        code: 'LESSON_NOT_FOUND',
        message: `Lesson "${lessonId}" was not found.`,
      })
    }

    const nowMs = Date.now()
    const hasRunningJob =
      lesson.status === LESSON_STATUS.PROCESSING ||
      Array.from(this.jobs.values()).some(
        (record) =>
          record.dto.lesson_id === lessonId &&
          !isTerminalJobStatus(this.resolveJobDto(record, nowMs).status),
      )
    if (hasRunningJob) {
      throw new ApiError({
        status: 409,
        code: 'JOB_ALREADY_RUNNING',
        message: 'This lesson already has a job in progress.',
      })
    }

    this.idSequence += 1
    const uniqueSuffix = `${nowMs}-${this.idSequence}`
    // MockJobTransport fails any job whose id contains "fail".
    const shouldFail = this.lessonsSimulatingJobFailure.has(lessonId)
    const jobId = shouldFail
      ? `mock-job-fail-${uniqueSuffix}`
      : `mock-job-${uniqueSuffix}`
    const now = new Date(nowMs).toISOString()

    const dto: JobResponseDto = {
      job_id: jobId,
      lesson_id: lessonId,
      status: JOB_STATUS.PENDING,
      attempt: 1,
      max_attempts: 3,
      version: 1,
      error: null,
      error_kind: null,
      cancel_requested: false,
      created_at: now,
      updated_at: now,
    }
    this.jobs.set(jobId, {
      dto,
      shouldFail,
      createdAtMs: nowMs,
    })

    return { ...dto }
  }

  private handleStartSession(
    payload?: StartSessionRequestDto,
  ): StartSessionResponseDto {
    const lessonId = payload?.lesson_id ?? ''
    const lesson = this.lessons.find((item) => item.id === lessonId)
    if (!lesson) {
      throw new ApiError({
        status: 404,
        code: 'LESSON_NOT_FOUND',
        message: `Lesson "${lessonId}" was not found.`,
      })
    }

    const detail = buildMockLessonDetailDto(lesson)
    const mode = payload?.mode ?? PRACTICE_MODES.FULL
    const strategy = payload?.strategy ?? SCORING_STRATEGIES.WORD_BY_WORD
    const difficulty = payload?.difficulty ?? null

    this.idSequence += 1
    const sessionId = `mock-session-${Date.now()}-${this.idSequence}`
    const startedAt = new Date().toISOString()
    const clozeByIndex = new Map<number, number[]>()

    const sentences = detail.sentences.map((sentence) => {
      const clozeIndexes = computeClozeIndexes(
        extractDisplayWordTokens(sentence.text),
        mode,
        difficulty,
      )
      clozeByIndex.set(sentence.index, clozeIndexes)
      return {
        index: sentence.index,
        start_seconds: sentence.start_seconds,
        end_seconds: sentence.end_seconds,
        cloze_indexes: clozeIndexes,
      }
    })

    this.practiceSessions.set(sessionId, {
      sessionId,
      lessonId,
      mode,
      strategy,
      difficulty,
      startedAt,
      finishedAt: null,
      sentences: detail.sentences,
      clozeByIndex,
      hintsByIndex: new Map(),
      resultsByIndex: new Map(),
    })

    return {
      session_id: sessionId,
      lesson_id: lessonId,
      mode,
      strategy,
      started_at: startedAt,
      sentences,
    }
  }

  private handleSubmitAttempt(
    sessionId: string,
    payload?: SubmitAttemptRequestDto,
  ): SubmitAttemptResponseDto {
    const session = this.requireSession(sessionId)
    const sentenceIndex = payload?.sentence_index ?? -1
    const sentence = session.sentences.find((s) => s.index === sentenceIndex)
    if (!sentence) {
      throw new ApiError({
        status: 422,
        code: 'VALIDATION_ERROR',
        message: `Sentence index ${sentenceIndex} is out of range.`,
      })
    }

    const typedText = payload?.typed_text ?? ''
    const scored = scoreAttempt(sentence.text, typedText, session.strategy)
    const hintsUsed = session.hintsByIndex.get(sentenceIndex) ?? 0
    const clozeIndexes = session.clozeByIndex.get(sentenceIndex) ?? []
    const createdAt = new Date().toISOString()

    this.idSequence += 1
    const attemptId = `mock-attempt-${Date.now()}-${this.idSequence}`

    const prev = session.resultsByIndex.get(sentenceIndex)
    session.resultsByIndex.set(sentenceIndex, {
      score: scored.score,
      status: ATTEMPT_STATUS.SUBMITTED,
      attempts: (prev?.attempts ?? 0) + 1,
      wordDiff: scored.wordDiff,
      lastTypedText: typedText,
    })

    const lessonHistory = this.lessonAttempts.get(session.lessonId) ?? []
    lessonHistory.unshift({
      attempt_id: attemptId,
      session_id: session.sessionId,
      sentence_index: sentenceIndex,
      typed_text: typedText,
      score: scored.score,
      score_percent: scored.scorePercent,
      strategy: session.strategy,
      status: ATTEMPT_STATUS.SUBMITTED,
      word_diff: scored.wordDiff,
      cloze_indexes: clozeIndexes,
      hints_used: hintsUsed,
      created_at: createdAt,
    })
    this.lessonAttempts.set(session.lessonId, lessonHistory)

    return {
      attempt_id: attemptId,
      lesson_id: session.lessonId,
      sentence_index: sentenceIndex,
      score: scored.score,
      score_percent: scored.scorePercent,
      strategy: session.strategy,
      mode: session.mode,
      status: ATTEMPT_STATUS.SUBMITTED,
      word_diff: scored.wordDiff,
      error_summary: scored.errorSummary,
      details: scored.details,
      cloze_indexes: clozeIndexes,
      hints_used: hintsUsed,
      created_at: createdAt,
    }
  }

  private handleSkipSentence(
    sessionId: string,
    payload?: SkipSentenceRequestDto,
  ): SkipSentenceResponseDto {
    const session = this.requireSession(sessionId)
    const sentenceIndex = payload?.sentence_index ?? -1
    const sentence = session.sentences.find((s) => s.index === sentenceIndex)
    if (!sentence) {
      throw new ApiError({
        status: 422,
        code: 'VALIDATION_ERROR',
        message: `Sentence index ${sentenceIndex} is out of range.`,
      })
    }

    this.idSequence += 1
    const attemptId = `mock-skip-${Date.now()}-${this.idSequence}`
    const createdAt = new Date().toISOString()
    const clozeIndexes = session.clozeByIndex.get(sentenceIndex) ?? []
    const hintsUsed = session.hintsByIndex.get(sentenceIndex) ?? 0
    const prev = session.resultsByIndex.get(sentenceIndex)

    session.resultsByIndex.set(sentenceIndex, {
      score: 0,
      status: ATTEMPT_STATUS.SKIPPED,
      attempts: (prev?.attempts ?? 0) + 1,
      wordDiff: [],
      lastTypedText: '',
    })

    const lessonHistory = this.lessonAttempts.get(session.lessonId) ?? []
    lessonHistory.unshift({
      attempt_id: attemptId,
      session_id: session.sessionId,
      sentence_index: sentenceIndex,
      typed_text: '',
      score: 0,
      score_percent: 0,
      strategy: session.strategy,
      status: ATTEMPT_STATUS.SKIPPED,
      word_diff: [],
      cloze_indexes: clozeIndexes,
      hints_used: hintsUsed,
      created_at: createdAt,
    })
    this.lessonAttempts.set(session.lessonId, lessonHistory)

    return {
      attempt_id: attemptId,
      sentence_index: sentenceIndex,
      score: 0,
      status: ATTEMPT_STATUS.SKIPPED,
    }
  }

  private handleGetHint(
    sessionId: string,
    config?: RequestConfig,
  ): HintResponseDto {
    const session = this.requireSession(sessionId)
    const sentenceIndex = Number(config?.query?.sentence_index)
    const rawLevel = Number(config?.query?.level)
    const sentence = session.sentences.find((s) => s.index === sentenceIndex)

    if (!sentence || (rawLevel !== 1 && rawLevel !== 2 && rawLevel !== 3)) {
      throw new ApiError({
        status: 422,
        code: 'VALIDATION_ERROR',
        message: 'Valid sentence_index and hint level (1, 2, or 3) are required.',
      })
    }

    const level = rawLevel as HintLevel
    const nextCount = (session.hintsByIndex.get(sentenceIndex) ?? 0) + 1
    session.hintsByIndex.set(sentenceIndex, nextCount)
    const lastTyped =
      session.resultsByIndex.get(sentenceIndex)?.lastTypedText ?? ''

    return buildMockHint(sentence.text, lastTyped, level, nextCount)
  }

  private handleFinishSession(sessionId: string): SessionResultResponseDto {
    const session = this.requireSession(sessionId)
    if (!session.finishedAt) {
      session.finishedAt = new Date().toISOString()
    }
    return this.buildSessionResultDto(session)
  }

  private buildSessionResultDto(
    session: MockPracticeSessionRecord,
  ): SessionResultResponseDto {
    const sentences: SentenceResultDto[] = session.sentences.map((s) => {
      const record = session.resultsByIndex.get(s.index)
      return {
        sentence_index: s.index,
        score: record?.score ?? 0,
        status: record?.status ?? null,
        attempts: record?.attempts ?? 0,
        word_diff: record?.wordDiff ?? [],
      }
    })

    const totalScore =
      sentences.length === 0
        ? 0
        : Math.round(
          (sentences.reduce((sum, item) => sum + item.score, 0) /
            sentences.length) *
          10000,
        ) / 10000

    let weakestSentenceIndex: number | null = null
    let lowestScore = Number.POSITIVE_INFINITY
    for (const item of sentences) {
      if (item.attempts > 0 && item.score < lowestScore) {
        lowestScore = item.score
        weakestSentenceIndex = item.sentence_index
      }
    }

    return {
      session_id: session.sessionId,
      lesson_id: session.lessonId,
      strategy: session.strategy,
      total_score: totalScore,
      total_score_percent: Math.round(totalScore * 100),
      finished_at: session.finishedAt,
      sentences,
      weakest_sentence_index: weakestSentenceIndex,
    }
  }

  private detachDeletedLesson(lessonId: string | null): string | null {
    return lessonId !== null && this.deletedLessonIds.has(lessonId)
      ? null
      : lessonId
  }

  private getAllStatsSessions(): MockStatsSessionRecord[] {
    const liveSessions: MockStatsSessionRecord[] = []
    for (const session of this.practiceSessions.values()) {
      liveSessions.push({
        sessionId: session.sessionId,
        lessonId: session.lessonId,
        startedAt: session.startedAt,
        finishedAt: session.finishedAt,
      })
    }
    return [...this.baselineStatsSessions, ...liveSessions].map((session) => ({
      ...session,
      lessonId: this.detachDeletedLesson(session.lessonId),
    }))
  }

  private getAllStatsAttempts(): MockStatsAttemptRecord[] {
    const liveAttempts: MockStatsAttemptRecord[] = []
    for (const [lessonId, attempts] of this.lessonAttempts.entries()) {
      for (const attempt of attempts) {
        liveAttempts.push({
          lessonId,
          status: attempt.status,
          score: attempt.score,
          createdAt: attempt.created_at,
          wordDiff: attempt.word_diff,
        })
      }
    }
    return [...this.baselineStatsAttempts, ...liveAttempts].map((attempt) => ({
      ...attempt,
      lessonId: this.detachDeletedLesson(attempt.lessonId),
    }))
  }

  private handleGetStatsOverview(): OverviewStatsResponseDto {
    const allSessions = this.getAllStatsSessions()
    const allAttempts = this.getAllStatsAttempts()
    const submitted = allAttempts.filter(
      (attempt) => attempt.status === ATTEMPT_STATUS.SUBMITTED,
    )
    const skippedCount = allAttempts.filter(
      (attempt) => attempt.status === ATTEMPT_STATUS.SKIPPED,
    ).length

    const scoreSum = submitted.reduce((sum, attempt) => sum + attempt.score, 0)
    const averageScore =
      submitted.length === 0 ? 0 : roundScore(scoreSum / submitted.length)
    const bestScore =
      submitted.length === 0
        ? 0
        : roundScore(
            submitted.reduce(
              (max, attempt) => Math.max(max, attempt.score),
              0,
            ),
          )
    const finishedSessions = allSessions.filter(
      (session) => session.finishedAt !== null,
    ).length
    const practiceDays = submitted.map((attempt) => toUtcDay(attempt.createdAt))
    const streaks = computeUtcStreaks(practiceDays, formatUtcDay(new Date()))

    return {
      total_attempts: submitted.length,
      skipped_count: skippedCount,
      average_score: averageScore,
      best_score: bestScore,
      total_sessions: allSessions.length,
      finished_sessions: finishedSessions,
      current_streak: streaks.current,
      longest_streak: streaks.longest,
    }
  }

  private handleGetStatsHistory(
    path: string,
    config?: RequestConfig,
  ): ProgressHistoryResponseDto {
    const rawFrom = readQueryValue(path, config, 'from')
    const rawTo = readQueryValue(path, config, 'to')
    const rawLessonId = readQueryValue(path, config, 'lesson_id')

    let fromDate: string | null = null
    if (rawFrom !== undefined && rawFrom !== null && rawFrom !== '') {
      const value = String(rawFrom).trim()
      if (parseStrictUtcDate(value) === null) {
        throw new ApiError({
          status: 422,
          code: 'INVALID_STATS_FILTER',
          message: `Invalid 'from' date: ${value}. Expected YYYY-MM-DD.`,
        })
      }
      fromDate = value
    }

    let toDate: string | null = null
    if (rawTo !== undefined && rawTo !== null && rawTo !== '') {
      const value = String(rawTo).trim()
      if (parseStrictUtcDate(value) === null) {
        throw new ApiError({
          status: 422,
          code: 'INVALID_STATS_FILTER',
          message: `Invalid 'to' date: ${value}. Expected YYYY-MM-DD.`,
        })
      }
      toDate = value
    }

    if (fromDate !== null && toDate !== null && fromDate > toDate) {
      throw new ApiError({
        status: 422,
        code: 'INVALID_STATS_FILTER',
        message: "'from' date must be on or before 'to' date.",
      })
    }

    const lessonIdFilter =
      rawLessonId !== undefined && rawLessonId !== null && rawLessonId !== ''
        ? String(rawLessonId).trim()
        : null

    const buckets = new Map<string, { scoreSum: number; attempts: number }>()
    for (const attempt of this.getAllStatsAttempts()) {
      if (attempt.status !== ATTEMPT_STATUS.SUBMITTED) {
        continue
      }
      if (lessonIdFilter !== null && attempt.lessonId !== lessonIdFilter) {
        continue
      }
      const utcDay = toUtcDay(attempt.createdAt)
      if (fromDate !== null && utcDay < fromDate) {
        continue
      }
      if (toDate !== null && utcDay > toDate) {
        continue
      }
      const existing = buckets.get(utcDay)
      if (existing) {
        existing.scoreSum += attempt.score
        existing.attempts += 1
      } else {
        buckets.set(utcDay, { scoreSum: attempt.score, attempts: 1 })
      }
    }

    const points: ProgressPointDto[] = Array.from(buckets.entries())
      .sort(([dayA], [dayB]) => dayA.localeCompare(dayB))
      .map(([date, bucket]) => ({
        date,
        average_score: roundScore(bucket.scoreSum / bucket.attempts),
        attempts: bucket.attempts,
      }))

    return { points }
  }

  private handleGetStatsMistakes(
    path: string,
    config?: RequestConfig,
  ): MistakesReportResponseDto {
    const rawLimit = readQueryValue(path, config, 'limit')
    let limit = 20
    if (rawLimit !== undefined && rawLimit !== null) {
      const parsed =
        typeof rawLimit === 'number'
          ? rawLimit
          : typeof rawLimit === 'string' && rawLimit.trim() !== ''
            ? Number(rawLimit.trim())
            : Number.NaN
      if (!Number.isInteger(parsed) || parsed < 1 || parsed > 100) {
        throw new ApiError({
          status: 422,
          code: 'INVALID_STATS_FILTER',
          message: `limit must be between 1 and 100 (got ${String(rawLimit)}).`,
        })
      }
      limit = parsed
    }

    const rawErrorType = readQueryValue(path, config, 'error_type')
    let errorTypeFilter: MistakeErrorType | null = null
    if (rawErrorType !== undefined && rawErrorType !== null) {
      if (
        typeof rawErrorType !== 'string' ||
        !VALID_MISTAKE_ERROR_TYPES.has(rawErrorType)
      ) {
        throw new ApiError({
          status: 422,
          code: 'INVALID_STATS_FILTER',
          message:
            rawErrorType === 'correct'
              ? "error_type cannot be 'correct' for mistake stats."
              : `Invalid error_type: ${String(rawErrorType)}`,
        })
      }
      errorTypeFilter = rawErrorType as MistakeErrorType
    }

    const errorBreakdown: Record<MistakeErrorType, number> = {
      [MISTAKE_ERROR_TYPES.WRONG]: 0,
      [MISTAKE_ERROR_TYPES.MISSING]: 0,
      [MISTAKE_ERROR_TYPES.EXTRA]: 0,
    }
    const perWord = new Map<string, Record<MistakeErrorType, number>>()

    for (const attempt of this.getAllStatsAttempts()) {
      for (const item of attempt.wordDiff) {
        if (!VALID_MISTAKE_ERROR_TYPES.has(item.op)) {
          continue
        }
        const op = item.op as MistakeErrorType
        errorBreakdown[op] += 1

        if (errorTypeFilter !== null && op !== errorTypeFilter) {
          continue
        }

        const rawWord =
          op === MISTAKE_ERROR_TYPES.EXTRA
            ? item.actual
            : (item.expected ?? item.actual)
        const normalizedWord = rawWord?.trim().toLowerCase() ?? ''
        if (!normalizedWord) {
          continue
        }

        let counts = perWord.get(normalizedWord)
        if (!counts) {
          counts = {
            [MISTAKE_ERROR_TYPES.WRONG]: 0,
            [MISTAKE_ERROR_TYPES.MISSING]: 0,
            [MISTAKE_ERROR_TYPES.EXTRA]: 0,
          }
          perWord.set(normalizedWord, counts)
        }
        counts[op] += 1
      }
    }

    const mistakes: MistakeStatDto[] = Array.from(perWord.entries())
      .map(([word, counts]) => {
        let topErrorType: MistakeErrorType = MISTAKE_ERROR_TYPES.WRONG
        let topCount = -1
        for (const candidate of MISTAKE_ERROR_TYPE_ORDER) {
          if (counts[candidate] > topCount) {
            topCount = counts[candidate]
            topErrorType = candidate
          }
        }
        return {
          word,
          count:
            counts[MISTAKE_ERROR_TYPES.WRONG] +
            counts[MISTAKE_ERROR_TYPES.MISSING] +
            counts[MISTAKE_ERROR_TYPES.EXTRA],
          top_error_type: topErrorType,
        }
      })
      .sort((a, b) => b.count - a.count || a.word.localeCompare(b.word))
      .slice(0, limit)

    return {
      mistakes,
      error_breakdown: errorBreakdown,
    }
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
