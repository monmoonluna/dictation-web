import {
  Fragment,
  useMemo,
  useRef,
  useState,
  type ClipboardEvent,
  type KeyboardEvent,
} from 'react'
import { Lightbulb, Send, SkipForward } from 'lucide-react'
import { Badge } from '@/components/common/Badge'
import { Button } from '@/components/common/Button'
import type { PlayerUiPermissions, PracticeSentence } from '@/patterns/state'
import {
  PRACTICE_MODES,
  type PracticeHint,
  type PracticeMode,
} from '@/types'
import { cn } from '@/utils/cn'
import { buildWordSlots, reconstructWordInput } from './clozeUtils'

export interface DictationInputBoxProps {
  mode: PracticeMode
  sentence: PracticeSentence | null
  value: string
  hints: PracticeHint[]
  permissions: PlayerUiPermissions
  isSubmitting: boolean
  isLoadingHint: boolean
  isSessionSyncing?: boolean
  onInputChange: (value: string) => void
  onSubmit: () => void
  onSkip: () => void
  onRequestHint: () => void
}

interface WordDraftState {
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
  isSessionSyncing = false,
  onInputChange,
  onSubmit,
  onSkip,
  onRequestHint,
}: DictationInputBoxProps) {
  const sentenceKey = sentence
    ? `${mode}:${sentence.index}:${sentence.text}:${sentence.clozeIndexes.join(',')}`
    : ''

  const [wordDraft, setWordDraft] = useState<WordDraftState>({
    sentenceKey: '',
    values: {},
  })
  const inputRefs = useRef<Map<number, HTMLInputElement | null>>(new Map())

  const { wordSlots, effectiveMode, clozeFallbackNotice } = useMemo(() => {
    if (!sentence) {
      return {
        wordSlots: [],
        effectiveMode: PRACTICE_MODES.FULL as PracticeMode,
        clozeFallbackNotice: null as string | null,
      }
    }

    let fallbackNotice: string | null = null
    if (mode === PRACTICE_MODES.CLOZE) {
      if (sentence.clozeIndexes.length > 0) {
        const clozeSlots = buildWordSlots(
          sentence.text,
          PRACTICE_MODES.CLOZE,
          sentence.clozeIndexes,
        )
        if (clozeSlots.some((slot) => slot.isBlank)) {
          return {
            wordSlots: clozeSlots,
            effectiveMode: PRACTICE_MODES.CLOZE as PracticeMode,
            clozeFallbackNotice: null as string | null,
          }
        }
      }
      fallbackNotice =
        'Cloze blanks for this sentence could not be matched; switched to Full Dictation for this sentence.'
    }

    const fullSlots = buildWordSlots(sentence.text, PRACTICE_MODES.FULL, [])
    if (fullSlots.length === 0) {
      return {
        wordSlots: [
          {
            tokenIndex: 0,
            leadingPunctuation: '',
            coreWord: 'answer',
            trailingPunctuation: '',
            isBlank: true,
          },
        ],
        effectiveMode: PRACTICE_MODES.FULL as PracticeMode,
        clozeFallbackNotice: fallbackNotice,
      }
    }

    return {
      wordSlots: fullSlots,
      effectiveMode: PRACTICE_MODES.FULL as PracticeMode,
      clozeFallbackNotice: fallbackNotice,
    }
  }, [sentence, mode])

  const editableTokenIndexes = useMemo(
    () => wordSlots.filter((slot) => slot.isBlank).map((slot) => slot.tokenIndex),
    [wordSlots],
  )

  const activeWordValues = useMemo(() => {
    if (value === '') {
      return {}
    }
    if (wordDraft.sentenceKey === sentenceKey) {
      return wordDraft.values
    }
    if (editableTokenIndexes.length === 0) {
      return {}
    }
    const tokens = value.trim().split(/\s+/).filter(Boolean)
    const hydrated: Record<number, string> = {}
    for (let idx = 0; idx < editableTokenIndexes.length; idx += 1) {
      const tokenIndex = editableTokenIndexes[idx]
      if (tokenIndex === undefined) {
        break
      }
      if (
        idx === editableTokenIndexes.length - 1 &&
        tokens.length > editableTokenIndexes.length
      ) {
        hydrated[tokenIndex] = tokens.slice(idx).join(' ')
        break
      }
      if (tokens[idx] !== undefined) {
        hydrated[tokenIndex] = tokens[idx]!
      }
    }
    return hydrated
  }, [wordDraft, sentenceKey, value, editableTokenIndexes])

  const commitValues = (nextValues: Record<number, string>) => {
    setWordDraft({
      sentenceKey,
      values: nextValues,
    })
    onInputChange(reconstructWordInput(wordSlots, effectiveMode, nextValues))
  }

  const focusEditableAt = (editablePos: number) => {
    const tokenIndex = editableTokenIndexes[editablePos]
    if (tokenIndex === undefined) {
      return
    }
    inputRefs.current.get(tokenIndex)?.focus()
  }

  const distributeWordsFrom = (
    editablePos: number,
    words: string[],
  ) => {
    const nextValues: Record<number, string> = { ...activeWordValues }
    const remainingSlots = editableTokenIndexes.length - editablePos
    let lastFilledPos = editablePos

    if (remainingSlots <= 0 || words.length === 0) {
      return
    }

    for (let offset = 0; offset < remainingSlots; offset += 1) {
      const targetToken = editableTokenIndexes[editablePos + offset]
      if (targetToken === undefined) {
        break
      }
      if (offset === remainingSlots - 1 && words.length > remainingSlots) {
        nextValues[targetToken] = words.slice(offset).join(' ')
        lastFilledPos = editablePos + offset
        break
      }
      const nextWord = words[offset]
      if (nextWord === undefined) {
        break
      }
      nextValues[targetToken] = nextWord
      lastFilledPos = editablePos + offset
    }

    commitValues(nextValues)
    focusEditableAt(lastFilledPos)
  }

  const handleSlotChange = (
    tokenIndex: number,
    editablePos: number,
    rawNext: string,
  ) => {
    const hasNextSlot = editablePos < editableTokenIndexes.length - 1
    if (hasNextSlot && /\s/.test(rawNext)) {
      const words = rawNext.trim().split(/\s+/).filter(Boolean)
      if (words.length > 1) {
        distributeWordsFrom(editablePos, words)
        return
      }
      const trimmedWord = words[0] ?? ''
      const nextValues: Record<number, string> = {
        ...activeWordValues,
        [tokenIndex]: trimmedWord,
      }
      commitValues(nextValues)
      if (trimmedWord.length > 0 && rawNext.endsWith(' ')) {
        focusEditableAt(editablePos + 1)
      }
      return
    }

    commitValues({
      ...activeWordValues,
      [tokenIndex]: rawNext.trim().length === 0 ? '' : rawNext,
    })
  }

  const handleSlotKeyDown = (
    event: KeyboardEvent<HTMLInputElement>,
    tokenIndex: number,
    editablePos: number,
  ) => {
    if (event.ctrlKey || event.altKey || event.metaKey) {
      return
    }

    const currentVal = activeWordValues[tokenIndex] ?? ''
    const hasNextSlot = editablePos < editableTokenIndexes.length - 1
    const hasPrevSlot = editablePos > 0

    if (event.key === ' ' || event.code === 'Space') {
      if (currentVal.trim().length === 0) {
        event.preventDefault()
        return
      }
      if (hasNextSlot) {
        event.preventDefault()
        focusEditableAt(editablePos + 1)
        return
      }
    }

    if (event.key === 'Backspace' && currentVal.length === 0 && hasPrevSlot) {
      event.preventDefault()
      focusEditableAt(editablePos - 1)
      return
    }

    const target = event.currentTarget
    if (
      event.key === 'ArrowLeft' &&
      hasPrevSlot &&
      target.selectionStart === 0 &&
      target.selectionEnd === 0
    ) {
      event.preventDefault()
      focusEditableAt(editablePos - 1)
      return
    }

    if (
      event.key === 'ArrowRight' &&
      hasNextSlot &&
      target.selectionStart === target.value.length &&
      target.selectionEnd === target.value.length
    ) {
      event.preventDefault()
      focusEditableAt(editablePos + 1)
    }
  }

  const handleSlotPaste = (
    event: ClipboardEvent<HTMLInputElement>,
    editablePos: number,
  ) => {
    const pasted = event.clipboardData.getData('text')
    const words = pasted.trim().split(/\s+/).filter(Boolean)
    if (words.length <= 1) {
      return
    }
    event.preventDefault()
    distributeWordsFrom(editablePos, words)
  }

  return (
    <div className="mx-auto w-full max-w-3xl space-y-5 text-center">
      {clozeFallbackNotice ? (
        <p
          role="status"
          className="mx-auto max-w-xl rounded-sm border border-ochre/40 bg-ochre/10 px-3 py-1.5 text-xs text-ink-muted"
        >
          {clozeFallbackNotice}
        </p>
      ) : null}

      {/* Frameless centered underline word slots */}
      <div
        role="group"
        aria-label={
          effectiveMode === PRACTICE_MODES.CLOZE
            ? 'Cloze dictation blanks'
            : 'Dictation input'
        }
        className="flex min-h-[4.5rem] flex-wrap items-baseline justify-center gap-x-3 gap-y-4 px-2 py-2 text-lg leading-relaxed text-ink"
      >
        {wordSlots.map((slot, slotIdx) => {
          if (!slot.isBlank) {
            return (
              <span
                key={`${slot.tokenIndex}-${slotIdx}`}
                className="font-sans text-base text-ink sm:text-lg"
              >
                {slot.leadingPunctuation}
                {slot.coreWord}
                {slot.trailingPunctuation}
              </span>
            )
          }

          const editablePos = editableTokenIndexes.indexOf(slot.tokenIndex)
          const wordVal = activeWordValues[slot.tokenIndex] ?? ''
          const inputWidthCh = Math.max(7, Math.min(20, wordVal.length + 2))
          const ariaLabel =
            effectiveMode === PRACTICE_MODES.FULL
              ? `Word ${editablePos + 1} of ${editableTokenIndexes.length}`
              : `Blank word ${slot.tokenIndex + 1}`

          return (
            <Fragment key={`word-slot-${slot.tokenIndex}`}>
              <span className="inline-flex items-baseline">
                {slot.leadingPunctuation ? (
                  <span>{slot.leadingPunctuation}</span>
                ) : null}
                <input
                  ref={(node) => {
                    if (node) {
                      inputRefs.current.set(slot.tokenIndex, node)
                    } else {
                      inputRefs.current.delete(slot.tokenIndex)
                    }
                  }}
                  type="text"
                  autoComplete="off"
                  spellCheck={false}
                  value={wordVal}
                  disabled={!permissions.canTypeInput || isSessionSyncing}
                  aria-label={ariaLabel}
                  onChange={(event) =>
                    handleSlotChange(
                      slot.tokenIndex,
                      editablePos,
                      event.target.value,
                    )
                  }
                  onKeyDown={(event) =>
                    handleSlotKeyDown(event, slot.tokenIndex, editablePos)
                  }
                  onPaste={(event) => handleSlotPaste(event, editablePos)}
                  style={{ width: `${inputWidthCh}ch` }}
                  className={cn(
                    'border-0 border-b-2 border-ink/45 bg-transparent px-1 pb-1 text-center font-mono text-base text-ink outline-none transition-colors focus:border-ginger',
                    (!permissions.canTypeInput || isSessionSyncing) &&
                      'cursor-not-allowed border-ink/20 text-ink-muted',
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

      {/* Centered progressive hints */}
      {hints.length > 0 ? (
        <div
          aria-live="polite"
          className="mx-auto max-w-xl space-y-2 rounded-sm border border-ochre/35 bg-ochre/10 px-4 py-3 text-center"
        >
          <p className="font-mono text-[11px] font-bold uppercase tracking-wider text-ink">
            Progressive Hints ({hints.length}/3)
          </p>
          <ul className="flex flex-col items-center gap-1.5">
            {hints.map((hint) => (
              <li
                key={`${hint.level}-${hint.hintsUsed}`}
                className="flex flex-wrap items-center justify-center gap-2 text-sm text-ink"
              >
                <Badge tone="ochre">Level {hint.level}</Badge>
                <span className="font-mono text-xs text-ink">{hint.text}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {/* Centered action controls strictly gated by permissions + busy guards */}
      <div className="flex flex-wrap items-center justify-center gap-2.5">
        <Button
          variant="outline"
          size="sm"
          disabled={!permissions.canUseHint || isLoadingHint || isSessionSyncing}
          isLoading={isLoadingHint}
          onClick={onRequestHint}
        >
          <Lightbulb className="h-4 w-4" aria-hidden="true" />
          <span>Hint ({hints.length}/3)</span>
        </Button>

        <Button
          variant="primary"
          size="sm"
          disabled={!permissions.canSubmit || isSubmitting || isSessionSyncing}
          isLoading={isSubmitting}
          onClick={onSubmit}
        >
          <Send className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Submit Answer</span>
        </Button>

        <Button
          variant="ghost"
          size="sm"
          disabled={!permissions.canSkip || isSubmitting || isSessionSyncing}
          onClick={onSkip}
        >
          <SkipForward className="h-4 w-4" aria-hidden="true" />
          <span>Skip</span>
        </Button>
      </div>
    </div>
  )
}
