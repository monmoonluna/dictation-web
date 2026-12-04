import { ArrowRight, CheckCircle2, RotateCcw } from 'lucide-react'
import { Badge } from '@/components/common/Badge'
import { Button } from '@/components/common/Button'
import type { PlayerUiPermissions } from '@/patterns/state'
import {
  ATTEMPT_STATUS,
  WORD_DIFF_STATUS,
  type SentenceScoreResult,
  type WordDiffItem,
} from '@/types'

export interface WordDiffViewerProps {
  result: SentenceScoreResult
  referenceText: string
  isLastSentence: boolean
  permissions: PlayerUiPermissions
  isFinishing: boolean
  isSessionSyncing?: boolean
  onRetrySentence: () => void
  onNextSentence: () => void
}

function getScoreTone(scorePercent: number): 'moss' | 'ochre' | 'brick' {
  if (scorePercent >= 85) {
    return 'moss'
  }
  if (scorePercent >= 50) {
    return 'ochre'
  }
  return 'brick'
}

function formatStrategyLabel(strategy: string): string {
  return strategy.replaceAll('_', ' ')
}

function renderDiffToken(item: WordDiffItem, idx: number) {
  const key = `${item.position}-${item.op}-${idx}`

  if (item.op === WORD_DIFF_STATUS.CORRECT) {
    return (
      <span
        key={key}
        data-diff-op={item.op}
        className="inline-flex items-center rounded-sm border border-moss/40 bg-moss/12 px-2 py-0.5 font-mono text-sm font-medium text-moss"
      >
        {item.expected ?? item.actual}
      </span>
    )
  }

  if (item.op === WORD_DIFF_STATUS.WRONG) {
    return (
      <span
        key={key}
        data-diff-op={item.op}
        className="inline-flex items-center gap-1 rounded-sm border border-brick/40 bg-brick/10 px-2 py-0.5 font-mono text-sm"
      >
        <del className="text-brick decoration-brick/80">{item.actual}</del>
        <span aria-hidden="true" className="text-ink-muted">
          &rarr;
        </span>
        <ins className="font-semibold text-ink no-underline">
          {item.expected}
        </ins>
      </span>
    )
  }

  if (item.op === WORD_DIFF_STATUS.MISSING) {
    return (
      <span
        key={key}
        data-diff-op={item.op}
        className="inline-flex items-center rounded-sm border border-dashed border-ochre/70 bg-ochre/16 px-2 py-0.5 font-mono text-sm font-medium text-ink"
      >
        <span className="mr-1 text-[10px] uppercase tracking-wider text-ink-muted">
          missing
        </span>
        {item.expected}
      </span>
    )
  }

  return (
    <span
      key={key}
      data-diff-op={item.op}
      className="inline-flex items-center rounded-sm border border-ginger/45 bg-ginger/12 px-2 py-0.5 font-mono text-sm text-ginger-deep"
    >
      <del>+{item.actual}</del>
    </span>
  )
}

export function WordDiffViewer({
  result,
  referenceText,
  isLastSentence,
  permissions,
  isFinishing,
  isSessionSyncing = false,
  onRetrySentence,
  onNextSentence,
}: WordDiffViewerProps) {
  const isSkipped = result.status === ATTEMPT_STATUS.SKIPPED

  return (
    <div
      data-testid="practice-diff-section"
      aria-live="polite"
      className="mx-auto w-full max-w-2xl space-y-4 border-t border-line/60 pt-5 text-center"
    >
      <div className="flex flex-wrap items-center justify-center gap-2">
        <h2 className="font-display text-xl font-bold uppercase tracking-wide text-ink">
          {isSkipped ? 'Sentence Skipped' : 'Accuracy Review'}
        </h2>
        <Badge tone={getScoreTone(result.scorePercent)}>
          {result.scorePercent}%
        </Badge>
        <Badge tone="neutral">{formatStrategyLabel(result.strategy)}</Badge>
        {isSkipped ? <Badge tone="ochre">Skipped</Badge> : null}
      </div>

      {result.wordDiff.length > 0 ? (
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center justify-center gap-2 py-1">
            {result.wordDiff.map((item, idx) => renderDiffToken(item, idx))}
          </div>

          <div className="flex flex-wrap items-center justify-center gap-3 font-mono text-[11px] text-ink-muted">
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-moss" />
              Correct
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-brick" />
              Wrong
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-ochre" />
              Missing
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-ginger" />
              Extra
            </span>
          </div>
        </div>
      ) : null}

      {referenceText ? (
        <div className="mx-auto max-w-xl space-y-1 text-sm">
          <p className="font-mono text-[10px] font-bold uppercase tracking-wider text-ink-muted">
            Reference Transcript
          </p>
          <p className="font-medium text-ink">{referenceText}</p>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center justify-center gap-3 pt-1">
        <Button
          variant="outline"
          size="sm"
          disabled={!permissions.canRetrySentence || isSessionSyncing}
          onClick={onRetrySentence}
        >
          <RotateCcw className="h-4 w-4" aria-hidden="true" />
          <span>Retry Sentence</span>
        </Button>

        <Button
          variant="primary"
          size="md"
          disabled={
            !permissions.canNextSentence || isFinishing || isSessionSyncing
          }
          isLoading={isFinishing}
          onClick={onNextSentence}
        >
          {isLastSentence ? (
            <>
              <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
              <span>Finish Lesson</span>
            </>
          ) : (
            <>
              <span>Next Sentence</span>
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </>
          )}
        </Button>
      </div>
    </div>
  )
}
