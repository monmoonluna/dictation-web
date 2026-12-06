import { describe, expect, it } from 'vitest'
import {
  ATTEMPT_STATUS,
  PRACTICE_DIFFICULTIES,
  PRACTICE_MODES,
  SCORING_STRATEGIES,
  WORD_DIFF_STATUS,
  type HintResponseDto,
  type LessonAttemptsResponseDto,
  type SessionResultResponseDto,
  type SkipSentenceResponseDto,
  type StartSessionResponseDto,
  type StrategiesResponseDto,
  type SubmitAttemptResponseDto,
} from '@/types'
import { MockHttpClient } from '../MockHttpClient'
import {
  alignWords,
  buildMockHint,
  computeClozeIndexes,
  createSilentWavBlob,
  extractDisplayWordTokens,
  normalizeTokens,
  scoreAttempt,
} from '../mockPracticeEngine'

describe('mockPracticeEngine', () => {
  it('normalizes tokens with backend TextNormalizer parity (contractions, curly apostrophes, decimals, and Unicode letters)', () => {
    expect(
      normalizeTokens("I don't visit café at 3.5pm — it’s great in 2026!"),
    ).toEqual([
      'i',
      'do',
      'not',
      'visit',
      'café',
      'at',
      '3.5pm',
      'it',
      'is',
      'great',
      'in',
      '2026',
    ])
    expect(normalizeTokens('   ...   ')).toEqual([])
  })

  it('normalizes NFD and NFC strings identically and preserves attached combining marks', () => {
    const nfc = 'Tôi đi chợ mua cá.'.normalize('NFC')
    const nfd = 'Tôi đi chợ mua cá.'.normalize('NFD')

    expect(nfc).not.toBe(nfd)
    expect(normalizeTokens(nfd)).toEqual(['tôi', 'đi', 'chợ', 'mua', 'cá'])
    expect(normalizeTokens(nfd)).toEqual(normalizeTokens(nfc))

    const werResult = scoreAttempt(nfd, nfc, SCORING_STRATEGIES.WER)
    expect(werResult.scorePercent).toBe(100)
    expect(scoreAttempt(nfd, nfc, SCORING_STRATEGIES.WORD_BY_WORD).scorePercent).toBe(100)
    expect(scoreAttempt(nfd, nfc, SCORING_STRATEGIES.EXACT_MATCH).scorePercent).toBe(100)

    const cafeNfd = 'Visit café today!'.normalize('NFD')
    const cafeNfc = 'Visit café today!'.normalize('NFC')
    expect(normalizeTokens(cafeNfd)).toEqual(normalizeTokens(cafeNfc))
    expect(scoreAttempt(cafeNfd, cafeNfc, SCORING_STRATEGIES.WER).scorePercent).toBe(100)

    // Non-precomposed combining marks stay attached to word bases
    expect(normalizeTokens('हिन्दी भाषा.')).toEqual(['हिन्दी', 'भाषा'])
    expect(normalizeTokens("हिन्दी's 'quoted' x\u0301'y")).toEqual([
      "हिन्दी's",
      'quoted',
      "x\u0301'y",
    ])

    // Orphan combining marks and emoji variation selectors are dropped; keycaps stay attached
    expect(normalizeTokens('I ❤️ you')).toEqual(['i', 'you'])
    expect(normalizeTokens('a \u0301 b')).toEqual(['a', 'b'])
    expect(normalizeTokens('1️⃣')).toEqual(['1\ufe0f\u20e3'])
  })

  it('computes deterministic cloze blank indexes matching Member D difficulty steps', () => {
    const tokens = ['one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight']

    expect(computeClozeIndexes(tokens, PRACTICE_MODES.FULL)).toEqual([])
    expect(
      computeClozeIndexes(tokens, PRACTICE_MODES.CLOZE, PRACTICE_DIFFICULTIES.EASY),
    ).toEqual([1, 5])
    expect(
      computeClozeIndexes(tokens, PRACTICE_MODES.CLOZE, PRACTICE_DIFFICULTIES.NORMAL),
    ).toEqual([1, 4, 7])
    expect(
      computeClozeIndexes(tokens, PRACTICE_MODES.CLOZE, PRACTICE_DIFFICULTIES.HARD),
    ).toEqual([1, 3, 5, 7])
    expect(
      computeClozeIndexes(['solo'], PRACTICE_MODES.CLOZE, PRACTICE_DIFFICULTIES.NORMAL),
    ).toEqual([0])

    // Display word tokens keep contractions and hyphens aligned 1:1 with Cloze UI slots
    const displayTokens = extractDisplayWordTokens("It's screen-free today!")
    expect(displayTokens).toEqual(["It's", 'screen-free', 'today!'])
    // Punctuation-only tokens consume an index, matching backend `text.split()`
    expect(extractDisplayWordTokens('Rock & roll is here')).toEqual([
      'Rock',
      '&',
      'roll',
      'is',
      'here',
    ])
    expect(
      computeClozeIndexes(
        extractDisplayWordTokens("It's"),
        PRACTICE_MODES.CLOZE,
        PRACTICE_DIFFICULTIES.NORMAL,
      ),
    ).toEqual([0])

    // Never targets punctuation-only raw tokens while keeping raw-token coordinates
    const dashTokens = extractDisplayWordTokens('He -- spoke')
    expect(
      computeClozeIndexes(dashTokens, PRACTICE_MODES.CLOZE, PRACTICE_DIFFICULTIES.HARD),
    ).toEqual([2])
    expect(
      computeClozeIndexes(
        extractDisplayWordTokens('--- ...'),
        PRACTICE_MODES.CLOZE,
        PRACTICE_DIFFICULTIES.NORMAL,
      ),
    ).toEqual([])
  })

  it('aligns words and scores exact matches, wrong words, missing words, and extra words', () => {
    const perfect = scoreAttempt(
      'Good morning, London!',
      'good morning london',
      SCORING_STRATEGIES.WORD_BY_WORD,
    )
    expect(perfect.score).toBe(1)
    expect(perfect.scorePercent).toBe(100)
    expect(perfect.errorSummary).toEqual({
      correct: 3,
      wrong: 0,
      missing: 0,
      extra: 0,
    })
    expect(perfect.wordDiff.every((d) => d.op === WORD_DIFF_STATUS.CORRECT)).toBe(
      true,
    )

    const diff = alignWords('I would like a flat white', 'I want like flat white please')
    expect(diff.some((d) => d.op === WORD_DIFF_STATUS.WRONG)).toBe(true)
    expect(diff.some((d) => d.op === WORD_DIFF_STATUS.MISSING)).toBe(true)
    expect(diff.some((d) => d.op === WORD_DIFF_STATUS.EXTRA)).toBe(true)

    const exactMismatch = scoreAttempt(
      'I would like a coffee',
      'I would like coffee',
      SCORING_STRATEGIES.EXACT_MATCH,
    )
    expect(exactMismatch.score).toBe(0)
    expect(exactMismatch.details).toEqual({ exact: 0 })

    const wordByWordPartial = scoreAttempt(
      'I would like a coffee',
      'I would like coffee',
      SCORING_STRATEGIES.WORD_BY_WORD,
    )
    expect(wordByWordPartial.score).toBeGreaterThan(0.5)
    expect(wordByWordPartial.score).toBeLessThan(1)
    expect(wordByWordPartial.details).toEqual({
      correct: 4,
      wrong: 0,
      missing: 1,
      extra: 0,
    })

    const werScore = scoreAttempt(
      'I would like a coffee',
      'I would like coffee',
      SCORING_STRATEGIES.WER,
    )
    expect(werScore.score).toBeCloseTo(0.8, 2)
    expect(werScore.details).toMatchObject({
      substitutions: 0,
      deletions: 1,
      insertions: 0,
      reference_words: 5,
    })

    const levScore = scoreAttempt(
      'coffee',
      'coffe',
      SCORING_STRATEGIES.LEVENSHTEIN,
    )
    expect(levScore.score).toBeGreaterThan(0.8)
    expect(levScore.score).toBeLessThan(1)
    expect(levScore.details).toEqual({ distance: 1, max_length: 6 })
  })

  it('matches backend empty-input boundary scores across all 4 strategies', () => {
    for (const strategy of [
      SCORING_STRATEGIES.EXACT_MATCH,
      SCORING_STRATEGIES.LEVENSHTEIN,
      SCORING_STRATEGIES.WER,
      SCORING_STRATEGIES.WORD_BY_WORD,
    ]) {
      const bothEmpty = scoreAttempt('', '', strategy)
      expect(bothEmpty.score).toBe(1)
    }

    const werEmptyRef = scoreAttempt('', 'extra words', SCORING_STRATEGIES.WER)
    expect(werEmptyRef.score).toBe(0)
    expect(werEmptyRef.details).toEqual({
      wer: 1,
      substitutions: 0,
      deletions: 0,
      insertions: 2,
      reference_words: 0,
    })
  })

  it('generates 3 progressive hint levels matching Member D HintService semantics', () => {
    const ref = 'Welcome to London today.'
    expect(buildMockHint(ref, '', 1, 1)).toEqual({
      level: 1,
      text: '4 words',
      hints_used: 1,
    })
    expect(buildMockHint(ref, '', 2, 2)).toEqual({
      level: 2,
      text: 'w****** t* l***** t****',
      hints_used: 2,
    })
    expect(buildMockHint(ref, 'welcome to', 3, 3)).toEqual({
      level: 3,
      text: 'london',
      hints_used: 3,
    })
  })

  it('creates a valid minimal RIFF/WAVE silent audio Blob', () => {
    const blob = createSilentWavBlob(0.1)
    expect(blob).toBeInstanceOf(Blob)
    expect(blob.type).toBe('audio/wav')
    expect(blob.size).toBeGreaterThan(44)
  })
})

