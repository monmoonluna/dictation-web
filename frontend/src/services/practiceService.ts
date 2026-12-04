import { apiClient } from '@/patterns/proxy'
import {
  ATTEMPT_STATUS,
  PRACTICE_MODES,
  type HintLevel,
  type HintResponseDto,
  type LessonAttemptItemDto,
  type LessonAttemptsResponseDto,
  type PracticeDifficulty,
  type PracticeHint,
  type PracticeMode,
  type PracticeSession,
  type PracticeSessionSummary,
  type ScoringStrategyKind,
  type SentenceScoreResult,
  type SessionResultResponseDto,
  type SkipSentenceResponseDto,
  type StartSessionRequestDto,
  type StartSessionResponseDto,
  type StrategiesResponseDto,
  type SubmitAttemptRequestDto,
  type SubmitAttemptResponseDto,
  type WordDiffItem,
  type WordDiffItemDto,
} from '@/types'

const STRATEGIES_CACHE_TTL_MS = 60_000

function clampScore(value: number): number {
  if (!Number.isFinite(value)) {
    return 0
  }
  return Math.max(0, Math.min(1, value))
}

function mapWordDiffItem(dto: WordDiffItemDto): WordDiffItem {
  return {
    op: dto.op,
    expected: dto.expected,
    actual: dto.actual,
    position: dto.position,
  }
}

export function mapStartSessionDto(
  dto: StartSessionResponseDto,
): PracticeSession {
  return {
    sessionId: dto.session_id,
    lessonId: dto.lesson_id,
    mode: dto.mode,
    strategy: dto.strategy,
    startedAt: dto.started_at,
    sentences: dto.sentences.map((prompt, idx) => ({
      index: typeof prompt.index === 'number' ? prompt.index : idx,
      startSeconds: prompt.start_seconds,
      endSeconds: prompt.end_seconds,
      clozeIndexes: Array.isArray(prompt.cloze_indexes)
        ? [...prompt.cloze_indexes]
        : [],
    })),
  }
}

export function mapSubmitAttemptDto(
  dto: SubmitAttemptResponseDto,
  userInput: string,
): SentenceScoreResult {
  const score = clampScore(dto.score)
  return {
    attemptId: dto.attempt_id,
    lessonId: dto.lesson_id ?? '',
    sentenceIndex: dto.sentence_index,
    strategy: dto.strategy,
    mode: dto.mode ?? PRACTICE_MODES.FULL,
    status: dto.status,
    score,
    scorePercent:
      typeof dto.score_percent === 'number' && Number.isFinite(dto.score_percent)
        ? dto.score_percent
        : Math.round(score * 100),
    userInput,
    wordDiff: Array.isArray(dto.word_diff)
      ? dto.word_diff.map(mapWordDiffItem)
      : [],
    errorSummary: dto.error_summary ? { ...dto.error_summary } : {},
    details: dto.details ? { ...dto.details } : {},
    clozeIndexes: Array.isArray(dto.cloze_indexes) ? [...dto.cloze_indexes] : [],
    hintsUsed: typeof dto.hints_used === 'number' ? dto.hints_used : 0,
    createdAt: dto.created_at ?? new Date().toISOString(),
  }
}

export function mapSessionResultDto(
  dto: SessionResultResponseDto,
): PracticeSessionSummary {
  const totalScore = clampScore(dto.total_score)
  return {
    sessionId: dto.session_id,
    lessonId: dto.lesson_id,
    strategy: dto.strategy,
    totalScore,
    totalScorePercent:
      typeof dto.total_score_percent === 'number' &&
      Number.isFinite(dto.total_score_percent)
        ? dto.total_score_percent
        : Math.round(totalScore * 100),
    finishedAt: dto.finished_at,
    sentences: dto.sentences.map((item) => ({
      sentenceIndex: item.sentence_index,
      score: clampScore(item.score),
      status: item.status,
      attempts: item.attempts,
      wordDiff: item.word_diff.map(mapWordDiffItem),
    })),
    weakestSentenceIndex: dto.weakest_sentence_index,
  }
}

export interface StartSessionInput {
  lessonId: string
  mode: PracticeMode
  strategy: ScoringStrategyKind
  difficulty?: PracticeDifficulty | null
}

export interface SubmitAttemptInput {
  sessionId: string
  sentenceIndex: number
  typedText: string
}

export interface SkipSentenceInput {
  sessionId: string
  sentenceIndex: number
  lessonId: string
  mode: PracticeMode
  strategy: ScoringStrategyKind
}

