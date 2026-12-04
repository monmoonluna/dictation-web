import { Award, RotateCcw, Sparkles } from 'lucide-react'
import { Badge } from '@/components/common/Badge'
import { Button } from '@/components/common/Button'
import { ButtonLink } from '@/components/common/ButtonLink'
import type { PlayerUiPermissions, PracticeSentence } from '@/patterns/state'
import { ROUTES } from '@/routes/paths'
import {
  ATTEMPT_STATUS,
  type PracticeSentenceSummary,
  type PracticeSessionSummary,
  type SentenceScoreResult,
} from '@/types'

export interface LessonSummaryPanelProps {
  lessonTitle: string
  summary: PracticeSessionSummary | null
  resultsByIndex: Record<number, SentenceScoreResult>
  sentences?: readonly PracticeSentence[]
  totalSentences: number
  permissions: PlayerUiPermissions
  isFinishing: boolean
  onRestartLesson: () => void
}

function buildRows(
  summary: PracticeSessionSummary | null,
  resultsByIndex: Record<number, SentenceScoreResult>,
  sentences: readonly PracticeSentence[] | undefined,
  totalSentences: number,
): PracticeSentenceSummary[] {
  if (summary && summary.sentences.length > 0) {
    return summary.sentences
  }
  if (sentences && sentences.length > 0) {
    return sentences.map((sentence) => {
      const result = resultsByIndex[sentence.index]
      return {
        sentenceIndex: sentence.index,
        score: result?.score ?? 0,
        status: result?.status ?? null,
        attempts: result ? 1 : 0,
        wordDiff: result?.wordDiff ?? [],
      }
    })
  }
  return Array.from({ length: totalSentences }, (_, idx) => {
    const result = resultsByIndex[idx]
    return {
      sentenceIndex: idx,
      score: result?.score ?? 0,
      status: result?.status ?? null,
      attempts: result ? 1 : 0,
      wordDiff: result?.wordDiff ?? [],
    }
  })
}