describe('MockHttpClient practice & media routes', () => {
  it('supports full practice session lifecycle and protected media blob route', async () => {
    const client = new MockHttpClient({ latencyMs: 0 })

    const strategies = await client.get<StrategiesResponseDto>('/practice/strategies')
    expect(strategies.default).toBe(SCORING_STRATEGIES.WORD_BY_WORD)
    expect(strategies.strategies).toContain(SCORING_STRATEGIES.EXACT_MATCH)
    expect(strategies.strategies).toContain(SCORING_STRATEGIES.WER)

    const session = await client.post<StartSessionResponseDto>('/practice/sessions', {
      lesson_id: 'daily-coffee-talk',
      mode: PRACTICE_MODES.CLOZE,
      strategy: SCORING_STRATEGIES.WORD_BY_WORD,
      difficulty: PRACTICE_DIFFICULTIES.NORMAL,
    })
    expect(session.session_id).toBeTruthy()
    expect(session.sentences.length).toBeGreaterThanOrEqual(3)
    expect(session.sentences[0]?.cloze_indexes?.length).toBeGreaterThan(0)

    const hint = await client.get<HintResponseDto>(
      `/practice/sessions/${session.session_id}/hint`,
      { query: { sentence_index: 0, level: 1 } },
    )
    expect(hint.level).toBe(1)
    expect(hint.text).toMatch(/\d+ words/)
    expect(hint.hints_used).toBe(1)

    const attempt = await client.post<SubmitAttemptResponseDto>(
      `/practice/sessions/${session.session_id}/attempts`,
      { sentence_index: 0, typed_text: 'wrong answer' },
    )
    expect(attempt.status).toBe(ATTEMPT_STATUS.SUBMITTED)
    expect(attempt.sentence_index).toBe(0)
    expect(attempt.hints_used).toBe(1)
    expect(attempt.word_diff?.length).toBeGreaterThan(0)

    const skipped = await client.post<SkipSentenceResponseDto>(
      `/practice/sessions/${session.session_id}/skip`,
      { sentence_index: 1 },
    )
    expect(skipped.status).toBe(ATTEMPT_STATUS.SKIPPED)
    expect(skipped.score).toBe(0)

    const summary = await client.post<SessionResultResponseDto>(
      `/practice/sessions/${session.session_id}/finish`,
    )
    expect(summary.session_id).toBe(session.session_id)
    expect(summary.finished_at).toBeTruthy()
    expect(summary.sentences.length).toBe(session.sentences.length)

    const attemptsList = await client.get<LessonAttemptsResponseDto>(
      '/lessons/daily-coffee-talk/attempts',
    )
    expect(attemptsList.lesson_id).toBe('daily-coffee-talk')
    expect(attemptsList.attempts.length).toBe(2)

    const mediaBlob = await client.get<Blob>('/lessons/daily-coffee-talk/media', {
      responseType: 'blob',
    })
    expect(mediaBlob).toBeInstanceOf(Blob)
    expect(mediaBlob.type).toBe('audio/wav')
  })
})
