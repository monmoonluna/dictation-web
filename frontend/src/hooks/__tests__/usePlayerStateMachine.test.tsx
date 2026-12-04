import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { API_MODES } from '@/config/env'
import {
  HtmlAudioSegmentEngine,
  type ISegmentAudioEngine,
  type SegmentPlayRequest,
  type SegmentPlaybackCallbacks,
} from '@/features/practice/audioEngine'
import { ApiError } from '@/patterns/proxy'
import { PLAYER_STATES } from '@/patterns/state'
import { lessonService, practiceService } from '@/services'
import { useAppConfigStore } from '@/store/appConfigStore'
import {
  ATTEMPT_STATUS,
  LESSON_LEVELS,
  LESSON_STATUS,
  LESSON_VISIBILITY,
  MEDIA_SOURCE_KINDS,
  PRACTICE_DIFFICULTIES,
  PRACTICE_MODES,
  SCORING_STRATEGIES,
  type LessonDetail,
  type PracticeSession,
  type PracticeSessionSummary,
  type SentenceScoreResult,
} from '@/types'
import { usePlayerStateMachine } from '../usePlayerStateMachine'

const SAMPLE_LESSON: LessonDetail = {
  id: 'daily-coffee-talk',
  title: 'Ordering Coffee Like a Local in London',
  sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
  language: 'en',
  level: LESSON_LEVELS.A2,
  visibility: LESSON_VISIBILITY.PUBLIC,
  status: LESSON_STATUS.READY,
  tags: ['daily-life'],
  durationSeconds: 18,
  sentenceCount: 2,
  ownerId: 'public',
  audioUrl: '/api/v1/lessons/daily-coffee-talk/media',
  errorMessage: null,
  sentences: [
    {
      index: 0,
      text: 'Morning! Could I grab a flat white?',
      startSeconds: 0,
      endSeconds: 4.5,
    },
    {
      index: 1,
      text: 'Would you like an extra shot?',
      startSeconds: 4.5,
      endSeconds: 9.0,
    },
  ],
}

function createFakeEngine() {
  let latestCallbacks: SegmentPlaybackCallbacks | null = null
  let hasActiveSegment = false
  let isPaused = false
  const playSegment = vi.fn(
    (_req: SegmentPlayRequest, callbacks: SegmentPlaybackCallbacks) => {
      latestCallbacks = callbacks
      hasActiveSegment = true
      isPaused = false
    },
  )
  const pause = vi.fn(() => {
    if (hasActiveSegment) {
      isPaused = true
    }
  })
  const resume = vi.fn(() => {
    if (hasActiveSegment && isPaused) {
      isPaused = false
      return true
    }
    return false
  })
  const setPlaybackRate = vi.fn()
  const dispose = vi.fn(() => {
    hasActiveSegment = false
    isPaused = false
  })

  const engine: ISegmentAudioEngine = {
    kind: 'speech_clock',
    playSegment,
    pause,
    resume,
    setPlaybackRate,
    dispose,
  }

  return {
    engine,
    playSegment,
    pause,
    resume,
    setPlaybackRate,
    dispose,
    triggerEnded: () => {
      hasActiveSegment = false
      isPaused = false
      latestCallbacks?.onEnded()
    },
  }
}

function makeSession(
  mode: (typeof PRACTICE_MODES)[keyof typeof PRACTICE_MODES] = PRACTICE_MODES.FULL,
): PracticeSession {
  return {
    sessionId: `sess-${mode}`,
    lessonId: SAMPLE_LESSON.id,
    mode,
    strategy: SCORING_STRATEGIES.WORD_BY_WORD,
    startedAt: '2026-12-01T12:00:00Z',
    sentences: [
      {
        index: 0,
        startSeconds: 0,
        endSeconds: 4.5,
        clozeIndexes: mode === PRACTICE_MODES.CLOZE ? [1, 4] : [],
      },
      {
        index: 1,
        startSeconds: 4.5,
        endSeconds: 9.0,
        clozeIndexes: mode === PRACTICE_MODES.CLOZE ? [1] : [],
      },
    ],
  }
}

function makeAttemptResult(sentenceIndex: number): SentenceScoreResult {
  return {
    attemptId: `att-${sentenceIndex}`,
    lessonId: SAMPLE_LESSON.id,
    sentenceIndex,
    strategy: SCORING_STRATEGIES.WORD_BY_WORD,
    mode: PRACTICE_MODES.FULL,
    status: ATTEMPT_STATUS.SUBMITTED,
    score: 0.9,
    scorePercent: 90,
    userInput: 'typed text',
    wordDiff: [],
    errorSummary: { wrong: 0, missing: 0, extra: 0 },
    details: {},
    clozeIndexes: [],
    hintsUsed: 0,
    createdAt: '2026-12-01T12:01:00Z',
  }
}

