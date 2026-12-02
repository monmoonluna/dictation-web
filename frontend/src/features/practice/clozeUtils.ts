import { PRACTICE_MODES, type PracticeMode } from '@/types'

export interface ClozeSlot {
  tokenIndex: number
  leadingPunctuation: string
  coreWord: string
  trailingPunctuation: string
  isBlank: boolean
}

const LEADING_PUNCT_RE = /^([^\p{L}\p{N}]+)/u
const TRAILING_PUNCT_RE = /([^\p{L}\p{N}]+)$/u
const HAS_WORD_CHAR_RE = /[\p{L}\p{N}]/u

/**
 * Splits a sentence into display slots aligned 1:1 with raw whitespace-delimited
 * tokens, matching the backend's `sentence.text.split()` numbering used by
 * `compute_cloze_indexes` (Member D `start_session.py` / `submit_attempt.py`).
 *
 * Every whitespace token — including punctuation-only tokens such as `&`, `—`
 * or `...` — consumes an index, so `clozeIndexes` from the server address the
 * same token here. Punctuation-only tokens are never rendered as blanks (there
 * is no word to type); if the server targets one, it stays visible.
 */
export function buildClozeSlots(
  sentenceText: string,
  clozeIndexes: number[],
): ClozeSlot[] {
  const trimmed = sentenceText.trim()
  if (!trimmed) {
    return []
  }

  const blankSet = new Set(clozeIndexes)
  const rawTokens = trimmed.split(/\s+/).filter((chunk) => chunk.length > 0)
  const slots: ClozeSlot[] = []

  rawTokens.forEach((raw, tokenIndex) => {
    if (!HAS_WORD_CHAR_RE.test(raw)) {
      slots.push({
        tokenIndex,
        leadingPunctuation: raw,
        coreWord: '',
        trailingPunctuation: '',
        isBlank: false,
      })
      return
    }

    const leadingMatch = LEADING_PUNCT_RE.exec(raw)
    const leadingPunctuation = leadingMatch ? (leadingMatch[1] ?? '') : ''
    const afterLeading = raw.slice(leadingPunctuation.length)

    const trailingMatch = TRAILING_PUNCT_RE.exec(afterLeading)
    const trailingPunctuation = trailingMatch ? (trailingMatch[1] ?? '') : ''
    const coreWord = afterLeading.slice(
      0,
      afterLeading.length - trailingPunctuation.length,
    )

    slots.push({
      tokenIndex,
      leadingPunctuation,
      coreWord,
      trailingPunctuation,
      isBlank: blankSet.has(tokenIndex),
    })
  })

  return slots
}

/**
 * Builds word-by-word slots for either Full Dictation (every alphanumeric word
 * rendered as a punctuation-free blank underline) or Cloze Mode (preserving
 * visible context words and punctuation around blank words).
 */
export function buildWordSlots(
  sentenceText: string,
  mode: PracticeMode,
  clozeIndexes: number[],
): ClozeSlot[] {
  if (mode === PRACTICE_MODES.CLOZE) {
    return buildClozeSlots(sentenceText, clozeIndexes)
  }

  return buildClozeSlots(sentenceText, [])
    .filter((slot) => slot.coreWord.length > 0)
    .map((slot) => ({
      ...slot,
      leadingPunctuation: '',
      trailingPunctuation: '',
      isBlank: true,
    }))
}

/**
 * Reconstructs the submitted dictation string from Cloze slots and learner
 * blank inputs. Preserves surrounding punctuation on filled blanks and cleanly
 * omits empty/whitespace-only blanks without introducing double spaces.
 */
export function reconstructClozeText(
  slots: ClozeSlot[],
  blankValues: Record<number, string>,
): string {
  const parts: string[] = []

  for (const slot of slots) {
    if (!slot.isBlank) {
      parts.push(
        `${slot.leadingPunctuation}${slot.coreWord}${slot.trailingPunctuation}`,
      )
      continue
    }

    const typed = (blankValues[slot.tokenIndex] ?? '').trim()
    if (typed.length === 0) {
      continue
    }

    parts.push(`${slot.leadingPunctuation}${typed}${slot.trailingPunctuation}`)
  }

  return parts.join(' ')
}

/**
 * Reconstructs full submitted input for either Full Dictation or Cloze Mode.
 * Returns `''` whenever every editable blank is empty or whitespace-only so
 * `PlayerUiPermissions.canSubmit` accurately locks submission.
 */
export function reconstructWordInput(
  slots: ClozeSlot[],
  mode: PracticeMode,
  blankValues: Record<number, string>,
): string {
  const hasAnyFilledBlank = slots.some(
    (slot) =>
      slot.isBlank && (blankValues[slot.tokenIndex] ?? '').trim().length > 0,
  )
  if (!hasAnyFilledBlank) {
    return ''
  }

  if (mode === PRACTICE_MODES.CLOZE) {
    return reconstructClozeText(slots, blankValues)
  }

  return slots
    .map((slot) => (blankValues[slot.tokenIndex] ?? '').trim())
    .filter((word) => word.length > 0)
    .join(' ')
}
