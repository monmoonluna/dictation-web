import {
  PRACTICE_DIFFICULTIES,
  PRACTICE_MODES,
  SCORING_STRATEGIES,
  WORD_DIFF_STATUS,
  type HintLevel,
  type HintResponseDto,
  type PracticeDifficulty,
  type PracticeMode,
  type ScoringStrategyKind,
  type SentenceResponseDto,
  type WordDiffItemDto,
} from '@/types'

const STEP_BY_DIFFICULTY: Record<PracticeDifficulty, number> = {
  [PRACTICE_DIFFICULTIES.EASY]: 4,
  [PRACTICE_DIFFICULTIES.NORMAL]: 3,
  [PRACTICE_DIFFICULTIES.HARD]: 2,
}

const CONTRACTIONS: Readonly<Record<string, string>> = {
  "ain't": 'is not',
  "aren't": 'are not',
  "can't": 'cannot',
  "could've": 'could have',
  "couldn't": 'could not',
  "didn't": 'did not',
  "doesn't": 'does not',
  "don't": 'do not',
  gonna: 'going to',
  "hadn't": 'had not',
  "hasn't": 'has not',
  "haven't": 'have not',
  "he'd": 'he would',
  "he'll": 'he will',
  "he's": 'he is',
  "how's": 'how is',
  "i'd": 'i would',
  "i'll": 'i will',
  "i'm": 'i am',
  "i've": 'i have',
  "isn't": 'is not',
  "it'd": 'it would',
  "it'll": 'it will',
  "it's": 'it is',
  "let's": 'let us',
  "might've": 'might have',
  "must've": 'must have',
  "mustn't": 'must not',
  "needn't": 'need not',
  "oughtn't": 'ought not',
  "shan't": 'shall not',
  "she'd": 'she would',
  "she'll": 'she will',
  "she's": 'she is',
  "should've": 'should have',
  "shouldn't": 'should not',
  "that'd": 'that would',
  "that'll": 'that will',
  "that's": 'that is',
  "there'd": 'there would',
  "there'll": 'there will',
  "there's": 'there is',
  "they'd": 'they would',
  "they'll": 'they will',
  "they're": 'they are',
  "they've": 'they have',
  "this'll": 'this will',
  wanna: 'want to',
  "wasn't": 'was not',
  "we'd": 'we would',
  "we'll": 'we will',
  "we're": 'we are',
  "we've": 'we have',
  "weren't": 'were not',
  "what'd": 'what did',
  "what'll": 'what will',
  "what's": 'what is',
  "when's": 'when is',
  "where'd": 'where did',
  "where's": 'where is',
  "who'll": 'who will',
  "who's": 'who is',
  "who've": 'who have',
  "why's": 'why is',
  "won't": 'will not',
  "would've": 'would have',
  "wouldn't": 'would not',
  "y'all": 'you all',
  "you'd": 'you would',
  "you'll": 'you will',
  "you're": 'you are',
  "you've": 'you have',
}

const CONTRACTION_RE = new RegExp(
  `\\b(${Object.keys(CONTRACTIONS)
    .sort((a, b) => b.length - a.length)
    .map((key) => key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
    .join('|')})\\b`,
  'gi',
)

const WORD_CHAR_RE = /^[\p{L}\p{N}]$/u
const COMBINING_MARK_RE = /^\p{M}$/u
const WORD_OR_MARK_RE = /^[\p{L}\p{N}\p{M}]$/u
const DIGIT_RE = /^\d$/

function stripPunctuationPreservingMarks(text: string): string {
  const chars = Array.from(text)
  const length = chars.length
  let prevKeptWord = false

  for (let idx = 0; idx < length; idx += 1) {
    const ch = chars[idx]!
    if (ch === "'") {
      prevKeptWord = false
      continue
    }
    if (
      (ch === '.' || ch === ',') &&
      idx > 0 &&
      idx < length - 1 &&
      DIGIT_RE.test(chars[idx - 1]!) &&
      DIGIT_RE.test(chars[idx + 1]!)
    ) {
      prevKeptWord = false
      continue
    }
    if (/\s/.test(ch)) {
      prevKeptWord = false
      continue
    }
    if (WORD_CHAR_RE.test(ch)) {
      prevKeptWord = true
      continue
    }
    if (prevKeptWord && COMBINING_MARK_RE.test(ch)) {
      continue
    }
    chars[idx] = ' '
    prevKeptWord = false
  }

  return chars.join('')
}