export interface GetHintInput {
  sessionId: string
  sentenceIndex: number
  level: HintLevel
}

/**
 * Practice domain service backed exclusively by `apiClient` (Proxy Pattern #15).
 * Aligned with Member D's `/practice/*` and `/lessons/{id}/attempts` contract.
 */
export const practiceService = {
  async listStrategies(options?: {
    signal?: AbortSignal
  }): Promise<{
    strategies: ScoringStrategyKind[]
    defaultStrategy: ScoringStrategyKind
  }> {
    const dto = await apiClient.get<StrategiesResponseDto>(
      '/practice/strategies',
      {
        signal: options?.signal,
        cacheTtlMs: STRATEGIES_CACHE_TTL_MS,
      },
    )
    return {
      strategies: [...dto.strategies],
      defaultStrategy: dto.default,
    }
  },

  async startSession(
    input: StartSessionInput,
    options?: { signal?: AbortSignal },
  ): Promise<PracticeSession> {
    const body: StartSessionRequestDto = {
      lesson_id: input.lessonId,
      mode: input.mode,
      strategy: input.strategy,
      difficulty: input.difficulty ?? null,
    }
    const dto = await apiClient.post<StartSessionResponseDto>(
      '/practice/sessions',
      body,
      { signal: options?.signal },
    )
    return mapStartSessionDto(dto)
  },

  async submitAttempt(
    input: SubmitAttemptInput,
    options?: { signal?: AbortSignal },
  ): Promise<SentenceScoreResult> {
    const body: SubmitAttemptRequestDto = {
      sentence_index: input.sentenceIndex,
      typed_text: input.typedText,
    }
    const dto = await apiClient.post<SubmitAttemptResponseDto>(
      `/practice/sessions/${encodeURIComponent(input.sessionId)}/attempts`,
      body,
      { signal: options?.signal },
    )
    apiClient.invalidateCache('/stats')
    return mapSubmitAttemptDto(dto, input.typedText)
  },

  async skipSentence(
    input: SkipSentenceInput,
    options?: { signal?: AbortSignal },
  ): Promise<SentenceScoreResult> {
    const dto = await apiClient.post<SkipSentenceResponseDto>(
      `/practice/sessions/${encodeURIComponent(input.sessionId)}/skip`,
      { sentence_index: input.sentenceIndex },
      { signal: options?.signal },
    )
    apiClient.invalidateCache('/stats')
    const score = clampScore(dto.score)
    return {
      attemptId: dto.attempt_id,
      lessonId: input.lessonId,
      sentenceIndex: dto.sentence_index,
      strategy: input.strategy,
      mode: input.mode,
      status: dto.status ?? ATTEMPT_STATUS.SKIPPED,
      score,
      scorePercent: Math.round(score * 100),
      userInput: '',
      wordDiff: [],
      errorSummary: { correct: 0, wrong: 0, missing: 0, extra: 0 },
      details: {},
      clozeIndexes: [],
      hintsUsed: 0,
      createdAt: new Date().toISOString(),
    }
  },

  async getHint(
    input: GetHintInput,
    options?: { signal?: AbortSignal },
  ): Promise<PracticeHint> {
    const dto = await apiClient.get<HintResponseDto>(
      `/practice/sessions/${encodeURIComponent(input.sessionId)}/hint`,
      {
        query: {
          sentence_index: input.sentenceIndex,
          level: input.level,
        },
        signal: options?.signal,
      },
    )
    return {
      level: dto.level,
      text: dto.text,
      hintsUsed: dto.hints_used,
    }
  },

  async finishSession(
    sessionId: string,
    options?: { signal?: AbortSignal },
  ): Promise<PracticeSessionSummary> {
    const dto = await apiClient.post<SessionResultResponseDto>(
      `/practice/sessions/${encodeURIComponent(sessionId)}/finish`,
      undefined,
      { signal: options?.signal },
    )
    apiClient.invalidateCache('/stats')
    return mapSessionResultDto(dto)
  },

  async listLessonAttempts(
    lessonId: string,
    options?: { signal?: AbortSignal },
  ): Promise<LessonAttemptItemDto[]> {
    const dto = await apiClient.get<LessonAttemptsResponseDto>(
      `/lessons/${encodeURIComponent(lessonId)}/attempts`,
      { signal: options?.signal },
    )
    return [...dto.attempts]
  },
}
