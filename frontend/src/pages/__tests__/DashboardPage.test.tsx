import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DashboardPage } from '@/pages/DashboardPage'
import { ApiError, apiClient, resetMockHttpClient } from '@/patterns/proxy'
import { statsService } from '@/services'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { useToastStore } from '@/store/toastStore'

function renderDashboard() {
  return render(
    <MemoryRouter>
      <DashboardPage />
    </MemoryRouter>,
  )
}

describe('DashboardPage (M6)', () => {
  beforeEach(() => {
    useAppConfigStore.getState().resetConfig()
    useAuthStore.getState().clearSession()
    useToastStore.getState().clearToasts()
    resetMockHttpClient()
    apiClient.invalidateCache()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('renders KPI cards, SVG accuracy trend chart, mistakes table, and recent activity', async () => {
    const { container } = renderDashboard()
    expect(await screen.findByTestId('kpi-total-sessions')).toBeInTheDocument()
    expect(screen.getByTestId('kpi-average-accuracy')).toHaveTextContent(/%$/)
    expect(screen.getByTestId('kpi-current-streak')).toHaveTextContent(/day/i)
    expect(screen.getByTestId('kpi-total-attempts')).toBeInTheDocument()
    expect(
      screen.getByRole('img', { name: /daily accuracy trend/i }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('table', { name: /frequently missed words/i }),
    ).toBeInTheDocument()
    expect(screen.getByTestId('recent-activity-list')).toBeInTheDocument()
    expect(container.querySelectorAll('a button')).toHaveLength(0)
  })

  it('filters mistakes by error type pill and renders single-point SVG without NaN', async () => {
    const user = userEvent.setup()
    const mistakesSpy = vi.spyOn(statsService, 'getMistakes')
    vi.spyOn(statsService, 'getHistory').mockResolvedValue([
      {
        date: '2026-12-03',
        averageScore: 0.88,
        averageScorePercent: 88,
        attempts: 4,
      },
    ])

    renderDashboard()
    const svg = await screen.findByRole('img', {
      name: /daily accuracy trend/i,
    })
    const dot = svg.querySelector('circle')
    expect(dot).not.toBeNull()
    expect(dot?.getAttribute('cx')).not.toContain('NaN')
    expect(dot?.getAttribute('cy')).not.toContain('NaN')

    await user.click(screen.getByRole('button', { name: /^missing/i }))
    expect(mistakesSpy).toHaveBeenLastCalledWith(
      expect.objectContaining({ errorType: 'missing' }),
    )
  })

  it('shows EmptyState with Browse Library CTA when user has zero attempts and zero sessions', async () => {
    vi.spyOn(statsService, 'getMe').mockResolvedValue({
      totalAttempts: 0,
      skippedCount: 0,
      averageScore: 0,
      averageScorePercent: 0,
      bestScore: 0,
      bestScorePercent: 0,
      totalSessions: 0,
      finishedSessions: 0,
      currentStreak: 0,
      longestStreak: 0,
    })
    vi.spyOn(statsService, 'getHistory').mockResolvedValue([])
    vi.spyOn(statsService, 'getMistakes').mockResolvedValue({
      mistakes: [],
      errorBreakdown: { wrong: 0, missing: 0, extra: 0 },
    })

    renderDashboard()
    expect(
      await screen.findByText(/no practice history yet/i),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: /browse library/i }),
    ).toHaveAttribute('href', '/lessons')
  })

  it('calls statsService.getHistory with valid from <= to bounds when switching 7D / 30D / All presets', async () => {
    const user = userEvent.setup()
    const historySpy = vi.spyOn(statsService, 'getHistory')

    renderDashboard()
    await screen.findByTestId('kpi-total-sessions')

    const btn7d = screen.getByRole('button', { name: /^7D$/i })
    const btn30d = screen.getByRole('button', { name: /^30D$/i })
    const btnAll = screen.getByRole('button', { name: /^All$/i })

    await user.click(btn7d)
    expect(btn7d).toHaveAttribute('aria-pressed', 'true')
    const call7d = historySpy.mock.calls.at(-1)?.[0]
    expect(call7d?.from).toMatch(/^\d{4}-\d{2}-\d{2}$/)
    expect(call7d?.to).toMatch(/^\d{4}-\d{2}-\d{2}$/)
    expect(call7d!.from! <= call7d!.to!).toBe(true)

    await user.click(btn30d)
    expect(btn30d).toHaveAttribute('aria-pressed', 'true')
    const call30d = historySpy.mock.calls.at(-1)?.[0]
    expect(call30d?.from).toMatch(/^\d{4}-\d{2}-\d{2}$/)
    expect(call30d?.to).toMatch(/^\d{4}-\d{2}-\d{2}$/)
    expect(call30d!.from! <= call30d!.to!).toBe(true)
    expect(call30d!.from! < call7d!.from!).toBe(true)

    await user.click(btnAll)
    expect(btnAll).toHaveAttribute('aria-pressed', 'true')
    const callAll = historySpy.mock.calls.at(-1)?.[0]
    expect(callAll?.from).toBeUndefined()
    expect(callAll?.to).toBeUndefined()
  })

  it('falls back to the loaded range with a toast when switching range fails, instead of showing stale points under the new pill', async () => {
    const user = userEvent.setup()
    renderDashboard()
    await screen.findByTestId('kpi-total-sessions')

    const btn7d = screen.getByRole('button', { name: /^7D$/i })
    const btn30d = screen.getByRole('button', { name: /^30D$/i })
    expect(btn30d).toHaveAttribute('aria-pressed', 'true')

    const historySpy = vi
      .spyOn(statsService, 'getHistory')
      .mockRejectedValueOnce(
        new ApiError({ status: 503, code: 'HTTP_503', message: 'Timeout' }),
      )
    await user.click(btn7d)

    expect(await screen.findByTestId('kpi-total-sessions')).toBeInTheDocument()
    await vi.waitFor(() => {
      expect(btn30d).toHaveAttribute('aria-pressed', 'true')
    })
    expect(btn7d).toHaveAttribute('aria-pressed', 'false')
    expect(useToastStore.getState().toasts).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ title: 'Could not load 7-day history' }),
      ]),
    )

    // Clicking the pill again retries the range.
    await user.click(btn7d)
    await vi.waitFor(() => {
      expect(btn7d).toHaveAttribute('aria-pressed', 'true')
    })
    expect(historySpy.mock.calls.length).toBeGreaterThanOrEqual(3)
  })

  it('shows error state with Retry button on API failure and recovers on retry', async () => {
    const user = userEvent.setup()
    const overviewSpy = vi
      .spyOn(statsService, 'getMe')
      .mockRejectedValueOnce(
        new ApiError({
          status: 503,
          code: 'HTTP_503',
          message: 'Temporary outage',
        }),
      )

    renderDashboard()
    const retryButton = await screen.findByRole('button', { name: /retry/i })
    expect(retryButton).toBeInTheDocument()

    await user.click(retryButton)
    expect(await screen.findByTestId('kpi-total-sessions')).toBeInTheDocument()
    expect(overviewSpy).toHaveBeenCalledTimes(2)
  })

  it('invalidates /stats cache once and refetches all slices when clicking Refresh', async () => {
    const user = userEvent.setup()
    const invalidateSpy = vi.spyOn(apiClient, 'invalidateCache')
    const overviewSpy = vi.spyOn(statsService, 'getMe')
    const historySpy = vi.spyOn(statsService, 'getHistory')
    const mistakesSpy = vi.spyOn(statsService, 'getMistakes')

    renderDashboard()
    await screen.findByTestId('kpi-total-sessions')

    invalidateSpy.mockClear()
    await user.click(screen.getByRole('button', { name: /refresh/i }))

    expect(invalidateSpy).toHaveBeenCalledTimes(1)
    expect(invalidateSpy).toHaveBeenCalledWith('/stats')
    expect(overviewSpy).toHaveBeenCalledTimes(2)
    expect(historySpy).toHaveBeenCalledTimes(2)
    expect(mistakesSpy).toHaveBeenCalledTimes(2)
  })

  it('renders EmptyState inside AccuracyTrendChart when history is empty for non-zero overview', async () => {
    vi.spyOn(statsService, 'getHistory').mockResolvedValue([])

    renderDashboard()
    expect(await screen.findByTestId('kpi-total-sessions')).toBeInTheDocument()
    expect(
      screen.getByText(/no trend data for this range/i),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('img', { name: /daily accuracy trend/i }),
    ).not.toBeInTheDocument()
  })
})