export function LessonSummaryPanel({
  lessonTitle,
  summary,
  resultsByIndex,
  sentences,
  totalSentences,
  permissions,
  isFinishing,
  onRestartLesson,
}: LessonSummaryPanelProps) {
  const rows = buildRows(summary, resultsByIndex, sentences, totalSentences)

  const totalScorePercent =
    summary?.totalScorePercent ??
    (rows.length === 0
      ? 0
      : Math.round(
          (rows.reduce((acc, row) => acc + row.score, 0) / rows.length) * 100,
        ))

  const completedCount = rows.filter(
    (row) => row.status === ATTEMPT_STATUS.SUBMITTED,
  ).length
  const skippedCount = rows.filter(
    (row) => row.status === ATTEMPT_STATUS.SKIPPED,
  ).length

  let weakestSentenceIndex: number | null =
    summary?.weakestSentenceIndex ?? null
  if (weakestSentenceIndex === null && rows.length > 0) {
    let minScore = Number.POSITIVE_INFINITY
    for (const row of rows) {
      if (row.attempts > 0 && row.score < minScore) {
        minScore = row.score
        weakestSentenceIndex = row.sentenceIndex
      }
    }
  }

  const weakestDisplayNumber =
    weakestSentenceIndex === null
      ? null
      : (() => {
          const pos = rows.findIndex(
            (row) => row.sentenceIndex === weakestSentenceIndex,
          )
          return pos >= 0 ? pos + 1 : weakestSentenceIndex + 1
        })()

  const scoreTone =
    totalScorePercent >= 85
      ? 'moss'
      : totalScorePercent >= 50
        ? 'ochre'
        : 'brick'

  return (
    <div
      data-testid="practice-summary-section"
      className="mx-auto w-full max-w-2xl space-y-5 border-t border-line/60 pt-5 text-center"
    >
      <div className="space-y-2">
        <p className="font-mono text-[11px] font-bold uppercase tracking-[0.14em] text-ginger">
          Lesson Complete
        </p>
        <div className="flex flex-wrap items-center justify-center gap-2.5">
          <h2 className="font-display text-2xl font-bold uppercase tracking-wide text-ink">
            {lessonTitle}
          </h2>
          <Badge tone={scoreTone}>
            <Award className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
            {totalScorePercent}%
          </Badge>
        </div>
      </div>

      {isFinishing ? (
        <p className="font-mono text-xs text-ink-muted">
          Finalizing session summary...
        </p>
      ) : null}

      {/* Centered metrics */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="rounded-sm border border-ink/20 bg-paper/75 p-3.5 text-center">
          <p className="font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted">
            Overall Score
          </p>
          <p
            data-testid="summary-overall-score"
            className="mt-1 font-display text-3xl font-bold text-ink"
          >
            {totalScorePercent}%
          </p>
        </div>

        <div className="rounded-sm border border-ink/20 bg-paper/75 p-3.5 text-center">
          <p className="font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted">
            Completed
          </p>
          <p
            data-testid="summary-completed-count"
            className="mt-1 font-display text-3xl font-bold text-moss"
          >
            {completedCount}
          </p>
        </div>

        <div className="rounded-sm border border-ink/20 bg-paper/75 p-3.5 text-center">
          <p className="font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted">
            Skipped
          </p>
          <p
            data-testid="summary-skipped-count"
            className="mt-1 font-display text-3xl font-bold text-ochre"
          >
            {skippedCount}
          </p>
        </div>
      </div>

      {/* Weakest sentence callout */}
      {weakestDisplayNumber !== null ? (
        <div className="inline-flex items-center justify-center gap-2 rounded-sm border border-ginger/40 bg-ginger/10 px-4 py-2.5 text-sm text-ink">
          <Sparkles
            className="h-4 w-4 shrink-0 text-ginger-deep"
            aria-hidden="true"
          />
          <span>
            Focus next on{' '}
            <strong className="font-mono">
              Sentence #{weakestDisplayNumber}
            </strong>{' '}
            to boost your overall accuracy.
          </span>
        </div>
      ) : null}

      {/* Per-sentence breakdown */}
      {rows.length > 0 ? (
        <div className="mx-auto max-w-xl space-y-2">
          <p className="font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted">
            Sentence Breakdown
          </p>
          <ul className="divide-y divide-line rounded-sm border border-ink/20 bg-paper/70 text-left">
            {rows.map((row, rowPos) => {
              const percent = Math.round(row.score * 100)
              const statusLabel =
                row.status === ATTEMPT_STATUS.SUBMITTED
                  ? 'Submitted'
                  : row.status === ATTEMPT_STATUS.SKIPPED
                    ? 'Skipped'
                    : 'Unattempted'
              const statusTone =
                row.status === ATTEMPT_STATUS.SUBMITTED
                  ? 'moss'
                  : row.status === ATTEMPT_STATUS.SKIPPED
                    ? 'ochre'
                    : 'neutral'

              return (
                <li
                  key={row.sentenceIndex}
                  className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 text-sm"
                >
                  <span className="font-mono text-xs font-bold text-ink">
                    Sentence #{rowPos + 1}
                  </span>
                  <div className="flex items-center gap-2">
                    <Badge tone={statusTone}>{statusLabel}</Badge>
                    <span className="w-11 text-right font-mono text-xs font-bold text-ink">
                      {percent}%
                    </span>
                  </div>
                </li>
              )
            })}
          </ul>
        </div>
      ) : null}

      {/* Centered actions */}
      <div className="flex flex-wrap items-center justify-center gap-3 pt-1">
        <ButtonLink to={ROUTES.LESSONS} variant="outline">
          Back to Library
        </ButtonLink>

        <ButtonLink to={ROUTES.DASHBOARD} variant="outline">
          View Progress Journal
        </ButtonLink>

        <Button
          variant="primary"
          disabled={!permissions.canRestartLesson}
          onClick={onRestartLesson}
        >
          <RotateCcw className="h-4 w-4" aria-hidden="true" />
          <span>Restart Lesson</span>
        </Button>
      </div>
    </div>
  )
}
