import { useId } from 'react'
import { Card } from '@/components/common/Card'
import { EmptyState } from '@/components/common/EmptyState'
import type { ProgressPoint } from '@/types'
import { cn } from '@/utils/cn'

export type DashboardRangePreset = '7d' | '30d' | 'all'

/** Inclusive UTC `YYYY-MM-DD` bounds of the plotted range; omitted bounds fall back to the data. */
export interface ChartDateDomain {
  from?: string
  to?: string
}

export interface AccuracyTrendChartProps {
  points: readonly ProgressPoint[]
  /** Positions points by date so days without practice show as gaps. */
  dateDomain?: ChartDateDomain
  selectedRange: DashboardRangePreset
  onRangeChange: (next: DashboardRangePreset) => void
  isUpdating?: boolean
}

const RANGE_OPTIONS: ReadonlyArray<{
  value: DashboardRangePreset
  label: string
}> = [
  { value: '7d', label: '7D' },
  { value: '30d', label: '30D' },
  { value: 'all', label: 'All' },
]

const VIEWBOX_WIDTH = 640
const VIEWBOX_HEIGHT = 260
const PLOT_LEFT = 48
const PLOT_RIGHT = 616
const PLOT_TOP = 24
const PLOT_BOTTOM = 212
const PLOT_WIDTH = PLOT_RIGHT - PLOT_LEFT
const PLOT_HEIGHT = PLOT_BOTTOM - PLOT_TOP
const GRID_PERCENTS = [0, 50, 100] as const

const UTC_MONTHS = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
] as const

function clampPercent(value: number): number {
  if (!Number.isFinite(value)) {
    return 0
  }
  return Math.max(0, Math.min(100, value))
}

const MS_PER_DAY = 86_400_000
/** Minimum horizontal distance (viewBox units) between two x-axis labels. */
const MIN_LABEL_GAP = 48

function toUtcDayNumber(isoDate: string | undefined): number | null {
  if (!isoDate) {
    return null
  }
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate.trim())
  if (!match) {
    return null
  }
  return (
    Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])) /
    MS_PER_DAY
  )
}

function getIndexX(index: number, total: number): number {
  if (total <= 1) {
    return PLOT_LEFT + PLOT_WIDTH / 2
  }
  return PLOT_LEFT + (index / (total - 1)) * PLOT_WIDTH
}

/**
 * X positions proportional to each point's UTC day inside the domain.
 * Falls back to even spacing if any date cannot be parsed.
 */
function getPointXs(
  points: readonly ProgressPoint[],
  domain: ChartDateDomain | undefined,
): number[] {
  const days = points.map((point) => toUtcDayNumber(point.date))
  if (days.some((day) => day === null)) {
    return points.map((_, index) => getIndexX(index, points.length))
  }
  const knownDays = days as number[]
  const start = toUtcDayNumber(domain?.from) ?? Math.min(...knownDays)
  const end = toUtcDayNumber(domain?.to) ?? Math.max(...knownDays)
  if (end <= start) {
    return points.map(() => PLOT_LEFT + PLOT_WIDTH / 2)
  }
  return knownDays.map((day) => {
    const ratio = Math.max(0, Math.min(1, (day - start) / (end - start)))
    return PLOT_LEFT + ratio * PLOT_WIDTH
  })
}

function getPointY(percent: number): number {
  const clamped = clampPercent(percent)
  return PLOT_BOTTOM - (clamped / 100) * PLOT_HEIGHT
}

function formatShortUtcDate(isoDate: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate.trim())
  if (!match) {
    return isoDate
  }
  const monthIdx = Number(match[2]) - 1
  const day = Number(match[3])
  const monthName = UTC_MONTHS[monthIdx]
  if (!monthName || !Number.isFinite(day)) {
    return isoDate
  }
  return `${monthName} ${day}`
}

function selectLabelIndices(count: number): Set<number> {
  const indices = new Set<number>()
  if (count <= 0) {
    return indices
  }
  if (count <= 7) {
    for (let idx = 0; idx < count; idx += 1) {
      indices.add(idx)
    }
    return indices
  }
  const maxLabels = 6
  for (let step = 0; step < maxLabels; step += 1) {
    const idx = Math.round((step * (count - 1)) / (maxLabels - 1))
    indices.add(idx)
  }
  return indices
}

