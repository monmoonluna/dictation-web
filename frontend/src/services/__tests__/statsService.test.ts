import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  apiClient,
  ApiError,
  MOCK_DEMO_CREDENTIALS,
  resetMockHttpClient,
} from '@/patterns/proxy'
import { MockHttpClient } from '@/patterns/proxy/MockHttpClient'
import {
  mapMistakesReportDto,
  mapOverviewStatsDto,
  mapProgressHistoryDto,
  authService,
  practiceService,
  statsService,
} from '@/services'
import { useAuthStore } from '@/store/authStore'
import { useAppConfigStore } from '@/store/appConfigStore'
import {
  MISTAKE_ERROR_TYPES,
  PRACTICE_MODES,
  SCORING_STRATEGIES,
  type MistakeErrorType,
} from '@/types'

function formatUtcDate(date: Date): string {
  const year = date.getUTCFullYear()
  const month = String(date.getUTCMonth() + 1).padStart(2, '0')
  const day = String(date.getUTCDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

describe('statsService & mock /stats/* routes', () => {
  beforeEach(async () => {
    useAppConfigStore.getState().resetConfig()
    useAuthStore.getState().clearSession()
    resetMockHttpClient()
    apiClient.invalidateCache()
    await authService.login(
      MOCK_DEMO_CREDENTIALS.email,
      MOCK_DEMO_CREDENTIALS.password,
    )
  })

  it('requires a bearer token on every mock /stats route, like the backend', async () => {
    const mock = new MockHttpClient({ latencyMs: 0 })
    for (const path of [
      '/stats/me',
      '/stats/overview',
      '/stats/history',
      '/stats/mistakes',
    ]) {
      await expect(mock.get(path)).rejects.toMatchObject({
        status: 401,
        code: 'INVALID_TOKEN',
      })
    }
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('normalizes [0..1] scores into rounded percentages and reads the overview from contract endpoint /stats/me', async () => {
    const mapped = mapOverviewStatsDto({
      total_attempts: 12,
      skipped_count: 1,
      average_score: 0.846,
      best_score: 0.95,
      total_sessions: 4,
      finished_sessions: 3,
      current_streak: 3,
      longest_streak: 5,
    })
    expect(mapped.averageScorePercent).toBe(85)
    expect(mapped.bestScorePercent).toBe(95)

    const clamped = mapOverviewStatsDto({
      total_attempts: -2,
      skipped_count: 0,
      average_score: 1.4,
      best_score: Number.NaN,
      total_sessions: 1,
      finished_sessions: 1,
      current_streak: 1,
      longest_streak: 1,
    })
    expect(clamped.totalAttempts).toBe(0)
    expect(clamped.averageScore).toBe(1)
    expect(clamped.averageScorePercent).toBe(100)
    expect(clamped.bestScore).toBe(0)
    expect(clamped.bestScorePercent).toBe(0)

    const getSpy = vi.spyOn(apiClient, 'get')
    const overview = await statsService.getMe({ forceRefresh: true })
    expect(getSpy).toHaveBeenCalledWith('/stats/me', expect.any(Object))
    expect(getSpy).not.toHaveBeenCalledWith('/stats/overview', expect.anything())
    expect(overview.totalSessions).toBeGreaterThan(0)
    expect(overview.totalAttempts).toBeGreaterThan(0)
    expect(overview.currentStreak).toBeGreaterThan(0)
    expect(overview.longestStreak).toBeGreaterThanOrEqual(overview.currentStreak)
  })

  it('sorts progress points ascending by date regardless of server order', () => {
    const points = mapProgressHistoryDto({
      points: [
        { date: '2026-12-03', average_score: 0.9, attempts: 2 },
        { date: '2026-11-28', average_score: 0.5, attempts: 1 },
        { date: '2026-12-01', average_score: 0.7, attempts: 4 },
      ],
    })
    expect(points.map((point) => point.date)).toEqual([
      '2026-11-28',
      '2026-12-01',
      '2026-12-03',
    ])
  })

  it('maps progress history and mistakes report DTOs cleanly', () => {
    const points = mapProgressHistoryDto({
      points: [
        { date: '2026-12-01', average_score: 0.724, attempts: 3 },
        { date: '2026-12-02', average_score: -0.2, attempts: 1 },
      ],
    })
    expect(points).toEqual([
      {
        date: '2026-12-01',
        averageScore: 0.724,
        averageScorePercent: 72,
        attempts: 3,
      },
      {
        date: '2026-12-02',
        averageScore: 0,
        averageScorePercent: 0,
        attempts: 1,
      },
    ])

    const report = mapMistakesReportDto({
      mistakes: [{ word: 'schedule', count: 4, top_error_type: 'wrong' }],
      error_breakdown: { wrong: 4, missing: 2, extra: 1 },
    })
    expect(report).toEqual({
      mistakes: [{ word: 'schedule', count: 4, topErrorType: 'wrong' }],
      errorBreakdown: { wrong: 4, missing: 2, extra: 1 },
    })
  })

  it('returns deterministic 7-day UTC baseline history ending today and filters by date range and lessonId', async () => {
    const todayUtc = formatUtcDate(new Date())
    const history = await statsService.getHistory({ forceRefresh: true })

    expect(history).toHaveLength(7)
    expect(history[history.length - 1]?.date).toBe(todayUtc)
    for (let idx = 1; idx < history.length; idx += 1) {
      expect(history[idx]!.date > history[idx - 1]!.date).toBe(true)
    }

    const fromDate = history[4]!.date
    const toDate = history[6]!.date
    const ranged = await statsService.getHistory({
      from: fromDate,
      to: toDate,
      forceRefresh: true,
    })
    expect(ranged).toHaveLength(3)
    expect(ranged[0]?.date).toBe(fromDate)
    expect(ranged[ranged.length - 1]?.date).toBe(toDate)

    const byLesson = await statsService.getHistory({
      lessonId: 'daily-coffee-talk',
      forceRefresh: true,
    })
    expect(byLesson.length).toBeGreaterThan(0)
    expect(byLesson.length).toBeLessThanOrEqual(history.length)
  })

  it('rejects inverted date range (from > to), malformed dates, and invalid mistakes filters with 422 INVALID_STATS_FILTER', async () => {
    await expect(
      statsService.getHistory({
        from: '2026-12-10',
        to: '2026-12-01',
        forceRefresh: true,
      }),
    ).rejects.toMatchObject({
      status: 422,
      code: 'INVALID_STATS_FILTER',
    } satisfies Partial<ApiError>)

    await expect(
      statsService.getHistory({
        from: '2026-02-30',
        forceRefresh: true,
      }),
    ).rejects.toMatchObject({
      status: 422,
      code: 'INVALID_STATS_FILTER',
    })

    await expect(
      statsService.getMistakes({ limit: 0, forceRefresh: true }),
    ).rejects.toMatchObject({ status: 422, code: 'INVALID_STATS_FILTER' })

    await expect(
      statsService.getMistakes({ limit: 101, forceRefresh: true }),
    ).rejects.toMatchObject({ status: 422, code: 'INVALID_STATS_FILTER' })

    await expect(
      statsService.getMistakes({ limit: 2.5, forceRefresh: true }),
    ).rejects.toMatchObject({ status: 422, code: 'INVALID_STATS_FILTER' })

    await expect(
      statsService.getMistakes({
        errorType: 'correct' as unknown as MistakeErrorType,
        forceRefresh: true,
      }),
    ).rejects.toMatchObject({ status: 422, code: 'INVALID_STATS_FILTER' })

    await expect(
      statsService.getMistakes({
        errorType: 'unknown' as unknown as MistakeErrorType,
        forceRefresh: true,
      }),
    ).rejects.toMatchObject({ status: 422, code: 'INVALID_STATS_FILTER' })

    const allMistakes = await statsService.getMistakes({ forceRefresh: true })
    expect(allMistakes.mistakes.length).toBeGreaterThan(0)
    expect(allMistakes.errorBreakdown.wrong).toBeGreaterThan(0)
    expect(allMistakes.errorBreakdown.missing).toBeGreaterThan(0)
    expect(allMistakes.errorBreakdown.extra).toBeGreaterThan(0)

    const wrongOnly = await statsService.getMistakes({
      errorType: MISTAKE_ERROR_TYPES.WRONG,
      limit: 3,
      forceRefresh: true,
    })
    expect(wrongOnly.mistakes.length).toBeLessThanOrEqual(3)
    expect(wrongOnly.mistakes.every((m) => m.topErrorType === 'wrong')).toBe(
      true,
    )

    const extraOnly = await statsService.getMistakes({
      errorType: MISTAKE_ERROR_TYPES.EXTRA,
      forceRefresh: true,
    })
    expect(extraOnly.mistakes.length).toBeGreaterThan(0)
    expect(extraOnly.mistakes.every((m) => m.topErrorType === 'extra')).toBe(
      true,
    )
  })

  it('invalidates cached /stats after practiceService mutations so new attempts, skips, and finished sessions appear immediately', async () => {
    const beforeOverview = await statsService.getMe()
    const beforeHistory = await statsService.getHistory()
    const beforeMistakes = await statsService.getMistakes()
    const todayBefore = beforeHistory[beforeHistory.length - 1]!

    const session = await practiceService.startSession({
      lessonId: 'daily-coffee-talk',
      mode: PRACTICE_MODES.FULL,
      strategy: SCORING_STRATEGIES.WORD_BY_WORD,
    })
    await practiceService.submitAttempt({
      sessionId: session.sessionId,
      sentenceIndex: 0,
      typedText: 'completely wrong extra words here',
    })

    const afterSubmit = await statsService.getMe()
    expect(afterSubmit.totalAttempts).toBe(beforeOverview.totalAttempts + 1)

    await practiceService.skipSentence({
      sessionId: session.sessionId,
      sentenceIndex: 1,
      lessonId: 'daily-coffee-talk',
      mode: PRACTICE_MODES.FULL,
      strategy: SCORING_STRATEGIES.WORD_BY_WORD,
    })

    const afterSkip = await statsService.getMe()
    expect(afterSkip.skippedCount).toBe(beforeOverview.skippedCount + 1)
    expect(afterSkip.totalAttempts).toBe(beforeOverview.totalAttempts + 1)

    await practiceService.finishSession(session.sessionId)

    const afterFinish = await statsService.getMe()
    expect(afterFinish.totalAttempts).toBe(beforeOverview.totalAttempts + 1)
    expect(afterFinish.finishedSessions).toBe(
      beforeOverview.finishedSessions + 1,
    )

    const afterHistory = await statsService.getHistory()
    const todayAfter = afterHistory[afterHistory.length - 1]!
    expect(todayAfter.attempts).toBe(todayBefore.attempts + 1)

    const afterMistakes = await statsService.getMistakes()
    const beforeTotalErrors =
      beforeMistakes.errorBreakdown.wrong +
      beforeMistakes.errorBreakdown.missing +
      beforeMistakes.errorBreakdown.extra
    const afterTotalErrors =
      afterMistakes.errorBreakdown.wrong +
      afterMistakes.errorBreakdown.missing +
      afterMistakes.errorBreakdown.extra
    expect(afterTotalErrors).toBeGreaterThan(beforeTotalErrors)

    resetMockHttpClient()
    apiClient.invalidateCache()
    const resetOverview = await statsService.getMe({ forceRefresh: true })
    expect(resetOverview).toEqual(beforeOverview)
  })
})
