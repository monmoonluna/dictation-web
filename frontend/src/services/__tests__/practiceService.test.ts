import { afterEach, describe, expect, it, vi } from 'vitest'
import { apiClient } from '@/patterns/proxy'
import {
  ATTEMPT_STATUS,
  PRACTICE_DIFFICULTIES,
  PRACTICE_MODES,
  SCORING_STRATEGIES,
  WORD_DIFF_STATUS,
  type HintResponseDto,
  type SessionResultResponseDto,
  type SkipSentenceResponseDto,
  type StartSessionResponseDto,
  type StrategiesResponseDto,
  type SubmitAttemptResponseDto,
} from '@/types'
import {
  mapSessionResultDto,
  mapStartSessionDto,
  mapSubmitAttemptDto,
  practiceService,
} from '../practiceService'

describe('practiceService', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('lists scoring strategies and maps default strategy', async () => {
    const response: StrategiesResponseDto = {
      strategies: [
        SCORING_STRATEGIES.WORD_BY_WORD,
        SCORING_STRATEGIES.EXACT_MATCH,
        SCORING_STRATEGIES.LEVENSHTEIN,
        SCORING_STRATEGIES.WER,
      ],
      default: SCORING_STRATEGIES.WORD_BY_WORD,
    }
    const getSpy = vi.spyOn(apiClient, 'get').mockResolvedValueOnce(response)

    const result = await practiceService.listStrategies()

    expect(getSpy).toHaveBeenCalledWith('/practice/strategies', {
      signal: undefined,
      cacheTtlMs: 60_000,
    })
    expect(result.defaultStrategy).toBe(SCORING_STRATEGIES.WORD_BY_WORD)
    expect(result.strategies).toHaveLength(4)
  })

  it('starts a session with snake_case payload and maps sentence prompts to camelCase', async () => {
    const dto: StartSessionResponseDto = {
      session_id: 'sess-1',
      lesson_id: 'lesson-1',
      mode: PRACTICE_MODES.CLOZE,
      strategy: SCORING_STRATEGIES.WER,
      started_at: '2026-12-01T10:00:00Z',
      sentences: [
        {
          index: 0,
          start_seconds: 0,
          end_seconds: 4.5,
          cloze_indexes: [1, 4],
        },
      ],
    }
    const postSpy = vi.spyOn(apiClient, 'post').mockResolvedValueOnce(dto)

    const session = await practiceService.startSession({
      lessonId: 'lesson-1',
      mode: PRACTICE_MODES.CLOZE,
      strategy: SCORING_STRATEGIES.WER,
      difficulty: PRACTICE_DIFFICULTIES.HARD,
    })

    expect(postSpy).toHaveBeenCalledWith(
      '/practice/sessions',
      {
        lesson_id: 'lesson-1',
        mode: PRACTICE_MODES.CLOZE,
        strategy: SCORING_STRATEGIES.WER,
        difficulty: PRACTICE_DIFFICULTIES.HARD,
      },
      { signal: undefined },
    )
    expect(session).toEqual(mapStartSessionDto(dto))
    expect(session.sentences[0]).toEqual({
      index: 0,
      startSeconds: 0,
      endSeconds: 4.5,
      clozeIndexes: [1, 4],
    })
  })

  it('submits an attempt and maps score, wordDiff, hintsUsed, and userInput', async () => {
    const dto: SubmitAttemptResponseDto = {
      attempt_id: 'att-1',
      lesson_id: 'lesson-1',
      sentence_index: 2,
      score: 0.75,
      score_percent: 75,
      strategy: SCORING_STRATEGIES.WORD_BY_WORD,
      mode: PRACTICE_MODES.FULL,
      status: ATTEMPT_STATUS.SUBMITTED,
      word_diff: [
        { op: WORD_DIFF_STATUS.CORRECT, expected: 'hello', actual: 'hello', position: 0 },
        { op: WORD_DIFF_STATUS.MISSING, expected: 'world', actual: null, position: 1 },
      ],
      error_summary: { wrong: 0, missing: 1, extra: 0 },
      details: { matched_words: 1 },
      cloze_indexes: [],
      hints_used: 1,
      created_at: '2026-12-01T10:01:00Z',
    }
    const postSpy = vi.spyOn(apiClient, 'post').mockResolvedValueOnce(dto)

    const result = await practiceService.submitAttempt({
      sessionId: 'sess/1',
      sentenceIndex: 2,
      typedText: 'hello',
    })

    expect(postSpy).toHaveBeenCalledWith(
      '/practice/sessions/sess%2F1/attempts',
      { sentence_index: 2, typed_text: 'hello' },
      { signal: undefined },
    )
    expect(result).toEqual(mapSubmitAttemptDto(dto, 'hello'))
    expect(result.sentenceIndex).toBe(2)
    expect(result.scorePercent).toBe(75)
    expect(result.userInput).toBe('hello')
    expect(result.hintsUsed).toBe(1)
  })

  it('skips a sentence and returns a zero-score skipped SentenceScoreResult', async () => {
    const dto: SkipSentenceResponseDto = {
      attempt_id: 'skip-1',
      sentence_index: 1,
      score: 0,
      status: ATTEMPT_STATUS.SKIPPED,
    }
    const postSpy = vi.spyOn(apiClient, 'post').mockResolvedValueOnce(dto)

    const result = await practiceService.skipSentence({
      sessionId: 'sess-1',
      sentenceIndex: 1,
      lessonId: 'lesson-1',
      mode: PRACTICE_MODES.FULL,
      strategy: SCORING_STRATEGIES.WORD_BY_WORD,
    })

    expect(postSpy).toHaveBeenCalledWith(
      '/practice/sessions/sess-1/skip',
      { sentence_index: 1 },
      { signal: undefined },
    )
    expect(result.status).toBe(ATTEMPT_STATUS.SKIPPED)
    expect(result.score).toBe(0)
    expect(result.scorePercent).toBe(0)
    expect(result.sentenceIndex).toBe(1)
    expect(result.errorSummary).toEqual({
      correct: 0,
      wrong: 0,
      missing: 0,
      extra: 0,
    })
  })

  it('maps session and attempt DTOs safely when cloze_indexes and optional metadata are omitted', () => {
    const minimalSession = mapStartSessionDto({
      session_id: 'sess-minimal',
      lesson_id: 'lesson-1',
      mode: PRACTICE_MODES.FULL,
      strategy: SCORING_STRATEGIES.WORD_BY_WORD,
      started_at: '2026-12-02T00:00:00Z',
      sentences: [
        {
          index: 0,
          start_seconds: 0,
          end_seconds: 3.5,
        },
      ],
    })

    expect(minimalSession.sentences[0]?.clozeIndexes).toEqual([])

    const minimalAttempt = mapSubmitAttemptDto(
      {
        attempt_id: 'att-min',
        sentence_index: 0,
        score: 0.8,
        score_percent: 80,
        strategy: 'cer',
        status: ATTEMPT_STATUS.SUBMITTED,
        word_diff: [],
      },
      'hello',
    )

    expect(minimalAttempt.clozeIndexes).toEqual([])
    expect(minimalAttempt.hintsUsed).toBe(0)
    expect(minimalAttempt.strategy).toBe('cer')
    expect(minimalAttempt.userInput).toBe('hello')
  })

  it('fetches an uncached progressive hint via query parameters', async () => {
    const dto: HintResponseDto = {
      level: 2,
      text: 'h**** w****',
      hints_used: 2,
    }
    const getSpy = vi.spyOn(apiClient, 'get').mockResolvedValueOnce(dto)

    const hint = await practiceService.getHint({
      sessionId: 'sess-1',
      sentenceIndex: 0,
      level: 2,
    })

    expect(getSpy).toHaveBeenCalledWith('/practice/sessions/sess-1/hint', {
      query: { sentence_index: 0, level: 2 },
      signal: undefined,
    })
    expect(hint).toEqual({
      level: 2,
      text: 'h**** w****',
      hintsUsed: 2,
    })
  })

  it('finishes a session and maps session summary fields', async () => {
    const dto: SessionResultResponseDto = {
      session_id: 'sess-1',
      lesson_id: 'lesson-1',
      strategy: SCORING_STRATEGIES.WORD_BY_WORD,
      total_score: 0.85,
      total_score_percent: 85,
      finished_at: '2026-12-01T10:05:00Z',
      weakest_sentence_index: 1,
      sentences: [
        {
          sentence_index: 0,
          score: 1,
          status: ATTEMPT_STATUS.SUBMITTED,
          attempts: 1,
          word_diff: [],
        },
        {
          sentence_index: 1,
          score: 0.7,
          status: ATTEMPT_STATUS.SUBMITTED,
          attempts: 2,
          word_diff: [],
        },
      ],
    }
    const postSpy = vi.spyOn(apiClient, 'post').mockResolvedValueOnce(dto)

    const summary = await practiceService.finishSession('sess-1')

    expect(postSpy).toHaveBeenCalledWith(
      '/practice/sessions/sess-1/finish',
      undefined,
      { signal: undefined },
    )
    expect(summary).toEqual(mapSessionResultDto(dto))
    expect(summary.totalScorePercent).toBe(85)
    expect(summary.weakestSentenceIndex).toBe(1)
  })
})
