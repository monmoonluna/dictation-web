import { Badge } from '@/components/common/Badge'
import { Card } from '@/components/common/Card'
import {
  MISTAKE_ERROR_TYPES,
  type MistakeErrorType,
  type MistakesReport,
} from '@/types'
import { cn } from '@/utils/cn'

export interface MistakesTableProps {
  report: MistakesReport
  selectedErrorType: MistakeErrorType | 'all'
  onErrorTypeChange: (next: MistakeErrorType | 'all') => void
  isUpdating?: boolean
}

const ERROR_TYPE_META: Record<
  MistakeErrorType,
  { label: string; tone: 'brick' | 'ochre' | 'ginger' }
> = {
  [MISTAKE_ERROR_TYPES.WRONG]: { label: 'Wrong', tone: 'brick' },
  [MISTAKE_ERROR_TYPES.MISSING]: { label: 'Missing', tone: 'ochre' },
  [MISTAKE_ERROR_TYPES.EXTRA]: { label: 'Extra', tone: 'ginger' },
}

export function MistakesTable({
  report,
  selectedErrorType,
  onErrorTypeChange,
  isUpdating = false,
}: MistakesTableProps) {
  const totalErrors =
    report.errorBreakdown[MISTAKE_ERROR_TYPES.WRONG] +
    report.errorBreakdown[MISTAKE_ERROR_TYPES.MISSING] +
    report.errorBreakdown[MISTAKE_ERROR_TYPES.EXTRA]

  const filterPills: ReadonlyArray<{
    value: MistakeErrorType | 'all'
    label: string
    count: number
  }> = [
    { value: 'all', label: 'All', count: totalErrors },
    {
      value: MISTAKE_ERROR_TYPES.WRONG,
      label: 'Wrong',
      count: report.errorBreakdown[MISTAKE_ERROR_TYPES.WRONG],
    },
    {
      value: MISTAKE_ERROR_TYPES.MISSING,
      label: 'Missing',
      count: report.errorBreakdown[MISTAKE_ERROR_TYPES.MISSING],
    },
    {
      value: MISTAKE_ERROR_TYPES.EXTRA,
      label: 'Extra',
      count: report.errorBreakdown[MISTAKE_ERROR_TYPES.EXTRA],
    },
  ]

  return (
    <Card
      title="Tricky Vocabulary"
      commentTag="// FREQUENT MISTAKES"
      description="Words most often missed, substituted, or inserted during dictation."
      cornerPin="paw"
    >
      <div className="space-y-4">
        <div
          role="group"
          aria-label="Filter mistakes by error type"
          className="flex flex-wrap items-center gap-2"
        >
          {filterPills.map((pill) => {
            const isActive = selectedErrorType === pill.value
            return (
              <button
                key={pill.value}
                type="button"
                aria-pressed={isActive}
                onClick={() => onErrorTypeChange(pill.value)}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-full border px-3 py-1 font-mono text-[11px] font-bold uppercase tracking-wider transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ginger focus-visible:ring-offset-1 focus-visible:ring-offset-paper-soft',
                  isActive
                    ? 'border-ink bg-ink text-paper-soft'
                    : 'border-ink/25 bg-paper/75 text-ink-muted hover:border-ink/50 hover:text-ink',
                )}
              >
                <span>{pill.label}</span>
                <span
                  className={cn(
                    'rounded-full px-1.5 py-0.2 text-[10px] tabular-nums',
                    isActive
                      ? 'bg-paper-soft/20 text-paper-soft'
                      : 'bg-paper-warm/80 text-ink',
                  )}
                >
                  {pill.count}
                </span>
              </button>
            )
          })}
        </div>

        <div className={cn(isUpdating && 'opacity-70 transition-opacity')}>
          {report.mistakes.length === 0 ? (
            <div className="rounded-sm border border-dashed border-ink/25 bg-paper/55 px-4 py-8 text-center">
              <p className="font-mono text-xs uppercase tracking-wider text-ink-muted">
                No missed words recorded for this error filter yet.
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto rounded-sm border border-ink/15 bg-paper/45">
              <table
                aria-label="Frequently missed words"
                className="w-full border-collapse text-left text-sm"
              >
                <thead>
                  <tr className="border-b border-ink/18 bg-paper-warm/50 font-mono text-[11px] uppercase tracking-wider text-ink-muted">
                    <th scope="col" className="px-3.5 py-2.5 font-bold">
                      Word
                    </th>
                    <th
                      scope="col"
                      className="px-3.5 py-2.5 text-right font-bold"
                    >
                      Miss Count
                    </th>
                    <th
                      scope="col"
                      className="px-3.5 py-2.5 text-right font-bold"
                    >
                      Top Error Type
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ink/12">
                  {report.mistakes.map((item) => {
                    const meta = ERROR_TYPE_META[item.topErrorType]
                    return (
                      <tr
                        key={`${item.word}-${item.topErrorType}`}
                        className="transition-colors hover:bg-paper-soft/75"
                      >
                        <td className="px-3.5 py-2.5 font-mono text-sm font-bold text-ink">
                          {item.word}
                        </td>
                        <td className="px-3.5 py-2.5 text-right font-mono text-xs font-bold tabular-nums text-ink-muted">
                          {item.count}
                        </td>
                        <td className="px-3.5 py-2.5 text-right">
                          <Badge tone={meta.tone}>{meta.label}</Badge>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </Card>
  )
}
