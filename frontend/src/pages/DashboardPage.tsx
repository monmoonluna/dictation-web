import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Activity,
  Flame,
  RefreshCw,
  Target,
  TrendingUp,
} from 'lucide-react'
import { Button } from '@/components/common/Button'
import { ButtonLink } from '@/components/common/ButtonLink'
import { Card } from '@/components/common/Card'
import { EmptyState } from '@/components/common/EmptyState'
import { LoadingState } from '@/components/common/LoadingState'
import {
  AccuracyTrendChart,
  type DashboardRangePreset,
} from '@/features/analytics/AccuracyTrendChart'
import { MistakesTable } from '@/features/analytics/MistakesTable'
import { RecentActivityList } from '@/features/analytics/RecentActivityList'
import { ApiError, apiClient } from '@/patterns/proxy'
import { ROUTES } from '@/routes/paths'
import { statsService } from '@/services'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { TOAST_VARIANTS, useToastStore } from '@/store/toastStore'
import type {
  MistakeErrorType,
  MistakesReport,
  ProgressPoint,
  StatsOverview,
} from '@/types'
import { cn } from '@/utils/cn'

const DEFAULT_MISTAKES_LIMIT = 20

const RANGE_LABELS: Record<DashboardRangePreset, string> = {
  '7d': '7-day',
  '30d': '30-day',
  all: 'all-time',
}

interface SliceFetchState<T> {
  key: string
  scopeKey: string
  data: T | null
  error: unknown
}