export function AccuracyTrendChart({
  points,
  dateDomain,
  selectedRange,
  onRangeChange,
  isUpdating = false,
}: AccuracyTrendChartProps) {
  const gradientId = useId()
  const pointXs = getPointXs(points, dateDomain)
  const coordinates = points.map((point, index) => ({
    point,
    cx: pointXs[index]!,
    cy: getPointY(point.averageScorePercent),
  }))

  // Date-based spacing can put neighbouring days close together; scan from the
  // newest candidate backwards so the right edge stays labelled and older
  // neighbours thin out when closer than `MIN_LABEL_GAP`.
  const labelIndices = new Set<number>()
  let nextLabelX = Number.POSITIVE_INFINITY
  for (const index of [...selectLabelIndices(points.length)].sort(
    (a, b) => b - a,
  )) {
    const cx = coordinates[index]!.cx
    if (nextLabelX - cx >= MIN_LABEL_GAP) {
      labelIndices.add(index)
      nextLabelX = cx
    }
  }
  const polylinePoints = coordinates
    .map(({ cx, cy }) => `${cx.toFixed(2)},${cy.toFixed(2)}`)
    .join(' ')

  const areaPath =
    coordinates.length >= 2
      ? [
          `M ${coordinates[0]!.cx.toFixed(2)} ${PLOT_BOTTOM.toFixed(2)}`,
          ...coordinates.map(
            ({ cx, cy }) => `L ${cx.toFixed(2)} ${cy.toFixed(2)}`,
          ),
          `L ${coordinates[coordinates.length - 1]!.cx.toFixed(2)} ${PLOT_BOTTOM.toFixed(2)}`,
          'Z',
        ].join(' ')
      : null

  const rangeControls = (
    <div
      role="group"
      aria-label="Date range preset"
      className="inline-flex items-center rounded-sm border border-ink/25 bg-paper p-0.5"
    >
      {RANGE_OPTIONS.map((option) => {
        const isActive = selectedRange === option.value
        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={isActive}
            onClick={() => onRangeChange(option.value)}
            className={cn(
              'rounded-[2px] px-2.5 py-1 font-mono text-[11px] font-bold uppercase tracking-wider transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ginger focus-visible:ring-offset-1 focus-visible:ring-offset-paper',
              isActive
                ? 'bg-ink text-paper-soft'
                : 'text-ink-muted hover:bg-paper-warm/70 hover:text-ink',
            )}
          >
            {option.label}
          </button>
        )
      })}
    </div>
  )

  return (
    <Card
      title="Accuracy Trend"
      commentTag="// DAILY ACCURACY"
      description="Daily average dictation accuracy across your practice sessions."
      cornerPin="spark"
      actions={rangeControls}
    >
      {points.length === 0 ? (
        <EmptyState
          title="No trend data for this range"
          description="Complete a dictation session or select a wider range preset to see your daily accuracy curve."
          className="py-8"
        />
      ) : (
        <div className={cn('space-y-3', isUpdating && 'opacity-70 transition-opacity')}>
          <div className="overflow-hidden rounded-sm border border-ink/15 bg-paper/55 px-2 py-3 sm:px-3">
            <svg
              role="img"
              aria-label="Daily accuracy trend"
              viewBox={`0 0 ${VIEWBOX_WIDTH} ${VIEWBOX_HEIGHT}`}
              className="h-60 w-full select-none sm:h-64"
            >
              <defs>
                <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
                  <stop
                    offset="0%"
                    stopColor="var(--color-ginger)"
                    stopOpacity="0.26"
                  />
                  <stop
                    offset="100%"
                    stopColor="var(--color-ginger)"
                    stopOpacity="0.02"
                  />
                </linearGradient>
              </defs>

              {GRID_PERCENTS.map((percent) => {
                const y = getPointY(percent)
                return (
                  <g key={percent}>
                    <line
                      x1={PLOT_LEFT}
                      x2={PLOT_RIGHT}
                      y1={y}
                      y2={y}
                      stroke="var(--color-line)"
                      strokeOpacity={percent === 0 ? '0.65' : '0.45'}
                      strokeWidth={percent === 0 ? '1.25' : '1'}
                      strokeDasharray={percent === 0 ? undefined : '4 4'}
                    />
                    <text
                      x={PLOT_LEFT - 10}
                      y={y + 4}
                      textAnchor="end"
                      fill="var(--color-ink-muted)"
                      fontSize="11"
                      fontFamily="var(--font-mono)"
                    >
                      {percent}%
                    </text>
                  </g>
                )
              })}

              {areaPath ? (
                <path d={areaPath} fill={`url(#${gradientId})`} />
              ) : null}

              {coordinates.length >= 2 ? (
                <polyline
                  points={polylinePoints}
                  fill="none"
                  stroke="var(--color-ginger)"
                  strokeWidth="2.75"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              ) : null}

              {coordinates.map(({ point, cx, cy }, index) => {
                const attemptLabel =
                  point.attempts === 1 ? '1 attempt' : `${point.attempts} attempts`
                const showLabel = labelIndices.has(index)
                return (
                  <g key={point.date}>
                    <circle
                      cx={cx}
                      cy={cy}
                      r={coordinates.length === 1 ? 6 : 4.5}
                      fill="var(--color-paper-soft)"
                      stroke="var(--color-ginger)"
                      strokeWidth="2.5"
                    >
                      <title>
                        {`${point.date}: ${point.averageScorePercent}% accuracy (${attemptLabel})`}
                      </title>
                    </circle>

                    {coordinates.length === 1 ? (
                      <text
                        x={cx}
                        y={cy < PLOT_TOP + 22 ? cy + 22 : cy - 12}
                        textAnchor="middle"
                        fill="var(--color-ink)"
                        fontSize="12"
                        fontWeight="700"
                        fontFamily="var(--font-mono)"
                      >
                        {point.averageScorePercent}%
                      </text>
                    ) : null}

                    {showLabel ? (
                      <text
                        x={cx}
                        y={PLOT_BOTTOM + 24}
                        textAnchor="middle"
                        fill="var(--color-ink-muted)"
                        fontSize="11"
                        fontFamily="var(--font-mono)"
                      >
                        {formatShortUtcDate(point.date)}
                      </text>
                    ) : null}
                  </g>
                )
              })}
            </svg>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] uppercase tracking-wider text-ink-muted">
            <span>
              {points.length} active {points.length === 1 ? 'day' : 'days'} (UTC)
            </span>
            <span>
              Latest ({points[points.length - 1]!.date}):{' '}
              <strong className="text-ink">
                {points[points.length - 1]!.averageScorePercent}%
              </strong>
            </span>
          </div>
        </div>
      )}
    </Card>
  )
}
