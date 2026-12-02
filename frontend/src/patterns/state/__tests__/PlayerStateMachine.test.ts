import { describe, expect, it, vi } from 'vitest'
import {
  ATTEMPT_STATUS,
  PRACTICE_MODES,
  SCORING_STRATEGIES,
  type SentenceScoreResult,
} from '@/types'
import {
  PLAYER_STATES,
  PlayerContext,
  type PracticeSentence,
} from '../index'

const SAMPLE_SENTENCES: PracticeSentence[] = [
  {
    index: 0,
    text: 'Morning! Could I grab a flat white?',
    startSeconds: 0,
    endSeconds: 4.5,
    clozeIndexes: [],
  },
  {
    index: 1,
    text: 'Would you like an extra shot?',
    startSeconds: 4.5,
    endSeconds: 9.0,
    clozeIndexes: [],
  },
]

function makeScoreResult(
  sentenceIndex: number,
  status: (typeof ATTEMPT_STATUS)[keyof typeof ATTEMPT_STATUS] = ATTEMPT_STATUS.SUBMITTED,
): SentenceScoreResult {
  return {
    attemptId: `att-${sentenceIndex}`,
    lessonId: 'daily-coffee-talk',
    sentenceIndex,
    strategy: SCORING_STRATEGIES.WORD_BY_WORD,
    mode: PRACTICE_MODES.FULL,
    status,
    score: status === ATTEMPT_STATUS.SKIPPED ? 0 : 0.9,
    scorePercent: status === ATTEMPT_STATUS.SKIPPED ? 0 : 90,
    userInput: status === ATTEMPT_STATUS.SKIPPED ? '' : 'sample input',
    wordDiff: [],
    errorSummary: { wrong: 0, missing: 0, extra: 0 },
    details: {},
    clozeIndexes: [],
    hintsUsed: 0,
    createdAt: '2026-12-01T12:00:00Z',
  }
}