function stripEdgeApostrophes(text: string): string {
  if (!text.includes("'")) {
    return text
  }
  const chars = Array.from(text)
  const length = chars.length
  for (let idx = 0; idx < length; idx += 1) {
    if (chars[idx] !== "'") {
      continue
    }
    const hasLeft = idx > 0 && WORD_OR_MARK_RE.test(chars[idx - 1]!)
    const hasRight = idx + 1 < length && WORD_OR_MARK_RE.test(chars[idx + 1]!)
    if (!(hasLeft && hasRight)) {
      chars[idx] = ' '
    }
  }
  return chars.join('')
}

/**
 * Normalizes text matching `backend/app/domain/services/text_normalizer.py`:
 * normalizes to Unicode NFC, normalizes smart apostrophes, expands contractions,
 * lowercases, preserves Unicode letters/digits, attached combining marks,
 * intra-word apostrophes, and numeric decimals/commas.
 */
export function normalizeText(text: string): string {
  let result = text
    .normalize('NFC')
    .replace(/\u2019/g, "'")
    .replace(/\u2018/g, "'")
  result = result.replace(
    CONTRACTION_RE,
    (match) => CONTRACTIONS[match.toLowerCase()] ?? match,
  )
  result = result.toLowerCase()
  result = stripPunctuationPreservingMarks(result)
  result = stripEdgeApostrophes(result)
  return result.trim().split(/\s+/).filter(Boolean).join(' ')
}

/**
 * Normalizes text and splits into word tokens matching `TextNormalizer.tokenize`.
 */
export function normalizeTokens(text: string): string[] {
  const cleaned = normalizeText(text)
  return cleaned ? cleaned.split(' ') : []
}

/**
 * Extracts raw whitespace-delimited tokens exactly like Python's `str.split()`,
 * which the backend feeds to `compute_cloze_indexes`. Punctuation-only tokens
 * (`&`, `—`, `...`) are kept so indexes line up with `buildClozeSlots`.
 */
export function extractDisplayWordTokens(text: string): string[] {
  const trimmed = text.trim()
  if (!trimmed) {
    return []
  }
  return trimmed.split(/\s+/).filter((chunk) => chunk.length > 0)
}

const HAS_WORD_CHAR_RE = /[\p{L}\p{N}]/u

/**
 * Deterministic cloze blank indexes matching Member D `backend/app/domain/services/cloze.py`.
 * Indexes remain in raw `str.split()` token coordinates while skipping
 * punctuation-only tokens (such as `--` or `&`) that have no typeable word.
 */
export function computeClozeIndexes(
  tokens: string[],
  mode: PracticeMode,
  difficulty?: PracticeDifficulty | null,
): number[] {
  if (mode !== PRACTICE_MODES.CLOZE || tokens.length === 0) {
    return []
  }

  const wordTokenIndexes: number[] = []
  for (let idx = 0; idx < tokens.length; idx += 1) {
    if (HAS_WORD_CHAR_RE.test(tokens[idx]!)) {
      wordTokenIndexes.push(idx)
    }
  }
  if (wordTokenIndexes.length === 0) {
    return []
  }

  const resolvedDifficulty = difficulty ?? PRACTICE_DIFFICULTIES.NORMAL
  const step = STEP_BY_DIFFICULTY[resolvedDifficulty] ?? 3
  const indexes: number[] = []
  for (let pos = 0; pos < wordTokenIndexes.length; pos += 1) {
    if (pos % step === 1) {
      indexes.push(wordTokenIndexes[pos]!)
    }
  }
  if (indexes.length === 0) {
    indexes.push(wordTokenIndexes[0]!)
  }
  return indexes
}

