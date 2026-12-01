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

export type ScoringStrategyKind =
  (typeof SCORING_STRATEGIES)[keyof typeof SCORING_STRATEGIES]

export const WORD_DIFF_STATUS = {
  CORRECT: 'correct',
  WRONG: 'wrong',
  MISSING: 'missing',
  EXTRA: 'extra',
} as const

export type WordDiffStatus =
  (typeof WORD_DIFF_STATUS)[keyof typeof WORD_DIFF_STATUS]

/** Matches backend/app/domain/ports/scoring_strategy.py (score in [0, 1]) */
export interface ScoringResultDto {
  score: number
  details: Record<string, number>
}

export interface WordDiffItem {
  word: string
  status: WordDiffStatus
  expected?: string
}

export interface SentenceScoreResult {
  sentenceId: string
  strategy: ScoringStrategyKind
  /** Normalized score in [0, 1] matching backend ScoringStrategy contract */
  score: number
  accuracyPercent: number
  userInput: string
  expectedText: string
  diffs: WordDiffItem[]
  details: Record<string, number>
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
