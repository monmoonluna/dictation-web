import { Fragment, useMemo, useState } from 'react'
import { Lightbulb, Send, SkipForward } from 'lucide-react'
import { Badge } from '@/components/common/Badge'
import { Button } from '@/components/common/Button'
import { Card } from '@/components/common/Card'
import type { PlayerUiPermissions, PracticeSentence } from '@/patterns/state'
import {
  PRACTICE_MODES,
  type PracticeHint,
  type PracticeMode,
} from '@/types'
import { cn } from '@/utils/cn'
import { buildClozeSlots, reconstructClozeText } from './clozeUtils'

export interface DictationInputBoxProps {
  mode: PracticeMode
  sentence: PracticeSentence | null
  value: string
  hints: PracticeHint[]
  permissions: PlayerUiPermissions
  isSubmitting: boolean
  isLoadingHint: boolean
  onInputChange: (value: string) => void
  onSubmit: () => void
  onSkip: () => void
  onRequestHint: () => void
}

interface ClozeDraftState {
  sentenceKey: string
  values: Record<number, string>
}

export function DictationInputBox({
  mode,
  sentence,
  value,
  hints,
  permissions,
  isSubmitting,
  isLoadingHint,
  onInputChange,
  onSubmit,
  onSkip,
  onRequestHint,
}: DictationInputBoxProps) {
  const sentenceKey = sentence
    ? `${sentence.index}:${sentence.text}:${sentence.clozeIndexes.join(',')}`
    : ''

  const [clozeDraft, setClozeDraft] = useState<ClozeDraftState>({
    sentenceKey: '',
    values: {},
  })

  const clozeSlots = useMemo(() => {
    if (!sentence || mode !== PRACTICE_MODES.CLOZE) {
      return []
    }
    return buildClozeSlots(sentence.text, sentence.clozeIndexes)
  }, [sentence, mode])

  const hasClozeBlanks =
    mode === PRACTICE_MODES.CLOZE && clozeSlots.some((slot) => slot.isBlank)

  const activeBlankValues = useMemo(() => {
    if (clozeDraft.sentenceKey !== sentenceKey || value === '') {
      return {}
    }
    return clozeDraft.values
  }, [clozeDraft, sentenceKey, value])

  const handleClozeBlankChange = (tokenIndex: number, nextValue: string) => {
    const nextValues: Record<number, string> = {
      ...activeBlankValues,
      [tokenIndex]: nextValue,
    }
    setClozeDraft({
      sentenceKey,
      values: nextValues,
    })

    const hasAnyFilledBlank = clozeSlots.some(
      (slot) => slot.isBlank && (nextValues[slot.tokenIndex] ?? '').trim().length > 0,
    )
    onInputChange(
      hasAnyFilledBlank ? reconstructClozeText(clozeSlots, nextValues) : '',
    )
  }

  return (
    <Card
      commentTag={
        hasClozeBlanks ? 'Cloze Fill-in-the-Blank' : 'Full Dictation'
      }
      title="Your Transcript"
      actions={
        <Badge tone={permissions.canTypeInput ? 'moss' : 'neutral'}>
          {permissions.canTypeInput ? 'Ready for input' : 'Input locked'}
        </Badge>
      }
    >
      <div className="space-y-4">
        {hasClozeBlanks ? (
          <div
            aria-label="Cloze dictation blanks"
            className="flex flex-wrap items-baseline gap-x-1.5 gap-y-2.5 rounded-sm border border-ink/25 bg-paper/80 p-4 text-base leading-relaxed text-ink"
          >
            {clozeSlots.map((slot, slotIdx) => {
              if (!slot.isBlank) {
                return (
                  <span key={`${slot.tokenIndex}-${slotIdx}`}>
                    {slot.leadingPunctuation}
                    {slot.coreWord}
                    {slot.trailingPunctuation}
                  </span>
                )
              }

              const inputWidthCh = Math.max(6, slot.coreWord.length + 2)
              const blankVal = activeBlankValues[slot.tokenIndex] ?? ''

              return (
                <Fragment key={`blank-${slot.tokenIndex}`}>
                  <span className="inline-flex items-baseline">
                    {slot.leadingPunctuation ? (
                      <span>{slot.leadingPunctuation}</span>
                    ) : null}
                    <input
                      type="text"
                      value={blankVal}
                      disabled={!permissions.canTypeInput}
                      aria-label={`Blank word ${slot.tokenIndex + 1}`}
                      onChange={(event) =>
                        handleClozeBlankChange(
                          slot.tokenIndex,
                          event.target.value,
                        )
                      }
                      style={{ width: `${inputWidthCh}ch` }}
                      className={cn(
                        'mx-0.5 border-b-2 border-ginger bg-paper-soft px-1.5 py-0.5 text-center font-mono text-sm text-ink outline-none transition-colors focus:border-ink focus:bg-paper-soft',
                        !permissions.canTypeInput &&
                          'cursor-not-allowed border-ink/20 bg-paper-warm/70 text-ink-muted',
                      )}
                    />
                    {slot.trailingPunctuation ? (
                      <span>{slot.trailingPunctuation}</span>
                    ) : null}
                  </span>
                </Fragment>
              )
            })}
          </div>
        ) : (
          <div>
            <label htmlFor="dictation-transcript-input" className="sr-only">
              Dictation input
            </label>
            <textarea
              id="dictation-transcript-input"
              aria-label="Dictation input"
              rows={3}
              value={value}
              disabled={!permissions.canTypeInput}
              onChange={(event) => onInputChange(event.target.value)}
              placeholder="Listen carefully and type what you hear... (Ctrl+Space to play/pause, Ctrl+Enter to submit)"
              className={cn(
                'w-full resize-none rounded-sm border border-ink/30 bg-paper-soft px-4 py-3 text-base leading-relaxed text-ink placeholder:text-ink-muted/70 focus:border-ginger focus:outline-none',
                !permissions.canTypeInput &&
                  'cursor-not-allowed border-ink/15 bg-paper-warm/60 text-ink-muted',
              )}
            />
          </div>
        )}

        {/* Progressive hints */}
        {hints.length > 0 ? (
          <div
            aria-live="polite"
            className="space-y-2 rounded-sm border border-ochre/40 bg-ochre/10 px-4 py-3"
          >
            <p className="font-mono text-[11px] font-bold uppercase tracking-wider text-ink">
              Progressive Hints ({hints.length}/3)
            </p>
            <ul className="space-y-1.5">
              {hints.map((hint) => (
                <li
                  key={`${hint.level}-${hint.hintsUsed}`}
                  className="flex flex-wrap items-center gap-2 text-sm text-ink"
                >
                  <Badge tone="ochre">Level {hint.level}</Badge>
                  <span className="font-mono text-xs text-ink">
                    {hint.text}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {/* Action controls gated strictly by permissions + async busy guards */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={!permissions.canUseHint || isLoadingHint}
              isLoading={isLoadingHint}
              onClick={onRequestHint}
            >
              <Lightbulb className="h-4 w-4" aria-hidden="true" />
              <span>Hint ({hints.length}/3)</span>
            </Button>

            <Button
              variant="ghost"
              size="sm"
              disabled={!permissions.canSkip || isSubmitting}
              onClick={onSkip}
            >
              <SkipForward className="h-4 w-4" aria-hidden="true" />
              <span>Skip</span>
            </Button>
          </div>

          <Button
            variant="primary"
            size="md"
            disabled={!permissions.canSubmit || isSubmitting}
            isLoading={isSubmitting}
            onClick={onSubmit}
          >
            <Send className="h-4 w-4" aria-hidden="true" />
            <span>Submit Answer</span>
          </Button>
        </div>

        <p className="font-mono text-[11px] text-ink-muted">
          Shortcuts: <kbd className="rounded border border-ink/25 px-1 py-0.5">Ctrl+Space</kbd>{' '}
          play/pause ·{' '}
          <kbd className="rounded border border-ink/25 px-1 py-0.5">Ctrl+Enter</kbd>{' '}
          submit/next
        </p>
      </div>
    </Card>
  )
}