/**
 * Word-level Levenshtein alignment producing Member D's `WordDiffItemDto[]`.
 */
export function alignWords(
  referenceText: string,
  typedText: string,
): WordDiffItemDto[] {
  const ref = normalizeTokens(referenceText)
  const hyp = normalizeTokens(typedText)
  const n = ref.length
  const m = hyp.length

  const dp: number[][] = Array.from({ length: n + 1 }, () =>
    new Array<number>(m + 1).fill(0),
  )

  for (let i = 0; i <= n; i += 1) {
    dp[i]![0] = i
  }
  for (let j = 0; j <= m; j += 1) {
    dp[0]![j] = j
  }

  for (let i = 1; i <= n; i += 1) {
    for (let j = 1; j <= m; j += 1) {
      const cost = ref[i - 1] === hyp[j - 1] ? 0 : 1
      dp[i]![j] = Math.min(
        dp[i - 1]![j - 1]! + cost,
        dp[i - 1]![j]! + 1,
        dp[i]![j - 1]! + 1,
      )
    }
  }

  const reversed: Omit<WordDiffItemDto, 'position'>[] = []
  let i = n
  let j = m

  while (i > 0 || j > 0) {
    if (
      i > 0 &&
      j > 0 &&
      ref[i - 1] === hyp[j - 1] &&
      dp[i]![j] === dp[i - 1]![j - 1]
    ) {
      reversed.push({
        op: WORD_DIFF_STATUS.CORRECT,
        expected: ref[i - 1]!,
        actual: hyp[j - 1]!,
      })
      i -= 1
      j -= 1
    } else if (i > 0 && j > 0 && dp[i]![j] === dp[i - 1]![j - 1]! + 1) {
      reversed.push({
        op: WORD_DIFF_STATUS.WRONG,
        expected: ref[i - 1]!,
        actual: hyp[j - 1]!,
      })
      i -= 1
      j -= 1
    } else if (i > 0 && dp[i]![j] === dp[i - 1]![j]! + 1) {
      reversed.push({
        op: WORD_DIFF_STATUS.MISSING,
        expected: ref[i - 1]!,
        actual: null,
      })
      i -= 1
    } else {
      reversed.push({
        op: WORD_DIFF_STATUS.EXTRA,
        expected: null,
        actual: hyp[j - 1]!,
      })
      j -= 1
    }
  }

  reversed.reverse()
  return reversed.map((item, position) => ({
    ...item,
    position,
  }))
}

function charLevenshteinDistance(a: string, b: string): number {
  const n = a.length
  const m = b.length
  if (n === 0) return m
  if (m === 0) return n

  let prev = Array.from({ length: m + 1 }, (_, j) => j)
  let curr = new Array<number>(m + 1).fill(0)

  for (let i = 1; i <= n; i += 1) {
    curr[0] = i
    for (let j = 1; j <= m; j += 1) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1
      curr[j] = Math.min(prev[j - 1]! + cost, prev[j]! + 1, curr[j - 1]! + 1)
    }
    const swap = prev
    prev = curr
    curr = swap
  }

  return prev[m]!
}

function roundScore(value: number): number {
  const clamped = Math.max(0, Math.min(1, value))
  return Math.round(clamped * 10000) / 10000
}

export interface MockScoreOutput {
  score: number
  scorePercent: number
  wordDiff: WordDiffItemDto[]
  errorSummary: Record<string, number>
  details: Record<string, number>
}

