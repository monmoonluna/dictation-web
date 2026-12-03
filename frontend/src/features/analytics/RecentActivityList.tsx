import { Badge } from '@/components/common/Badge'
import { ButtonLink } from '@/components/common/ButtonLink'
import { Card } from '@/components/common/Card'
import { ROUTES } from '@/routes/paths'
import type { ProgressPoint } from '@/types'
import { cn } from '@/utils/cn'

export interface RecentActivityListProps {
  points: readonly ProgressPoint[]
}

const MAX_RECENT_DAYS = 10

function getScoreTone(scorePercent: number): 'moss' | 'ochre' | 'brick' {
  if (scorePercent >= 85) {
    return 'moss'
  }
  if (scorePercent >= 65) {
    return 'ochre'
  }
  return 'brick'
}

function getBarColorClass(scorePercent: number): string {
  if (scorePercent >= 85) {
    return 'bg-moss'
  }
  if (scorePercent >= 65) {
    return 'bg-ochre'
  }
  return 'bg-brick'
}

export function RecentActivityList({ points }: RecentActivityListProps) {
  const recentPoints = [...points]
    .sort((a, b) => b.date.localeCompare(a.date))
    .slice(0, MAX_RECENT_DAYS)

  return (
    <Card
      title="Recent Activity"
      commentTag="// PRACTICE LOG"
      description="Daily dictation totals in reverse chronological order (UTC)."
      actions={
        <ButtonLink to={ROUTES.LESSONS} variant="secondary" size="sm">
          Practice Lesson
        </ButtonLink>
      }
    >
      <div data-testid="recent-activity-list" className="space-y-3">
        {recentPoints.length === 0 ? (
          <div className="rounded-sm border border-dashed border-ink/25 bg-paper/55 px-4 py-8 text-center">
            <p className="font-mono text-xs uppercase tracking-wider text-ink-muted">
              No daily sessions recorded in this date range.
            </p>
            <div className="mt-4">
              <ButtonLink to={ROUTES.LESSONS} variant="secondary" size="sm">
                Browse Library
              </ButtonLink>
            </div>
          </div>
        ) : (
          <ul className="divide-y divide-ink/15 rounded-sm border border-ink/15 bg-paper/45">
            {recentPoints.map((point) => {
              const clampedPercent = Math.max(
                0,
                Math.min(100, point.averageScorePercent),
              )
              return (
                <li
                  key={point.date}
                  className="flex flex-col gap-2 px-3.5 py-3 sm:flex-row sm:items-center sm:justify-between sm:gap-4"
                >
                  <div className="min-w-0">
                    <p className="font-mono text-xs font-bold tracking-wider text-ink">
                      {point.date}{' '}
                      <span className="font-normal text-ink-muted">UTC</span>
                    </p>
                    <p className="mt-0.5 text-xs text-ink-muted">
                      {point.attempts}{' '}
                      {point.attempts === 1 ? 'attempt' : 'attempts'}
                    </p>
                  </div>

                  <div className="flex items-center gap-3 sm:w-48">
                    <div
                      aria-hidden="true"
                      className="h-2 flex-1 overflow-hidden rounded-full bg-paper-warm"
                    >
                      <div
                        className={cn(
                          'h-full rounded-full transition-all duration-300',
                          getBarColorClass(clampedPercent),
                        )}
                        style={{ width: `${clampedPercent}%` }}
                      />
                    </div>
                    <Badge
                      tone={getScoreTone(clampedPercent)}
                      className="min-w-[3.25rem] justify-center tabular-nums"
                    >
                      {clampedPercent}%
                    </Badge>
                  </div>
                </li>
              )
            })}
          </ul>
        )}
      </div>
    </Card>
  )
}
