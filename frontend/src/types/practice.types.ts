import type { PracticeDifficulty } from './auth.types'

export const PRACTICE_MODES = {
  FULL: 'full',
  CLOZE: 'cloze',
} as const

export type PracticeMode = (typeof PRACTICE_MODES)[keyof typeof PRACTICE_MODES]

export const SCORING_STRATEGIES = {
  EXACT_MATCH: 'exact_match',
  LEVENSHTEIN: 'levenshtein',
  WER: 'wer',
  WORD_BY_WORD: 'word_by_word',
} as const

export type KnownScoringStrategy =
  (typeof SCORING_STRATEGIES)[keyof typeof SCORING_STRATEGIES]

/** Open-ended strategy identifier supporting dynamic backend strategies (e.g. `cer`). */
export type ScoringStrategyKind = KnownScoringStrategy | (string & {})

export const WORD_DIFF_STATUS = {
  CORRECT: 'correct',
  WRONG: 'wrong',
  MISSING: 'missing',
  EXTRA: 'extra',
} as const

export type WordDiffStatus =
  (typeof WORD_DIFF_STATUS)[keyof typeof WORD_DIFF_STATUS]

export const ATTEMPT_STATUS = {
  SUBMITTED: 'submitted',
  SKIPPED: 'skipped',
} as const

export type AttemptStatus =
  (typeof ATTEMPT_STATUS)[keyof typeof ATTEMPT_STATUS]

export const PLAYBACK_SPEEDS = [0.5, 0.75, 1.0, 1.25, 1.5] as const

export type PlaybackSpeed = (typeof PLAYBACK_SPEEDS)[number]

export type HintLevel = 1 | 2 | 3

/** Matches backend/app/domain/ports/scoring_strategy.py (score in [0, 1]) */
export interface ScoringResultDto {
  score: number
  details: Record<string, number>
}

/** Wire DTOs aligned with Member D `backend/app/api/schemas/practice_schemas.py` */
export interface StartSessionRequestDto {
  lesson_id: string
  mode: PracticeMode
  strategy: ScoringStrategyKind
  difficulty?: PracticeDifficulty | null
}

export interface SentencePromptDto {
  index: number
  start_seconds: number
  end_seconds: number
  cloze_indexes?: number[] | null
}

export interface StartSessionResponseDto {
  session_id: string
  lesson_id: string
  mode: PracticeMode
  strategy: ScoringStrategyKind
  started_at: string
  sentences: SentencePromptDto[]
}

export interface SubmitAttemptRequestDto {
  sentence_index: number
  typed_text: string
}

export interface WordDiffItemDto {
  op: WordDiffStatus
  expected: string | null
  actual: string | null
  position: number
}

export interface SubmitAttemptResponseDto {
  attempt_id: string
  lesson_id?: string
  sentence_index: number
  score: number
  score_percent?: number
  strategy: ScoringStrategyKind
  mode?: PracticeMode
  status: AttemptStatus
  word_diff?: WordDiffItemDto[] | null
  error_summary?: Record<string, number> | null
  details?: Record<string, number> | null
  cloze_indexes?: number[] | null
  hints_used?: number
  created_at?: string
}

export interface LessonAttemptItemDto {
  attempt_id: string
  session_id: string | null
  sentence_index: number
  typed_text: string
  score: number
  score_percent: number
  strategy: ScoringStrategyKind
  status: AttemptStatus
  word_diff: WordDiffItemDto[]
  cloze_indexes: number[]
  hints_used: number
  created_at: string
}

export interface LessonAttemptsResponseDto {
  lesson_id: string
  attempts: LessonAttemptItemDto[]
}

export interface SkipSentenceRequestDto {
  sentence_index: number
}

export interface SkipSentenceResponseDto {
  attempt_id: string
  sentence_index: number
  score: number
  status: AttemptStatus
}

export interface HintResponseDto {
  level: HintLevel
  text: string
  hints_used: number
}

export interface SentenceResultDto {
  sentence_index: number
  score: number
  status: AttemptStatus | null
  attempts: number
  word_diff: WordDiffItemDto[]
}

export interface SessionResultResponseDto {
  session_id: string
  lesson_id: string
  strategy: ScoringStrategyKind
  total_score: number
  total_score_percent: number
  finished_at: string | null
  sentences: SentenceResultDto[]
  weakest_sentence_index: number | null
}

export interface StrategiesResponseDto {
  strategies: ScoringStrategyKind[]
  default: ScoringStrategyKind
}

/** Frontend camelCase domain models */
export interface WordDiffItem {
  op: WordDiffStatus
  expected: string | null
  actual: string | null
  position: number
}

export interface SentencePrompt {
  index: number
  startSeconds: number
  endSeconds: number
  clozeIndexes: number[]
}

export interface PracticeSession {
  sessionId: string
  lessonId: string
  mode: PracticeMode
  strategy: ScoringStrategyKind
  startedAt: string
  sentences: SentencePrompt[]
}

export interface SentenceScoreResult {
  attemptId: string
  lessonId: string
  sentenceIndex: number
  strategy: ScoringStrategyKind
  mode: PracticeMode
  status: AttemptStatus
  /** Normalized score in [0, 1] matching backend ScoringStrategy contract */
  score: number
  scorePercent: number
  userInput: string
  wordDiff: WordDiffItem[]
  errorSummary: Record<string, number>
  details: Record<string, number>
  clozeIndexes: number[]
  hintsUsed: number
  createdAt: string
}

export interface PracticeHint {
  level: HintLevel
  text: string
  hintsUsed: number
}

export interface PracticeSentenceSummary {
  sentenceIndex: number
  score: number
  status: AttemptStatus | null
  attempts: number
  wordDiff: WordDiffItem[]
}

export interface PracticeSessionSummary {
  sessionId: string
  lessonId: string
  strategy: ScoringStrategyKind
  totalScore: number
  totalScorePercent: number
  finishedAt: string | null
  sentences: PracticeSentenceSummary[]
  weakestSentenceIndex: number | null
}

export interface PracticeHistoryEntry {
  id: string
  lessonId: string
  lessonTitle: string
  mode: PracticeMode
  averageScore: number
  completedSentences: number
  totalSentences: number
  completedAt: string
}

export interface PracticeDashboardStats {
  totalSessions: number
  averageAccuracyPercent: number
  currentStreakDays: number
  totalSentencesPracticed: number
  commonMistakeWords: Array<{ word: string; count: number }>
  recentHistory: PracticeHistoryEntry[]
}