export function scoreAttempt(
  referenceText: string,
  typedText: string,
  strategy: ScoringStrategyKind,
): MockScoreOutput {
  const refTokens = normalizeTokens(referenceText)
  const hypTokens = normalizeTokens(typedText)
  const wordDiff = alignWords(referenceText, typedText)

  let correct = 0
  let wrong = 0
  let missing = 0
  let extra = 0

  for (const item of wordDiff) {
    if (item.op === WORD_DIFF_STATUS.CORRECT) correct += 1
    else if (item.op === WORD_DIFF_STATUS.WRONG) wrong += 1
    else if (item.op === WORD_DIFF_STATUS.MISSING) missing += 1
    else if (item.op === WORD_DIFF_STATUS.EXTRA) extra += 1
  }

  const refNormalized = refTokens.join(' ')
  const hypNormalized = hypTokens.join(' ')

  let rawScore: number
  let details: Record<string, number>

  if (strategy === SCORING_STRATEGIES.EXACT_MATCH) {
    rawScore = refNormalized === hypNormalized ? 1 : 0
    details = { exact: rawScore }
  } else if (strategy === SCORING_STRATEGIES.LEVENSHTEIN) {
    const maxLen = Math.max(refNormalized.length, hypNormalized.length)
    if (maxLen === 0) {
      rawScore = 1
      details = { distance: 0, max_length: 0 }
    } else {
      const dist = charLevenshteinDistance(refNormalized, hypNormalized)
      rawScore = Math.max(0, 1 - dist / maxLen)
      details = { distance: dist, max_length: maxLen }
    }
  } else if (strategy === SCORING_STRATEGIES.WER) {
    if (refTokens.length === 0) {
      if (hypTokens.length === 0) {
        rawScore = 1
        details = {
          wer: 0,
          substitutions: 0,
          deletions: 0,
          insertions: 0,
          reference_words: 0,
        }
      } else {
        rawScore = 0
        details = {
          wer: 1,
          substitutions: 0,
          deletions: 0,
          insertions: hypTokens.length,
          reference_words: 0,
        }
      }
    } else {
      const wer = (wrong + missing + extra) / refTokens.length
      rawScore = Math.max(0, 1 - wer)
      details = {
        wer: Math.round(wer * 10000) / 10000,
        substitutions: wrong,
        deletions: missing,
        insertions: extra,
        reference_words: refTokens.length,
      }
    }
  } else {
    const maxWords = Math.max(refTokens.length, hypTokens.length)
    rawScore = maxWords === 0 ? 1 : correct / maxWords
    details = {
      correct,
      wrong,
      missing,
      extra,
    }
  }

  const score = roundScore(rawScore)
  return {
    score,
    scorePercent: Math.round(score * 100),
    wordDiff,
    errorSummary: { correct, wrong, missing, extra },
    details,
  }
}

/**
 * Progressive 3-level hint generator matching Member D `HintService`.
 */
export function buildMockHint(
  referenceText: string,
  typedText: string,
  level: HintLevel,
  hintsUsed: number,
): HintResponseDto {
  const refTokens = normalizeTokens(referenceText)

  if (level === 1) {
    return {
      level: 1,
      text: `${refTokens.length} words`,
      hints_used: hintsUsed,
    }
  }

  if (level === 2) {
    const masked = refTokens.map((token) =>
      token.length > 1 ? `${token[0]}${'*'.repeat(token.length - 1)}` : token,
    )
    return {
      level: 2,
      text: masked.join(' '),
      hints_used: hintsUsed,
    }
  }

  const hypTokens = normalizeTokens(typedText)
  if (hypTokens.length === 0) {
    return {
      level: 3,
      text: refTokens[0] ?? '',
      hints_used: hintsUsed,
    }
  }

  const diff = alignWords(referenceText, typedText)
  const firstGap = diff.find(
    (item) =>
      item.op !== WORD_DIFF_STATUS.CORRECT && item.expected !== null,
  )
  return {
    level: 3,
    text: firstGap?.expected ?? refTokens[0] ?? '',
    hints_used: hintsUsed,
  }
}

/**
 * Generates a minimal valid RIFF/WAVE PCM silent audio Blob for Mock Mode `/lessons/:id/media`.
 */