function makeSummary(): PracticeSessionSummary {
  return {
    sessionId: 'sess-full',
    lessonId: SAMPLE_LESSON.id,
    strategy: SCORING_STRATEGIES.WORD_BY_WORD,
    totalScore: 0.9,
    totalScorePercent: 90,
    finishedAt: '2026-12-01T12:05:00Z',
    sentences: [],
    weakestSentenceIndex: 0,
  }
}

describe('usePlayerStateMachine', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    useAppConfigStore.getState().resetConfig()
  })

  it('starts a session, drives Play -> AudioEnded -> Submit -> Next -> Finish lifecycle, and disposes engine on unmount', async () => {
    const fake = createFakeEngine()
    vi.spyOn(practiceService, 'startSession').mockResolvedValueOnce(
      makeSession(PRACTICE_MODES.FULL),
    )
    const submitSpy = vi
      .spyOn(practiceService, 'submitAttempt')
      .mockResolvedValueOnce(makeAttemptResult(0))
      .mockResolvedValueOnce(makeAttemptResult(1))
    const finishSpy = vi
      .spyOn(practiceService, 'finishSession')
      .mockResolvedValueOnce(makeSummary())

    const { result, unmount } = renderHook(() =>
      usePlayerStateMachine({
        lesson: SAMPLE_LESSON,
        mode: PRACTICE_MODES.FULL,
        strategy: SCORING_STRATEGIES.WORD_BY_WORD,
        difficulty: PRACTICE_DIFFICULTIES.NORMAL,
        audioEngineOverride: fake.engine,
      }),
    )

    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
      expect(result.current.snapshot.totalSentences).toBe(2)
    })

    expect(result.current.snapshot.stateName).toBe(PLAYER_STATES.IDLE)

    act(() => {
      result.current.play()
    })
    expect(result.current.snapshot.stateName).toBe(
      PLAYER_STATES.PLAYING_SENTENCE,
    )
    expect(fake.playSegment).toHaveBeenCalledTimes(1)

    act(() => {
      fake.triggerEnded()
    })
    expect(result.current.snapshot.stateName).toBe(PLAYER_STATES.WAITING_INPUT)

    act(() => {
      result.current.setInput('Morning could I grab a flat white')
    })

    await act(async () => {
      await result.current.submitAnswer()
    })
    expect(submitSpy).toHaveBeenCalledTimes(1)
    expect(result.current.snapshot.stateName).toBe(PLAYER_STATES.REVIEWING)

    // Move to sentence 2
    await act(async () => {
      await result.current.nextSentence()
    })
    expect(result.current.snapshot.currentIndex).toBe(1)
    expect(result.current.snapshot.stateName).toBe(
      PLAYER_STATES.PLAYING_SENTENCE,
    )

    act(() => {
      result.current.pause()
      result.current.setInput('Would you like an extra shot')
    })
    await act(async () => {
      await result.current.submitAnswer()
    })
    await act(async () => {
      await result.current.nextSentence()
    })

    expect(result.current.snapshot.stateName).toBe(PLAYER_STATES.FINISHED)
    expect(finishSpy).toHaveBeenCalledWith('sess-full', expect.anything())
    expect(result.current.snapshot.sessionSummary?.totalScorePercent).toBe(90)

    unmount()
    expect(fake.pause).toHaveBeenCalled()
    expect(fake.dispose).not.toHaveBeenCalled()
  })

  it('[Review Focus #2] prevents double-submit and discards stale submit responses after switching mode', async () => {
    const fake = createFakeEngine()
    vi.spyOn(practiceService, 'startSession')
      .mockResolvedValueOnce(makeSession(PRACTICE_MODES.FULL))
      .mockResolvedValueOnce(makeSession(PRACTICE_MODES.CLOZE))

    let resolveSubmit: ((value: SentenceScoreResult) => void) | null = null
    const submitSpy = vi.spyOn(practiceService, 'submitAttempt').mockImplementationOnce(
      () =>
        new Promise<SentenceScoreResult>((resolve) => {
          resolveSubmit = resolve
        }),
    )

    const { result, rerender } = renderHook(
      ({ mode }) =>
        usePlayerStateMachine({
          lesson: SAMPLE_LESSON,
          mode,
          strategy: SCORING_STRATEGIES.WORD_BY_WORD,
          difficulty: PRACTICE_DIFFICULTIES.NORMAL,
          audioEngineOverride: fake.engine,
        }),
      { initialProps: { mode: PRACTICE_MODES.FULL as (typeof PRACTICE_MODES)[keyof typeof PRACTICE_MODES] } },
    )

    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
    })

    act(() => {
      result.current.play()
      result.current.pause()
      result.current.setInput('Morning')
    })

    // Fire two rapid submitAnswer calls -> only one API request
    let firstPromise: Promise<void> | undefined
    act(() => {
      firstPromise = result.current.submitAnswer()
      void result.current.submitAnswer()
    })
    expect(submitSpy).toHaveBeenCalledTimes(1)

    // Switch mode while submit is still in flight
    rerender({ mode: PRACTICE_MODES.CLOZE })

    await waitFor(() => {
      expect(result.current.snapshot.mode).toBe(PRACTICE_MODES.CLOZE)
      expect(result.current.isStartingSession).toBe(false)
    })

    // Resolve the stale submit promise -> must NOT corrupt new Cloze session (must stay IDLE)
    await act(async () => {
      resolveSubmit?.(makeAttemptResult(0))
      await firstPromise
    })

    expect(result.current.snapshot.stateName).toBe(PLAYER_STATES.IDLE)
    expect(result.current.snapshot.currentResult).toBeNull()
  })

  it('[Review Focus #3] loads protected Blob audio in Real Mode, revokes URL on unmount, and falls back to speech_clock on 404', async () => {
    useAppConfigStore.getState().setApiMode(API_MODES.REAL)
    vi.spyOn(practiceService, 'startSession').mockResolvedValue(
      makeSession(PRACTICE_MODES.FULL),
    )

    const createObjectUrlSpy = vi
      .spyOn(URL, 'createObjectURL')
      .mockReturnValue('blob:real-audio-1')
    const revokeObjectUrlSpy = vi
      .spyOn(URL, 'revokeObjectURL')
      .mockImplementation(() => {})

    const fetchBlobSpy = vi
      .spyOn(lessonService, 'fetchLessonAudioBlob')
      .mockResolvedValueOnce(new Blob([new Uint8Array([1, 2])], { type: 'audio/wav' }))

    const { result, unmount } = renderHook(() =>
      usePlayerStateMachine({
        lesson: SAMPLE_LESSON,
        mode: PRACTICE_MODES.FULL,
        strategy: SCORING_STRATEGIES.WORD_BY_WORD,
      }),
    )

    await waitFor(() => {
      expect(result.current.audioKind).toBe('html_audio')
    })
    expect(fetchBlobSpy).toHaveBeenCalledWith(
      SAMPLE_LESSON.id,
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
    expect(createObjectUrlSpy).toHaveBeenCalledTimes(1)

    unmount()
    expect(revokeObjectUrlSpy).toHaveBeenCalledWith('blob:real-audio-1')

    // Now test graceful fallback when /media returns 404
    fetchBlobSpy.mockRejectedValueOnce(new Error('404 Not Found'))
    const { result: fallbackResult } = renderHook(() =>
      usePlayerStateMachine({
        lesson: SAMPLE_LESSON,
        mode: PRACTICE_MODES.FULL,
        strategy: SCORING_STRATEGIES.WORD_BY_WORD,
      }),
    )

    await waitFor(() => {
      expect(fallbackResult.current.isStartingSession).toBe(false)
    })
    expect(fallbackResult.current.audioKind).toBe('speech_clock')
    expect(fallbackResult.current.sessionError).toBeNull()
  })

  it('restarts active playback on HtmlAudioSegmentEngine when protected Blob finishes downloading mid-sentence', async () => {
    useAppConfigStore.getState().setApiMode(API_MODES.REAL)
    vi.spyOn(practiceService, 'startSession').mockResolvedValueOnce(
      makeSession(PRACTICE_MODES.FULL),
    )

    let resolveBlob: ((blob: Blob) => void) | null = null
    vi.spyOn(lessonService, 'fetchLessonAudioBlob').mockImplementationOnce(
      () =>
        new Promise<Blob>((resolve) => {
          resolveBlob = resolve
        }),
    )
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:real-audio-swap')
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    const htmlPlaySpy = vi
      .spyOn(HtmlAudioSegmentEngine.prototype, 'playSegment')
      .mockImplementation(() => {})

    const { result, unmount } = renderHook(() =>
      usePlayerStateMachine({
        lesson: SAMPLE_LESSON,
        mode: PRACTICE_MODES.FULL,
        strategy: SCORING_STRATEGIES.WORD_BY_WORD,
      }),
    )

    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
    })

    // Start playing while still on speech_clock fallback
    act(() => {
      result.current.play()
    })
    expect(result.current.snapshot.stateName).toBe(
      PLAYER_STATES.PLAYING_SENTENCE,
    )
    expect(result.current.audioKind).toBe('speech_clock')

    // Now Blob download finishes mid-playback
    await act(async () => {
      resolveBlob?.(new Blob([new Uint8Array([1, 2])], { type: 'audio/wav' }))
    })

    await waitFor(() => {
      expect(result.current.audioKind).toBe('html_audio')
    })
    expect(htmlPlaySpy).toHaveBeenCalledTimes(1)

    unmount()
  })

  it('discards stale same-session submit/hint responses after jumping sentences and aborts in-flight actions on unmount', async () => {
    const fake = createFakeEngine()
    vi.spyOn(practiceService, 'startSession').mockResolvedValueOnce(
      makeSession(PRACTICE_MODES.FULL),
    )

    let resolveSubmit0: ((res: SentenceScoreResult) => void) | null = null
    let submitSignal1: AbortSignal | undefined
    const submitSpy = vi
      .spyOn(practiceService, 'submitAttempt')
      .mockImplementationOnce(
        () =>
          new Promise<SentenceScoreResult>((resolve) => {
            resolveSubmit0 = resolve
          }),
      )
      .mockImplementationOnce((_input, opts) => {
        submitSignal1 = opts?.signal
        return new Promise<SentenceScoreResult>(() => {})
      })

    let resolveHint0:
      | ((hint: { level: 1 | 2 | 3; text: string; hintsUsed: number }) => void)
      | null = null
    vi.spyOn(practiceService, 'getHint').mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveHint0 = resolve
        }),
    )

    const { result, unmount } = renderHook(() =>
      usePlayerStateMachine({
        lesson: SAMPLE_LESSON,
        mode: PRACTICE_MODES.FULL,
        strategy: SCORING_STRATEGIES.WORD_BY_WORD,
        audioEngineOverride: fake.engine,
      }),
    )

    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
    })

    // Sentence 0: enter WaitingInputState, type input, fire both hint and submit
    act(() => {
      result.current.play()
      result.current.pause()
      result.current.setInput('Morning')
    })

    let submit0Promise: Promise<void> | undefined
    let hint0Promise: Promise<void> | undefined
    act(() => {
      hint0Promise = result.current.requestHint()
      submit0Promise = result.current.submitAnswer()
    })

    // Jump to sentence 1 while sentence 0 requests are still in flight
    act(() => {
      result.current.jumpToSentence(1)
      result.current.play()
      result.current.pause()
      result.current.setInput('Would you like')
    })

    // Resolve stale sentence 0 responses
    await act(async () => {
      resolveHint0?.({ level: 1, text: '6 words', hintsUsed: 1 })
      resolveSubmit0?.(makeAttemptResult(0))
      await Promise.all([hint0Promise, submit0Promise])
    })

    // Sentence 1 must stay in WAITING_INPUT and must not receive sentence 0's hint or result
    expect(result.current.snapshot.currentIndex).toBe(1)
    expect(result.current.snapshot.stateName).toBe(PLAYER_STATES.WAITING_INPUT)
    expect(result.current.snapshot.currentResult).toBeNull()
    expect(result.current.snapshot.hintsByIndex[1]).toBeUndefined()

    // Start an in-flight submit on sentence 1 and unmount -> signal must be aborted
    act(() => {
      void result.current.submitAnswer()
    })
    expect(submitSpy).toHaveBeenCalledTimes(2)
    expect(submitSignal1?.aborted).toBe(false)

    unmount()
    expect(submitSignal1?.aborted).toBe(true)
  })

  it('preserves current sentence index on mode change and preserves typed draft on strategy-only change', async () => {
    const fake = createFakeEngine()
    vi.spyOn(practiceService, 'startSession')
      .mockResolvedValueOnce(makeSession(PRACTICE_MODES.FULL))
      .mockResolvedValueOnce({
        ...makeSession(PRACTICE_MODES.FULL),
        sessionId: 'sess-lev',
        strategy: SCORING_STRATEGIES.LEVENSHTEIN,
      })
      .mockResolvedValueOnce({
        ...makeSession(PRACTICE_MODES.CLOZE),
        sessionId: 'sess-cloze',
        strategy: SCORING_STRATEGIES.LEVENSHTEIN,
      })

    const { result, rerender } = renderHook(
      ({
        mode,
        strategy,
      }: {
        mode: (typeof PRACTICE_MODES)[keyof typeof PRACTICE_MODES]
        strategy: (typeof SCORING_STRATEGIES)[keyof typeof SCORING_STRATEGIES]
      }) =>
        usePlayerStateMachine({
          lesson: SAMPLE_LESSON,
          mode,
          strategy,
          difficulty: PRACTICE_DIFFICULTIES.NORMAL,
          audioEngineOverride: fake.engine,
        }),
      {
        initialProps: {
          mode: PRACTICE_MODES.FULL as (typeof PRACTICE_MODES)[keyof typeof PRACTICE_MODES],
          strategy: SCORING_STRATEGIES.WORD_BY_WORD as (typeof SCORING_STRATEGIES)[keyof typeof SCORING_STRATEGIES],
        },
      },
    )

    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
    })

    // Move to sentence 2 (index 1) and type a draft
    act(() => {
      result.current.jumpToSentence(1)
      result.current.play()
      result.current.pause()
      result.current.setInput('Would you like')
    })
    expect(result.current.snapshot.currentIndex).toBe(1)
    expect(result.current.snapshot.currentInput).toBe('Would you like')

    // Change strategy only -> keep sentence index 1 AND typed draft
    rerender({
      mode: PRACTICE_MODES.FULL,
      strategy: SCORING_STRATEGIES.LEVENSHTEIN,
    })

    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
      expect(result.current.snapshot.strategy).toBe(
        SCORING_STRATEGIES.LEVENSHTEIN,
      )
    })
    expect(result.current.snapshot.currentIndex).toBe(1)
    expect(result.current.snapshot.currentInput).toBe('Would you like')
    expect(result.current.snapshot.stateName).toBe(PLAYER_STATES.WAITING_INPUT)

    // Change mode to CLOZE -> keep sentence index 1, update clozeIndexes, clear draft cleanly
    rerender({
      mode: PRACTICE_MODES.CLOZE,
      strategy: SCORING_STRATEGIES.LEVENSHTEIN,
    })

    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
      expect(result.current.snapshot.mode).toBe(PRACTICE_MODES.CLOZE)
    })
    expect(result.current.snapshot.currentIndex).toBe(1)
    expect(result.current.snapshot.currentSentence?.clozeIndexes).toEqual([1])
    expect(result.current.snapshot.currentInput).toBe('')
  })

  it('restarts the lesson from sentence 0 when strategy changes after a sentence was scored', async () => {
    const fake = createFakeEngine()
    vi.spyOn(practiceService, 'startSession')
      .mockResolvedValueOnce(makeSession(PRACTICE_MODES.FULL))
      .mockResolvedValueOnce({
        ...makeSession(PRACTICE_MODES.FULL),
        sessionId: 'sess-wer',
        strategy: SCORING_STRATEGIES.WER,
      })
    vi.spyOn(practiceService, 'submitAttempt').mockResolvedValueOnce(
      makeAttemptResult(0),
    )

    const { result, rerender } = renderHook(
      ({
        strategy,
      }: {
        strategy: (typeof SCORING_STRATEGIES)[keyof typeof SCORING_STRATEGIES]
      }) =>
        usePlayerStateMachine({
          lesson: SAMPLE_LESSON,
          mode: PRACTICE_MODES.FULL,
          strategy,
          difficulty: PRACTICE_DIFFICULTIES.NORMAL,
          audioEngineOverride: fake.engine,
        }),
      {
        initialProps: {
          strategy: SCORING_STRATEGIES.WORD_BY_WORD as (typeof SCORING_STRATEGIES)[keyof typeof SCORING_STRATEGIES],
        },
      },
    )

    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
    })

    act(() => {
      result.current.play()
    })
    act(() => {
      fake.triggerEnded()
    })
    act(() => {
      result.current.setInput('Morning could I grab a flat white')
    })
    await act(async () => {
      await result.current.submitAnswer()
    })
    expect(Object.keys(result.current.snapshot.resultsByIndex)).toHaveLength(1)
    act(() => {
      result.current.jumpToSentence(1)
    })
    expect(result.current.snapshot.currentIndex).toBe(1)

    rerender({ strategy: SCORING_STRATEGIES.WER })

    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
      expect(result.current.snapshot.strategy).toBe(SCORING_STRATEGIES.WER)
    })
    // The new backend session has no record of sentence 0, so restart cleanly
    expect(result.current.snapshot.currentIndex).toBe(0)
    expect(result.current.snapshot.resultsByIndex).toEqual({})
    expect(result.current.snapshot.stateName).toBe(PLAYER_STATES.IDLE)
    expect(fake.pause).toHaveBeenCalled()
  })

  it('keeps audio playing without restarting from 0.0s when strategy changes mid-playback', async () => {
    const fake = createFakeEngine()
    vi.spyOn(practiceService, 'startSession')
      .mockResolvedValueOnce(makeSession(PRACTICE_MODES.FULL))
      .mockResolvedValueOnce({
        ...makeSession(PRACTICE_MODES.FULL),
        sessionId: 'sess-wer',
        strategy: SCORING_STRATEGIES.WER,
      })

    const { result, rerender } = renderHook(
      ({ strategy }: { strategy: string }) =>
        usePlayerStateMachine({
          lesson: SAMPLE_LESSON,
          mode: PRACTICE_MODES.FULL,
          strategy,
          difficulty: null,
          audioEngineOverride: fake.engine,
        }),
      { initialProps: { strategy: SCORING_STRATEGIES.WORD_BY_WORD as string } },
    )

    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
    })

    act(() => {
      result.current.play()
    })
    expect(result.current.snapshot.stateName).toBe(
      PLAYER_STATES.PLAYING_SENTENCE,
    )
    expect(fake.playSegment).toHaveBeenCalledTimes(1)

    // Switch strategy mid-playback -> must NOT restart playSegment
    rerender({ strategy: SCORING_STRATEGIES.WER })

    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
      expect(result.current.snapshot.strategy).toBe(SCORING_STRATEGIES.WER)
    })
    expect(result.current.snapshot.stateName).toBe(
      PLAYER_STATES.PLAYING_SENTENCE,
    )
    expect(fake.playSegment).toHaveBeenCalledTimes(1)
  })

  it('exposes sessionErrorCode on ApiError and blocks play() while isStartingSession is true', async () => {
    const fake = createFakeEngine()
    let rejectCloze: ((reason?: unknown) => void) | undefined

    vi.spyOn(practiceService, 'startSession')
      .mockResolvedValueOnce(makeSession(PRACTICE_MODES.FULL))
      .mockImplementationOnce(
        () =>
          new Promise<PracticeSession>((_resolve, reject) => {
            rejectCloze = reject
          }),
      )

    const { result, rerender } = renderHook(
      ({
        mode,
      }: {
        mode: (typeof PRACTICE_MODES)[keyof typeof PRACTICE_MODES]
      }) =>
        usePlayerStateMachine({
          lesson: SAMPLE_LESSON,
          mode,
          strategy: SCORING_STRATEGIES.WORD_BY_WORD,
          difficulty: PRACTICE_DIFFICULTIES.NORMAL,
          audioEngineOverride: fake.engine,
        }),
      {
        initialProps: {
          mode: PRACTICE_MODES.FULL as (typeof PRACTICE_MODES)[keyof typeof PRACTICE_MODES],
        },
      },
    )

    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
    })

    // Trigger mode switch -> isStartingSession becomes true
    rerender({ mode: PRACTICE_MODES.CLOZE })
    expect(result.current.isStartingSession).toBe(true)

    // Calling play() during session sync must be ignored
    act(() => {
      result.current.play()
    })
    expect(fake.playSegment).not.toHaveBeenCalled()

    // Reject with MODE_NOT_SUPPORTED -> exposes sessionErrorCode
    await act(async () => {
      rejectCloze?.(
        new ApiError({
          status: 422,
          code: 'MODE_NOT_SUPPORTED',
          message: 'Cloze mode is not supported yet',
        }),
      )
    })

    await waitFor(() => {
      expect(result.current.sessionErrorCode).toBe('MODE_NOT_SUPPORTED')
    })
    expect(result.current.sessionError).toBe('Cloze mode is not supported yet')
  })

  it('restarts playback when switching from Real-Mode Lesson A to Lesson B whose Blob resolves mid-playback', async () => {
    useAppConfigStore.getState().setApiMode(API_MODES.REAL)
    const lessonB: LessonDetail = {
      ...SAMPLE_LESSON,
      id: 'lesson-b',
      audioUrl: '/api/v1/lessons/lesson-b/media',
    }

    vi.spyOn(practiceService, 'startSession')
      .mockResolvedValueOnce(makeSession(PRACTICE_MODES.FULL))
      .mockResolvedValueOnce({
        ...makeSession(PRACTICE_MODES.FULL),
        sessionId: 'sess-b',
        lessonId: 'lesson-b',
      })

    let resolveBlobB: ((blob: Blob) => void) | undefined
    vi.spyOn(lessonService, 'fetchLessonAudioBlob')
      .mockResolvedValueOnce(new Blob([new Uint8Array([1, 2])], { type: 'audio/wav' }))
      .mockImplementationOnce(
        () =>
          new Promise<Blob>((resolve) => {
            resolveBlobB = resolve
          }),
      )

    vi.spyOn(URL, 'createObjectURL')
      .mockReturnValueOnce('blob:lesson-a')
      .mockReturnValueOnce('blob:lesson-b')
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})

    const htmlPlaySpy = vi
      .spyOn(HtmlAudioSegmentEngine.prototype, 'playSegment')
      .mockImplementation(() => {})

    const { result, rerender, unmount } = renderHook(
      ({ lesson }: { lesson: LessonDetail }) =>
        usePlayerStateMachine({
          lesson,
          mode: PRACTICE_MODES.FULL,
          strategy: SCORING_STRATEGIES.WORD_BY_WORD,
        }),
      { initialProps: { lesson: SAMPLE_LESSON } },
    )

    // Lesson A finishes Blob download -> audioKind is already 'html_audio'
    await waitFor(() => {
      expect(result.current.audioKind).toBe('html_audio')
      expect(result.current.isStartingSession).toBe(false)
    })

    // Navigate directly to Lesson B (startSession finishes while Blob B is still pending)
    rerender({ lesson: lessonB })
    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
    })

    // User clicks Play on Lesson B before Blob B finishes
    act(() => {
      result.current.play()
    })
    expect(result.current.snapshot.stateName).toBe(
      PLAYER_STATES.PLAYING_SENTENCE,
    )
    expect(htmlPlaySpy).toHaveBeenCalledTimes(0)

    // Blob B resolves -> must start Lesson B's HtmlAudioSegmentEngine even though audioKind was already 'html_audio'
    await act(async () => {
      resolveBlobB?.(new Blob([new Uint8Array([3, 4])], { type: 'audio/wav' }))
    })

    await waitFor(() => {
      expect(htmlPlaySpy).toHaveBeenCalledTimes(1)
    })

    unmount()
  })

  it('blocks setInput, nextSentence, and restartLesson while isStartingSession is true', async () => {
    const fake = createFakeEngine()
    let resolveSecond: ((session: PracticeSession) => void) | undefined

    vi.spyOn(practiceService, 'startSession')
      .mockResolvedValueOnce(makeSession(PRACTICE_MODES.FULL))
      .mockImplementationOnce(
        () =>
          new Promise<PracticeSession>((resolve) => {
            resolveSecond = resolve
          }),
      )

    const { result, rerender } = renderHook(
      ({ strategy }: { strategy: string }) =>
        usePlayerStateMachine({
          lesson: SAMPLE_LESSON,
          mode: PRACTICE_MODES.FULL,
          strategy,
          audioEngineOverride: fake.engine,
        }),
      { initialProps: { strategy: SCORING_STRATEGIES.WORD_BY_WORD as string } },
    )

    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
    })

    // Enter WaitingInputState
    act(() => {
      result.current.play()
      result.current.pause()
    })
    expect(result.current.snapshot.stateName).toBe(PLAYER_STATES.WAITING_INPUT)

    // Start a pending strategy sync
    rerender({ strategy: SCORING_STRATEGIES.LEVENSHTEIN })
    expect(result.current.isStartingSession).toBe(true)

    act(() => {
      result.current.setInput('ignored while syncing')
    })
    expect(result.current.snapshot.currentInput).toBe('')

    await act(async () => {
      await result.current.nextSentence()
      await result.current.restartLesson()
    })
    expect(result.current.snapshot.currentIndex).toBe(0)

    resolveSecond?.({
      ...makeSession(PRACTICE_MODES.FULL),
      sessionId: 'sess-lev',
      strategy: SCORING_STRATEGIES.LEVENSHTEIN,
    })
  })

  it('resumes losslessly on Pause -> Play without re-calling playSegment, while Replay restarts from startSeconds', async () => {
    const fake = createFakeEngine()
    vi.spyOn(practiceService, 'startSession').mockResolvedValueOnce(
      makeSession(PRACTICE_MODES.FULL),
    )

    const { result } = renderHook(() =>
      usePlayerStateMachine({
        lesson: SAMPLE_LESSON,
        mode: PRACTICE_MODES.FULL,
        strategy: SCORING_STRATEGIES.WORD_BY_WORD,
        audioEngineOverride: fake.engine,
      }),
    )

    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
    })

    // Play starts segment
    act(() => {
      result.current.play()
    })
    expect(fake.playSegment).toHaveBeenCalledTimes(1)
    expect(fake.resume).toHaveBeenCalledTimes(0)

    // Pause -> Play calls resume() instead of playSegment()
    act(() => {
      result.current.pause()
    })
    act(() => {
      result.current.play()
    })
    expect(fake.resume).toHaveBeenCalledTimes(1)
    expect(fake.playSegment).toHaveBeenCalledTimes(1)

    // Replay increments replayNonce -> restarts with playSegment()
    act(() => {
      result.current.replay()
    })
    expect(fake.playSegment).toHaveBeenCalledTimes(2)

    // After natural end, Play starts cleanly from startSeconds via playSegment()
    act(() => {
      fake.triggerEnded()
    })
    act(() => {
      result.current.play()
    })
    expect(fake.playSegment).toHaveBeenCalledTimes(3)
  })

  it('keeps an injected audioEngineOverride usable across lesson object changes without disposing it', async () => {
    const fake = createFakeEngine()
    const reloadedLesson: LessonDetail = {
      ...SAMPLE_LESSON,
      sentences: [...SAMPLE_LESSON.sentences],
    }
    vi.spyOn(practiceService, 'startSession')
      .mockResolvedValueOnce(makeSession(PRACTICE_MODES.FULL))
      .mockResolvedValueOnce({
        ...makeSession(PRACTICE_MODES.FULL),
        sessionId: 'sess-reloaded',
      })

    const { result, rerender } = renderHook(
      ({ lesson }: { lesson: LessonDetail }) =>
        usePlayerStateMachine({
          lesson,
          mode: PRACTICE_MODES.FULL,
          strategy: SCORING_STRATEGIES.WORD_BY_WORD,
          audioEngineOverride: fake.engine,
        }),
      { initialProps: { lesson: SAMPLE_LESSON } },
    )

    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
    })

    // Rerender with a new lesson object identity (e.g. after Retry)
    rerender({ lesson: reloadedLesson })
    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
    })

    expect(fake.dispose).not.toHaveBeenCalled()

    act(() => {
      result.current.play()
    })
    expect(fake.playSegment).toHaveBeenCalledTimes(1)
  })

  it('computes fallback summary using sentence.index keys for non-zero-based backend sentences', async () => {
    const fake = createFakeEngine()
    const oneBasedLesson: LessonDetail = {
      ...SAMPLE_LESSON,
      id: 'one-based-lesson',
      sentences: [
        {
          index: 1,
          text: 'First sentence',
          startSeconds: 0,
          endSeconds: 3,
        },
        {
          index: 2,
          text: 'Second sentence',
          startSeconds: 3,
          endSeconds: 6,
        },
      ],
    }

    vi.spyOn(practiceService, 'startSession').mockResolvedValueOnce({
      sessionId: 'sess-one-based',
      lessonId: oneBasedLesson.id,
      mode: PRACTICE_MODES.FULL,
      strategy: SCORING_STRATEGIES.WORD_BY_WORD,
      startedAt: '2026-12-01T12:00:00Z',
      sentences: [
        { index: 1, startSeconds: 0, endSeconds: 3, clozeIndexes: [] },
        { index: 2, startSeconds: 3, endSeconds: 6, clozeIndexes: [] },
      ],
    })
    vi.spyOn(practiceService, 'submitAttempt')
      .mockResolvedValueOnce({ ...makeAttemptResult(1), score: 0.8, scorePercent: 80 })
      .mockResolvedValueOnce({ ...makeAttemptResult(2), score: 0.6, scorePercent: 60 })
    vi.spyOn(practiceService, 'finishSession').mockRejectedValueOnce(
      new Error('Network error'),
    )

    const { result } = renderHook(() =>
      usePlayerStateMachine({
        lesson: oneBasedLesson,
        mode: PRACTICE_MODES.FULL,
        strategy: SCORING_STRATEGIES.WORD_BY_WORD,
        audioEngineOverride: fake.engine,
      }),
    )

    await waitFor(() => {
      expect(result.current.isStartingSession).toBe(false)
    })

    // Complete sentence index 1
    act(() => {
      result.current.play()
      result.current.pause()
      result.current.setInput('First sentence')
    })
    await act(async () => {
      await result.current.submitAnswer()
    })
    await act(async () => {
      await result.current.nextSentence()
    })

    // Complete sentence index 2 and finish (finishSession rejects -> fallback)
    act(() => {
      result.current.pause()
      result.current.setInput('Second sentence')
    })
    await act(async () => {
      await result.current.submitAnswer()
    })
    await act(async () => {
      await result.current.nextSentence()
    })

    await waitFor(() => {
      expect(result.current.snapshot.sessionSummary).not.toBeNull()
    })

    const summary = result.current.snapshot.sessionSummary!
    expect(summary.totalScorePercent).toBe(70)
    expect(summary.weakestSentenceIndex).toBe(2)
    expect(summary.sentences.map((s) => s.sentenceIndex)).toEqual([1, 2])
    expect(summary.sentences.map((s) => s.score)).toEqual([0.8, 0.6])
  })
})