function formatUtcDate(date: Date): string {
  const year = date.getUTCFullYear()
  const month = String(date.getUTCMonth() + 1).padStart(2, '0')
  const day = String(date.getUTCDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function resolveHistoryDateRange(
  preset: DashboardRangePreset,
  now: Date = new Date(),
): { from?: string; to?: string } {
  if (preset === 'all') {
    return {}
  }
  const days = preset === '7d' ? 7 : 30
  const toDate = new Date(
    Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()),
  )
  const fromDate = new Date(toDate.getTime())
  fromDate.setUTCDate(fromDate.getUTCDate() - (days - 1))
  return {
    from: formatUtcDate(fromDate),
    to: formatUtcDate(toDate),
  }
}

function getDashboardErrorCopy(error: unknown): {
  title: string
  description: string
} {
  if (error instanceof ApiError) {
    switch (error.code) {
      case 'INVALID_TOKEN':
      case 'SESSION_EXPIRED':
      case 'HTTP_401':
        return {
          title: 'Sign in required',
          description:
            'Your session has expired. Please sign in again to view your personal statistics.',
        }
      case 'FORBIDDEN':
      case 'HTTP_403':
        return {
          title: 'Access unavailable',
          description:
            'You do not have permission to view these practice statistics.',
        }
      case 'INVALID_STATS_FILTER':
        return {
          title: 'Invalid filter range',
          description:
            'The selected statistics filter could not be applied. Reset the filter or retry.',
        }
      case 'REQUEST_TIMEOUT':
      case 'NETWORK_ERROR':
        return {
          title: 'Could not reach the server',
          description:
            'Check your network connection and retry loading your progress statistics.',
        }
      default:
        return {
          title: 'Unable to load statistics',
          description:
            'Something went wrong while fetching your progress dashboard. Please try again.',
        }
    }
  }

  return {
    title: 'Unable to load statistics',
    description:
      'Something went wrong while fetching your progress dashboard. Please try again.',
  }
}

function formatDayCount(days: number): string {
  return `${days} ${days === 1 ? 'day' : 'days'}`
}

export function DashboardPage() {
  const apiMode = useAppConfigStore((state) => state.apiMode)
  const authScope = useAuthStore((state) =>
    state.isAuthenticated ? (state.user?.id ?? 'authed') : 'guest',
  )
  // Every /stats/* route requires a bearer token.
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated)

  const [rangePreset, setRangePreset] = useState<DashboardRangePreset>('30d')
  const [errorTypeFilter, setErrorTypeFilter] = useState<
    MistakeErrorType | 'all'
  >('all')
  const [reloadCount, setReloadCount] = useState(0)
  // Range whose points are currently on screen, so a failed range switch can
  // fall back to it instead of showing old points under the new pill.
  const loadedHistoryRef = useRef<{
    scopeKey: string
    range: DashboardRangePreset
  } | null>(null)
  // Same idea for the Tricky Vocabulary error-type pill.
  const loadedMistakesRef = useRef<{
    scopeKey: string
    filter: MistakeErrorType | 'all'
  } | null>(null)
  // Range of the points on screen, used as the chart's date axis.
  const [displayedHistoryRange, setDisplayedHistoryRange] =
    useState<DashboardRangePreset>('30d')

  const [overviewState, setOverviewState] = useState<
    SliceFetchState<StatsOverview>
  >({
    key: '',
    scopeKey: '',
    data: null,
    error: null,
  })
  const [historyState, setHistoryState] = useState<
    SliceFetchState<ProgressPoint[]>
  >({
    key: '',
    scopeKey: '',
    data: null,
    error: null,
  })
  const [mistakesState, setMistakesState] = useState<
    SliceFetchState<MistakesReport>
  >({
    key: '',
    scopeKey: '',
    data: null,
    error: null,
  })

  const scopeKey = `${apiMode}:${authScope}`
  const overviewRequestKey = `${scopeKey}:${reloadCount}`
  const historyRequestKey = `${scopeKey}:${rangePreset}:${reloadCount}`
  const mistakesRequestKey = `${scopeKey}:${errorTypeFilter}:${reloadCount}`

  const handleForcedReload = useCallback(() => {
    // Invalidate /stats cache once before concurrent slice fetches start so
    // ApiClientProxy.cacheGeneration is bumped once and all 3 fresh responses
    // cleanly re-populate the cache.
    apiClient.invalidateCache('/stats')
    setReloadCount((prev) => prev + 1)
  }, [])

  useEffect(() => {
    if (!isAuthenticated) {
      return
    }
    let cancelled = false
    const controller = new AbortController()

    statsService
      .getMe({
        signal: controller.signal,
      })
      .then((data) => {
        if (!cancelled) {
          setOverviewState({
            key: overviewRequestKey,
            scopeKey,
            data,
            error: null,
          })
        }
      })
      .catch((error: unknown) => {
        if (cancelled || (error instanceof ApiError && error.isAborted)) {
          return
        }
        setOverviewState((prev) => ({
          key: overviewRequestKey,
          scopeKey,
          data: prev.scopeKey === scopeKey ? prev.data : null,
          error,
        }))
      })

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [overviewRequestKey, scopeKey, isAuthenticated])

  useEffect(() => {
    if (!isAuthenticated) {
      return
    }
    let cancelled = false
    const controller = new AbortController()
    const { from, to } = resolveHistoryDateRange(rangePreset)

    statsService
      .getHistory({
        from,
        to,
        signal: controller.signal,
      })
      .then((data) => {
        if (!cancelled) {
          loadedHistoryRef.current = { scopeKey, range: rangePreset }
          setDisplayedHistoryRange(rangePreset)
          setHistoryState({
            key: historyRequestKey,
            scopeKey,
            data,
            error: null,
          })
        }
      })
      .catch((error: unknown) => {
        if (cancelled || (error instanceof ApiError && error.isAborted)) {
          return
        }
        const loaded = loadedHistoryRef.current
        if (
          loaded &&
          loaded.scopeKey === scopeKey &&
          loaded.range !== rangePreset
        ) {
          useToastStore.getState().pushToast({
            title: `Could not load ${RANGE_LABELS[rangePreset]} history`,
            description: `Still showing the ${RANGE_LABELS[loaded.range]} range. Try again in a moment.`,
            variant: TOAST_VARIANTS.ERROR,
          })
          setRangePreset(loaded.range)
          return
        }
        setHistoryState((prev) => ({
          key: historyRequestKey,
          scopeKey,
          data: prev.scopeKey === scopeKey ? prev.data : null,
          error,
        }))
      })

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [historyRequestKey, scopeKey, rangePreset, isAuthenticated])

  useEffect(() => {
    if (!isAuthenticated) {
      return
    }
    let cancelled = false
    const controller = new AbortController()

    statsService
      .getMistakes({
        limit: DEFAULT_MISTAKES_LIMIT,
        errorType: errorTypeFilter === 'all' ? undefined : errorTypeFilter,
        signal: controller.signal,
      })
      .then((data) => {
        if (!cancelled) {
          loadedMistakesRef.current = { scopeKey, filter: errorTypeFilter }
          setMistakesState({
            key: mistakesRequestKey,
            scopeKey,
            data,
            error: null,
          })
        }
      })
      .catch((error: unknown) => {
        if (cancelled || (error instanceof ApiError && error.isAborted)) {
          return
        }
        const loaded = loadedMistakesRef.current
        if (
          loaded &&
          loaded.scopeKey === scopeKey &&
          loaded.filter !== errorTypeFilter
        ) {
          useToastStore.getState().pushToast({
            title: `Could not load ${errorTypeFilter} mistakes`,
            description: `Still showing ${loaded.filter === 'all' ? 'all' : loaded.filter} mistakes. Try again in a moment.`,
            variant: TOAST_VARIANTS.ERROR,
          })
          setErrorTypeFilter(loaded.filter)
          return
        }
        setMistakesState((prev) => ({
          key: mistakesRequestKey,
          scopeKey,
          data: prev.scopeKey === scopeKey ? prev.data : null,
          error,
        }))
      })

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [mistakesRequestKey, scopeKey, errorTypeFilter, isAuthenticated])

  const hasOverview =
    overviewState.scopeKey === scopeKey && overviewState.data !== null
  const hasHistory =
    historyState.scopeKey === scopeKey && historyState.data !== null
  const hasMistakes =
    mistakesState.scopeKey === scopeKey && mistakesState.data !== null
  const isInitialLoaded = hasOverview && hasHistory && hasMistakes

  const isOverviewPending = overviewState.key !== overviewRequestKey
  const isHistoryPending = historyState.key !== historyRequestKey
  const isMistakesPending = mistakesState.key !== mistakesRequestKey
  const isAnyPending =
    isAuthenticated &&
    (isOverviewPending || isHistoryPending || isMistakesPending)

  const activeError =
    (overviewState.key === overviewRequestKey ? overviewState.error : null) ??
    (historyState.key === historyRequestKey ? historyState.error : null) ??
    (mistakesState.key === mistakesRequestKey ? mistakesState.error : null)

  const overview = hasOverview ? overviewState.data : null
  const historyPoints = hasHistory ? historyState.data : null
  const mistakesReport = hasMistakes ? mistakesState.data : null

  const isZeroHistory =
    overview !== null &&
    historyPoints !== null &&
    overview.totalAttempts === 0 &&
    overview.totalSessions === 0 &&
    historyPoints.length === 0

  const errorCopy = activeError ? getDashboardErrorCopy(activeError) : null

  return (
    <div className="space-y-5">
      <div className="flex shrink-0 flex-wrap items-end justify-between gap-4 border-b border-line pb-4">
        <div>
          <p className="font-mono text-[11px] font-bold uppercase tracking-[0.18em] text-ginger">
            // PERSONAL ANALYTICS
          </p>
          <h1 className="font-display text-4xl font-bold uppercase tracking-wide text-ink sm:text-5xl">
            Progress &amp; Statistics
          </h1>
          <p className="mt-1 text-sm text-ink-muted">
            Track your listening accuracy over time, daily practice streak, and
            tricky vocabulary.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <Button
            variant="secondary"
            size="sm"
            onClick={handleForcedReload}
            disabled={isAnyPending}
          >
            <RefreshCw
              className={cn('h-3.5 w-3.5', isAnyPending && 'animate-spin')}
              aria-hidden="true"
            />
            Refresh
          </Button>
          <ButtonLink to={ROUTES.LESSONS} size="sm" withPaw>
            Practice Now
          </ButtonLink>
        </div>
      </div>

      {!isAuthenticated ? (
        <Card title="Learning Overview">
          <EmptyState
            title="Sign in to see your progress"
            description="Your accuracy trend, streak and tricky words are kept per account."
            action={
              <ButtonLink to={ROUTES.LOGIN} variant="primary">
                Sign in
              </ButtonLink>
            }
          />
        </Card>
      ) : !isInitialLoaded && errorCopy ? (
        <Card title="Learning Overview">
          <EmptyState
            title={errorCopy.title}
            description={errorCopy.description}
            action={
              <Button variant="primary" onClick={handleForcedReload}>
                Retry
              </Button>
            }
          />
        </Card>
      ) : !isInitialLoaded ? (
        <Card>
          <LoadingState label="Loading your progress statistics..." />
        </Card>
      ) : isZeroHistory ? (
        <Card title="Learning Overview">
          <EmptyState
            title="No practice history yet"
            description="Your completed lessons, accuracy trends, and frequently missed words will appear here once you finish a session."
            action={
              <ButtonLink to={ROUTES.LESSONS} withPaw>
                Browse Library
              </ButtonLink>
            }
          />
        </Card>
      ) : (
        <>
          {errorCopy ? (
            <div
              role="alert"
              className="flex flex-wrap items-center justify-between gap-3 rounded-sm border border-brick/40 bg-brick/10 px-4 py-3 text-sm text-ink"
            >
              <div>
                <p className="font-mono text-xs font-bold uppercase tracking-wider text-brick">
                  {errorCopy.title}
                </p>
                <p className="text-xs text-ink-muted">{errorCopy.description}</p>
              </div>
              <Button
                variant="secondary"
                size="sm"
                onClick={handleForcedReload}
              >
                Retry
              </Button>
            </div>
          ) : null}

          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Card variant="note" className="p-4">
              <div className="flex items-start justify-between gap-2">
                <p className="font-mono text-[11px] font-bold uppercase tracking-[0.14em] text-ink-muted">
                  Total Sessions
                </p>
                <Activity
                  className="h-4 w-4 shrink-0 text-ginger"
                  aria-hidden="true"
                />
              </div>
              <p
                data-testid="kpi-total-sessions"
                className="mt-2 font-display text-4xl font-bold tracking-wide text-ink tabular-nums"
              >
                {overview!.totalSessions}
              </p>
              <p className="mt-1 font-mono text-[11px] uppercase tracking-wider text-ink-muted">
                {overview!.finishedSessions} finished / {overview!.totalSessions}{' '}
                total
              </p>
            </Card>

            <Card variant="note" className="p-4">
              <div className="flex items-start justify-between gap-2">
                <p className="font-mono text-[11px] font-bold uppercase tracking-[0.14em] text-ink-muted">
                  Average Accuracy
                </p>
                <Target
                  className="h-4 w-4 shrink-0 text-moss"
                  aria-hidden="true"
                />
              </div>
              <p
                data-testid="kpi-average-accuracy"
                className="mt-2 font-display text-4xl font-bold tracking-wide text-ink tabular-nums"
              >
                {overview!.averageScorePercent}%
              </p>
              <p className="mt-1 font-mono text-[11px] uppercase tracking-wider text-ink-muted">
                Best score {overview!.bestScorePercent}%
              </p>
            </Card>

            <Card variant="note" className="p-4">
              <div className="flex items-start justify-between gap-2">
                <p className="font-mono text-[11px] font-bold uppercase tracking-[0.14em] text-ink-muted">
                  Current Streak
                </p>
                <Flame
                  className="h-4 w-4 shrink-0 text-ginger"
                  aria-hidden="true"
                />
              </div>
              <p
                data-testid="kpi-current-streak"
                className="mt-2 font-display text-4xl font-bold tracking-wide text-ink tabular-nums"
              >
                {formatDayCount(overview!.currentStreak)}
              </p>
              <p className="mt-1 font-mono text-[11px] uppercase tracking-wider text-ink-muted">
                Longest {formatDayCount(overview!.longestStreak)}
              </p>
            </Card>

            <Card variant="note" className="p-4">
              <div className="flex items-start justify-between gap-2">
                <p className="font-mono text-[11px] font-bold uppercase tracking-[0.14em] text-ink-muted">
                  Total Attempts
                </p>
                <TrendingUp
                  className="h-4 w-4 shrink-0 text-ochre"
                  aria-hidden="true"
                />
              </div>
              <p
                data-testid="kpi-total-attempts"
                className="mt-2 font-display text-4xl font-bold tracking-wide text-ink tabular-nums"
              >
                {overview!.totalAttempts}
              </p>
              <p className="mt-1 font-mono text-[11px] uppercase tracking-wider text-ink-muted">
                {overview!.skippedCount} skipped
              </p>
            </Card>
          </div>

          <AccuracyTrendChart
            points={historyPoints!}
            dateDomain={resolveHistoryDateRange(displayedHistoryRange)}
            selectedRange={rangePreset}
            onRangeChange={setRangePreset}
            isUpdating={isHistoryPending}
          />

          <div className="grid gap-5 lg:grid-cols-12">
            <div className="lg:col-span-7">
              <MistakesTable
                report={mistakesReport!}
                selectedErrorType={errorTypeFilter}
                onErrorTypeChange={setErrorTypeFilter}
                isUpdating={isMistakesPending}
              />
            </div>
            <div className="lg:col-span-5">
              <RecentActivityList points={historyPoints!} />
            </div>
          </div>
        </>
      )}
    </div>
  )
}