export function createSilentWavBlob(durationSeconds = 0.25): Blob {
  const sampleRate = 8000
  const numChannels = 1
  const bitsPerSample = 16
  const numSamples = Math.max(1, Math.floor(sampleRate * durationSeconds))
  const dataSize = numSamples * numChannels * (bitsPerSample / 8)
  const buffer = new ArrayBuffer(44 + dataSize)
  const view = new DataView(buffer)

  const writeAscii = (offset: number, value: string) => {
    for (let i = 0; i < value.length; i += 1) {
      view.setUint8(offset + i, value.charCodeAt(i))
    }
  }

  writeAscii(0, 'RIFF')
  view.setUint32(4, 36 + dataSize, true)
  writeAscii(8, 'WAVE')
  writeAscii(12, 'fmt ')
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true)
  view.setUint16(22, numChannels, true)
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate * numChannels * (bitsPerSample / 8), true)
  view.setUint16(32, numChannels * (bitsPerSample / 8), true)
  view.setUint16(34, bitsPerSample, true)
  writeAscii(36, 'data')
  view.setUint32(40, dataSize, true)

  return new Blob([buffer], { type: 'audio/wav' })
}

const SAMPLE_SCRIPTS_BY_LESSON_ID: Record<string, SentenceResponseDto[]> = {
  'daily-coffee-talk': [
    {
      index: 0,
      text: 'Morning! Could I grab a medium oat flat white to go, please?',
      start_seconds: 0,
      end_seconds: 4.5,
    },
    {
      index: 1,
      text: 'Would you like an extra shot or just our standard double espresso?',
      start_seconds: 4.5,
      end_seconds: 9.2,
    },
    {
      index: 2,
      text: 'Standard is perfect, and I will also take a warm almond croissant.',
      start_seconds: 9.2,
      end_seconds: 14.0,
    },
    {
      index: 3,
      text: 'Brilliant, tap your card whenever you are ready and wait by the counter.',
      start_seconds: 14.0,
      end_seconds: 19.2,
    },
  ],
  'ted-curious-mind': [
    {
      index: 0,
      text: 'Curiosity keeps learners coming back long after perfectionism makes them quit.',
      start_seconds: 0,
      end_seconds: 5.4,
    },
    {
      index: 1,
      text: 'When you treat every mistake as useful feedback, listening becomes an adventure.',
      start_seconds: 5.4,
      end_seconds: 10.8,
    },
    {
      index: 2,
      text: 'Small daily sessions build stronger habits than rare weekend marathons.',
      start_seconds: 10.8,
      end_seconds: 15.9,
    },
    {
      index: 3,
      text: 'Ask one curious question about each phrase before moving to the next sentence.',
      start_seconds: 15.9,
      end_seconds: 21.4,
    },
  ],
  'my-standup-notes': [
    {
      index: 0,
      text: 'Yesterday I finished the observer tests and merged the API contract updates.',
      start_seconds: 0,
      end_seconds: 5.1,
    },
    {
      index: 1,
      text: 'Today I am wiring the player state machine and testing cloze mode.',
      start_seconds: 5.1,
      end_seconds: 10.0,
    },
    {
      index: 2,
      text: 'No blockers right now, though I will sync with backend before Friday demo.',
      start_seconds: 10.0,
      end_seconds: 15.3,
    },
  ],
}

export function buildMockSentencesForLesson(
  lessonId: string,
  title: string,
): SentenceResponseDto[] {
  const predefined = SAMPLE_SCRIPTS_BY_LESSON_ID[lessonId]
  if (predefined) {
    return predefined.map((sentence) => ({ ...sentence }))
  }
  return [
    {
      index: 0,
      text: `Welcome to "${title}". Listen carefully and type each phrase at your own pace.`,
      start_seconds: 0,
      end_seconds: 6.2,
    },
    {
      index: 1,
      text: 'Notice how natural speakers link words together across short pauses.',
      start_seconds: 6.2,
      end_seconds: 11.8,
    },
    {
      index: 2,
      text: 'Replay the sentence whenever you need to catch subtle articles or endings.',
      start_seconds: 11.8,
      end_seconds: 17.5,
    },
  ]
}
