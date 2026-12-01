import { useState } from 'react'
import { ChevronDown, ChevronUp, Cpu } from 'lucide-react'
import { Badge } from '@/components/common/Badge'
import { Card } from '@/components/common/Card'
import {
  PLAYER_STATES,
  type PlayerSnapshot,
  type PlayerStateName,
  type PlayerUiPermissions,
} from '@/patterns/state'
import { cn } from '@/utils/cn'

export interface StateInspectorBadgeProps {
  snapshot: PlayerSnapshot
  defaultExpanded?: boolean
}

const ORDERED_STATES: ReadonlyArray<{
  name: PlayerStateName
  shortLabel: string
}> = [
  { name: PLAYER_STATES.IDLE, shortLabel: 'Idle' },
  { name: PLAYER_STATES.PLAYING_SENTENCE, shortLabel: 'Playing' },
  { name: PLAYER_STATES.WAITING_INPUT, shortLabel: 'Waiting' },
  { name: PLAYER_STATES.REVIEWING, shortLabel: 'Reviewing' },
  { name: PLAYER_STATES.FINISHED, shortLabel: 'Finished' },
]

const PERMISSION_KEYS: ReadonlyArray<keyof PlayerUiPermissions> = [
  'canPlay',
  'canPause',
  'canReplay',
  'canTypeInput',
  'canSubmit',
  'canUseHint',
  'canSkip',
  'canPrevSentence',
  'canNextSentence',
  'canRetrySentence',
  'canRestartLesson',
  'showFeedbackDiff',
  'showLessonSummary',
]

export function StateInspectorBadge({
  snapshot,
  defaultExpanded = true,
}: StateInspectorBadgeProps) {
  const [expanded, setExpanded] = useState(defaultExpanded)

  return (
    <Card
      variant="note"
      commentTag="Pattern #14 · State"
      title="State Inspector"
      actions={
        <button
          type="button"
          aria-expanded={expanded}
          onClick={() => setExpanded((prev) => !prev)}
          className="inline-flex items-center gap-1 rounded-full border border-ink/25 bg-paper px-2.5 py-1 font-mono text-[11px] font-bold uppercase tracking-wider text-ink hover:bg-paper-warm"
        >
          <span>{expanded ? 'Hide' : 'Matrix'}</span>
          {expanded ? (
            <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
          ) : (
            <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
          )}
        </button>
      }
    >
      <div className="space-y-3">
        {/* Active concrete state class */}
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-sm border border-ink/20 bg-paper px-3 py-2">
          <div className="flex items-center gap-2">
            <Cpu className="h-4 w-4 text-ginger" aria-hidden="true" />
            <span className="font-mono text-xs font-bold text-ink">
              {snapshot.stateClassName}
            </span>
          </div>
          <Badge tone="ink">{snapshot.stateName}</Badge>
        </div>

        {/* 5-state rail */}
        <ol
          aria-label="Player state lifecycle"
          className="grid grid-cols-5 gap-1"
        >
          {ORDERED_STATES.map((entry) => {
            const isActive = snapshot.stateName === entry.name
            return (
              <li
                key={entry.name}
                data-testid={`state-rail-${entry.name}`}
                aria-current={isActive ? 'step' : undefined}
                className={cn(
                  'rounded-sm border px-1 py-1 text-center font-mono text-[10px] font-bold uppercase tracking-tight transition-colors',
                  isActive
                    ? 'border-ginger bg-ginger text-paper-soft'
                    : 'border-ink/15 bg-paper/70 text-ink-muted',
                )}
              >
                {entry.shortLabel}
              </li>
            )
          })}
        </ol>

        {/* Live PlayerUiPermissions matrix */}
        {expanded ? (
          <div className="space-y-1.5 border-t border-line pt-3">
            <p className="font-mono text-[10px] font-bold uppercase tracking-wider text-ink-muted">
              PlayerUiPermissions
            </p>
            <dl className="grid grid-cols-1 gap-1 sm:grid-cols-2 lg:grid-cols-1">
              {PERMISSION_KEYS.map((key) => {
                const enabled = snapshot.permissions[key]
                return (
                  <div
                    key={key}
                    className="flex items-center justify-between rounded-sm border border-ink/10 bg-paper/60 px-2 py-1 font-mono text-[11px]"
                  >
                    <dt className="text-ink">{key}</dt>
                    <dd data-testid={`perm-${key}`}>
                      <Badge tone={enabled ? 'moss' : 'neutral'}>
                        {enabled ? 'true' : 'false'}
                      </Badge>
                    </dd>
                  </div>
                )
              })}
            </dl>
          </div>
        ) : null}
      </div>
    </Card>
  )
}