describe('PlayerStateMachine (Design Pattern #14 — GoF State Pattern)', () => {
  it('completes the full 5-state lifecycle across 2 sentences and restarts cleanly', () => {
    const ctx = new PlayerContext({ sentences: SAMPLE_SENTENCES })

    // 1. IdleState
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.IDLE)
    expect(ctx.getSnapshot().stateClassName).toBe('IdleState')
    expect(ctx.getUiPermissions()).toEqual({
      canPlay: true,
      canPause: false,
      canReplay: false,
      canTypeInput: false,
      canSubmit: false,
      canUseHint: false,
      canSkip: false,
      canPrevSentence: false,
      canNextSentence: false,
      canRetrySentence: false,
      canRestartLesson: false,
      showFeedbackDiff: false,
      showLessonSummary: false,
    })

    // 2. Idle -> PlayingSentence
    ctx.play()
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.PLAYING_SENTENCE)
    expect(ctx.getUiPermissions()).toMatchObject({
      canPlay: false,
      canPause: true,
      canReplay: true,
      canTypeInput: true,
      canSubmit: false,
      canSkip: false,
    })

    // 3. PlayingSentence -> WaitingInput on audio end
    ctx.onAudioEnded()
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.WAITING_INPUT)
    expect(ctx.getUiPermissions()).toMatchObject({
      canPlay: true,
      canPause: false,
      canReplay: true,
      canTypeInput: true,
      canSubmit: false,
      canUseHint: true,
      canSkip: true,
    })

    // Typing unlocks canSubmit
    ctx.typeInput('Morning could I grab a flat white')
    expect(ctx.getUiPermissions().canSubmit).toBe(true)

    // 4. WaitingInput -> Reviewing on submit
    const result0 = makeScoreResult(0)
    ctx.submitAnswer(result0)
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.REVIEWING)
    expect(ctx.getSnapshot().currentResult).toEqual(result0)
    expect(ctx.getUiPermissions()).toEqual({
      canPlay: false,
      canPause: false,
      canReplay: false,
      canTypeInput: false,
      canSubmit: false,
      canUseHint: false,
      canSkip: false,
      canPrevSentence: false,
      canNextSentence: true,
      canRetrySentence: true,
      canRestartLesson: false,
      showFeedbackDiff: true,
      showLessonSummary: false,
    })

    // 5. Reviewing -> PlayingSentence (next sentence)
    ctx.nextSentence()
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.PLAYING_SENTENCE)
    expect(ctx.getSnapshot().currentIndex).toBe(1)
    expect(ctx.getSnapshot().currentInput).toBe('')
    expect(ctx.getSnapshot().currentResult).toBeNull()
    expect(ctx.getUiPermissions().canPrevSentence).toBe(true)

    // Pause -> WaitingInput -> Skip -> Reviewing
    ctx.pause()
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.WAITING_INPUT)
    const skipResult1 = makeScoreResult(1, ATTEMPT_STATUS.SKIPPED)
    ctx.skipSentence(skipResult1)
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.REVIEWING)

    // 6. Reviewing (last sentence) -> FinishedState
    ctx.nextSentence()
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.FINISHED)
    expect(ctx.getSnapshot().stateClassName).toBe('FinishedState')
    expect(ctx.getUiPermissions()).toEqual({
      canPlay: false,
      canPause: false,
      canReplay: false,
      canTypeInput: false,
      canSubmit: false,
      canUseHint: false,
      canSkip: false,
      canPrevSentence: false,
      canNextSentence: false,
      canRetrySentence: false,
      canRestartLesson: true,
      showFeedbackDiff: false,
      showLessonSummary: true,
    })

    // 7. Finished -> Idle on restartLesson
    ctx.restartLesson()
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.IDLE)
    expect(ctx.getSnapshot().currentIndex).toBe(0)
    expect(ctx.getSnapshot().resultsByIndex).toEqual({})
    expect(ctx.getSnapshot().hintsByIndex).toEqual({})
    expect(ctx.getSnapshot().currentInput).toBe('')
  })

  it('handles replay vs lossless play resume in PlayingSentence and WaitingInput without losing typed draft', () => {
    const ctx = new PlayerContext({ sentences: SAMPLE_SENTENCES })
    ctx.play()
    const nonceBefore = ctx.getSnapshot().replayNonce
    ctx.typeInput('Morning')
    ctx.replay()

    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.PLAYING_SENTENCE)
    expect(ctx.getSnapshot().replayNonce).toBe(nonceBefore + 1)
    expect(ctx.getSnapshot().currentInput).toBe('Morning')

    // Pause -> Play resumes without incrementing replayNonce
    ctx.pause()
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.WAITING_INPUT)
    const nonceBeforeResume = ctx.getSnapshot().replayNonce
    ctx.play()
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.PLAYING_SENTENCE)
    expect(ctx.getSnapshot().replayNonce).toBe(nonceBeforeResume)
    expect(ctx.getSnapshot().currentInput).toBe('Morning')

    ctx.onAudioEnded()
    ctx.replay()
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.PLAYING_SENTENCE)
    expect(ctx.getSnapshot().replayNonce).toBe(nonceBefore + 2)
    expect(ctx.getSnapshot().currentInput).toBe('Morning')
  })

  it('transitions Reviewing -> WaitingInput on retrySentence and clears currentResult', () => {
    const ctx = new PlayerContext({ sentences: SAMPLE_SENTENCES })
    ctx.play()
    ctx.onAudioEnded()
    ctx.typeInput('test')
    ctx.submitAnswer(makeScoreResult(0))
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.REVIEWING)

    ctx.retrySentence()
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.WAITING_INPUT)
    expect(ctx.getSnapshot().currentIndex).toBe(0)
    expect(ctx.getSnapshot().currentResult).toBeNull()
  })

  it('navigates prevSentence and jumpToSentence while ignoring out-of-bounds indexes', () => {
    const ctx = new PlayerContext({ sentences: SAMPLE_SENTENCES })

    // At index 0, prevSentence is a no-op
    ctx.prevSentence()
    expect(ctx.getSnapshot().currentIndex).toBe(0)

    // Out-of-bounds jumpToSentence is ignored
    ctx.jumpToSentence(-1)
    ctx.jumpToSentence(99)
    expect(ctx.getSnapshot().currentIndex).toBe(0)
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.IDLE)

    // Valid jump from Idle stays Idle
    ctx.jumpToSentence(1)
    expect(ctx.getSnapshot().currentIndex).toBe(1)
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.IDLE)

    // Start playing sentence 1, then prevSentence moves back to 0 in PlayingSentence
    ctx.play()
    ctx.onAudioEnded()
    ctx.prevSentence()
    expect(ctx.getSnapshot().currentIndex).toBe(0)
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.PLAYING_SENTENCE)

    // Valid jump while playing resets cleanly to Idle on target sentence
    ctx.jumpToSentence(1)
    expect(ctx.getSnapshot().currentIndex).toBe(1)
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.IDLE)

    // Jumping to the already-active sentence is a no-op and preserves draft & state
    ctx.play()
    ctx.pause()
    ctx.typeInput('in progress draft')
    ctx.jumpToSentence(1)
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.WAITING_INPUT)
    expect(ctx.getSnapshot().currentInput).toBe('in progress draft')
  })

  it('[Review Focus #1] stays safely in IdleState with canPlay: false for empty lessons', () => {
    const ctx = new PlayerContext({ sentences: [] })

    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.IDLE)
    expect(ctx.getSnapshot().currentSentence).toBeNull()
    expect(ctx.getUiPermissions().canPlay).toBe(false)

    ctx.play()
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.IDLE)
  })

  it('[Review Focus #5] strictly rejects illegal transitions in every state and caps hints at 3', () => {
    const ctx = new PlayerContext({ sentences: SAMPLE_SENTENCES })
    const result0 = makeScoreResult(0)

    // Idle rejects non-idle actions
    ctx.pause()
    ctx.onAudioEnded()
    ctx.submitAnswer(result0)
    ctx.skipSentence(result0)
    ctx.nextSentence()
    ctx.retrySentence()
    ctx.restartLesson()
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.IDLE)

    // PlayingSentence rejects submit/skip/next/retry/restart
    ctx.play()
    ctx.submitAnswer(result0)
    ctx.skipSentence(result0)
    ctx.nextSentence()
    ctx.retrySentence()
    ctx.restartLesson()
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.PLAYING_SENTENCE)

    // WaitingInput rejects empty submit, next, retry, restart; disables canUseHint after 3 hints
    ctx.onAudioEnded()
    ctx.typeInput('   ')
    ctx.submitAnswer(result0)
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.WAITING_INPUT)
    ctx.nextSentence()
    ctx.retrySentence()
    ctx.restartLesson()
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.WAITING_INPUT)

    ctx.recordHint({ level: 1, text: '6 words', hintsUsed: 1 })
    ctx.recordHint({ level: 2, text: 'm******', hintsUsed: 2 })
    expect(ctx.getUiPermissions().canUseHint).toBe(true)
    ctx.recordHint({ level: 3, text: 'morning', hintsUsed: 3 })
    expect(ctx.getUiPermissions().canUseHint).toBe(false)

    // Reviewing rejects play/pause/replay/submit/skip/restart
    ctx.typeInput('morning')
    ctx.submitAnswer(result0)
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.REVIEWING)
    ctx.play()
    ctx.pause()
    ctx.replay()
    ctx.submitAnswer(result0)
    ctx.skipSentence(result0)
    ctx.restartLesson()
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.REVIEWING)

    // Finished rejects play/pause/submit/next/prev/jump
    ctx.jumpToSentence(1)
    ctx.play()
    ctx.onAudioEnded()
    ctx.skipSentence(makeScoreResult(1, ATTEMPT_STATUS.SKIPPED))
    ctx.nextSentence()
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.FINISHED)

    ctx.play()
    ctx.pause()
    ctx.submitAnswer(result0)
    ctx.nextSentence()
    ctx.prevSentence()
    ctx.jumpToSentence(0)
    expect(ctx.getSnapshot().stateName).toBe(PLAYER_STATES.FINISHED)
  })

  it('caches snapshot references between mutations and notifies subscribers once per action', () => {
    const ctx = new PlayerContext({ sentences: SAMPLE_SENTENCES })
    const listener = vi.fn()
    const unsubscribe = ctx.subscribe(listener)

    const snap1 = ctx.getSnapshot()
    const snap2 = ctx.getSnapshot()
    expect(snap1).toBe(snap2)

    ctx.play()
    expect(listener).toHaveBeenCalledTimes(1)
    expect(ctx.getSnapshot()).not.toBe(snap1)

    unsubscribe()
    ctx.onAudioEnded()
    expect(listener).toHaveBeenCalledTimes(1)
  })
})
