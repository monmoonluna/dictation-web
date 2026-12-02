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
 * is no word to type); if a server-supplied index targets a punctuation-only
 * token, it shifts onto the next available word-bearing token (or the nearest
 * preceding one if none follows) so the blank is preserved rather than dropped.
 */
export function buildClozeSlots(
  sentenceText: string,
  clozeIndexes: number[],
): ClozeSlot[] {
  const trimmed = sentenceText.trim()
  if (!trimmed) {
    return []
  }

  const rawTokens = trimmed.split(/\s+/).filter((chunk) => chunk.length > 0)
  const isWordToken = rawTokens.map((raw) => HAS_WORD_CHAR_RE.test(raw))
  const blankSet = new Set<number>()
  const punctuationTargets: number[] = []

  // Pass 1: claim all directly targeted word-bearing tokens first so a shifted
  // punctuation target cannot steal a word index already requested by the server.
  for (const requestedIndex of clozeIndexes) {
    if (
      !Number.isInteger(requestedIndex) ||
      requestedIndex < 0 ||
      requestedIndex >= rawTokens.length
    ) {
      continue
    }
    if (isWordToken[requestedIndex]) {
      blankSet.add(requestedIndex)
    } else {
      punctuationTargets.push(requestedIndex)
    }
  }

  // Pass 2: shift each punctuation-only target onto the nearest remaining
  // unblanked word-bearing token (preferring forward, then backward).
  for (const requestedIndex of punctuationTargets) {
    let shiftedIndex = -1
    for (let next = requestedIndex + 1; next < rawTokens.length; next += 1) {
      if (isWordToken[next] && !blankSet.has(next)) {
        shiftedIndex = next
        break
      }
    }
    if (shiftedIndex === -1) {
      for (let prev = requestedIndex - 1; prev >= 0; prev -= 1) {
        if (isWordToken[prev] && !blankSet.has(prev)) {
          shiftedIndex = prev
          break
        }
      }
    }
    if (shiftedIndex !== -1) {
      blankSet.add(shiftedIndex)
    }
  }

  const slots: ClozeSlot[] = []

  rawTokens.forEach((raw, tokenIndex) => {
    if (!isWordToken[tokenIndex]) {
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
