import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react'
import { API_MODES } from '@/config/env'
import {
  HtmlAudioSegmentEngine,
  SpeechClockSegmentEngine,
  type AudioEngineKind,
  type ISegmentAudioEngine,
} from '@/features/practice/audioEngine'
import { ApiError } from '@/patterns/proxy'
import {
  PLAYER_STATES,
  PlayerContext,
  type PlayerSnapshot,
  type PracticeSentence,
} from '@/patterns/state'
import { lessonService, practiceService } from '@/services'
import { useAppConfigStore } from '@/store/appConfigStore'
import { TOAST_VARIANTS, useToastStore } from '@/store/toastStore'
import {
  PLAYBACK_SPEEDS,
  type HintLevel,
  type LessonDetail,
  type PlaybackSpeed,
  type PracticeDifficulty,
  type PracticeMode,
  type PracticeSessionSummary,
  type ScoringStrategyKind,
} from '@/types'

export interface UsePlayerStateMachineOptions {
  lesson: LessonDetail | null
  mode: PracticeMode
  strategy: ScoringStrategyKind
  difficulty?: PracticeDifficulty | null
  audioEngineOverride?: ISegmentAudioEngine
}

export interface UsePlayerStateMachineResult {
  snapshot: PlayerSnapshot
  audioKind: AudioEngineKind
  elapsedSeconds: number
  segmentDurationSeconds: number
  isStartingSession: boolean
  isSubmitting: boolean
  isLoadingHint: boolean
  isFinishing: boolean
  sessionError: string | null
  sessionErrorCode: string | null
  play: () => void
  pause: () => void
  replay: () => void
  setInput: (value: string) => void
  setPlaybackSpeed: (speed: PlaybackSpeed) => void
  submitAnswer: () => Promise<void>
  skipSentence: () => Promise<void>
  requestHint: () => Promise<void>
  prevSentence: () => void
  nextSentence: () => Promise<void>
  retrySentence: () => void
  jumpToSentence: (index: number) => void
  restartLesson: () => Promise<void>
  retrySession: () => void
}

interface SessionState {
  key: string
  sessionId: string | null
  error: string | null
  errorCode: string | null
}

function toPlaybackSpeed(raw: number): PlaybackSpeed {
  return (PLAYBACK_SPEEDS as readonly number[]).includes(raw)
    ? (raw as PlaybackSpeed)
    : 1.0
}

function mergeLessonWithSessionCloze(
  lesson: LessonDetail,
  clozeByIndex: Map<number, number[]>,
): PracticeSentence[] {
  return lesson.sentences.map((sentence) => ({
    index: sentence.index,
    text: sentence.text,
    startSeconds: sentence.startSeconds,
    endSeconds: sentence.endSeconds,
    clozeIndexes: clozeByIndex.get(sentence.index) ?? [],
  }))
}

function buildFallbackSummary(
  sessionId: string,
  lessonId: string,
  snapshot: PlayerSnapshot,
): PracticeSessionSummary {
  const sentences = snapshot.sentences.map((sentence) => {
    const result = snapshot.resultsByIndex[sentence.index]
    return {
      sentenceIndex: sentence.index,
      score: result?.score ?? 0,
      status: result?.status ?? null,
      attempts: result ? 1 : 0,
      wordDiff: result?.wordDiff ?? [],
    }
  })
  const totalScore =
    sentences.length === 0
      ? 0
      : sentences.reduce((sum, item) => sum + item.score, 0) / sentences.length
  let weakestSentenceIndex: number | null = null
  let lowestScore = Number.POSITIVE_INFINITY
  for (const item of sentences) {
    if (item.attempts > 0 && item.score < lowestScore) {
      lowestScore = item.score
      weakestSentenceIndex = item.sentenceIndex
    }
  }
  return {
    sessionId,
    lessonId,
    strategy: snapshot.strategy,
    totalScore,
    totalScorePercent: Math.round(totalScore * 100),
    finishedAt: new Date().toISOString(),
    sentences,
    weakestSentenceIndex,
  }
}

export function usePlayerStateMachine(
  options: UsePlayerStateMachineOptions,
): UsePlayerStateMachineResult {
  const { lesson, mode, strategy, difficulty = null, audioEngineOverride } =
    options

  const apiMode = useAppConfigStore((state) => state.apiMode)
  const storedSpeed = useAppConfigStore((state) => state.defaultPlaybackSpeed)
  const setStoredSpeed = useAppConfigStore(
    (state) => state.setDefaultPlaybackSpeed,
  )
  const initialSpeed = toPlaybackSpeed(storedSpeed)

  const [playerContext] = useState(
    () =>
      new PlayerContext({
        mode,
        strategy,
        playbackSpeed: initialSpeed,
      }),
  )

  const snapshot = useSyncExternalStore(
    playerContext.subscribe,
    playerContext.getSnapshot,
    playerContext.getSnapshot,
  )

  const [sessionState, setSessionState] = useState<SessionState>({
    key: '',
    sessionId: null,
    error: null,
    errorCode: null,
  })
  const [restartCounter, setRestartCounter] = useState(0)
  const [audioKind, setAudioKind] = useState<AudioEngineKind>(
    audioEngineOverride?.kind ?? 'speech_clock',
  )
  const [engineRevision, setEngineRevision] = useState(0)
  const [playbackProgress, setPlaybackProgress] = useState({
    elapsedSeconds: 0,
    durationSeconds: 0,
  })
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [isLoadingHint, setIsLoadingHint] = useState(false)
  const [isFinishing, setIsFinishing] = useState(false)

  const engineRef = useRef<ISegmentAudioEngine | null>(
    audioEngineOverride ?? null,
  )
  const lastStartedPlaybackKeyRef = useRef<string | null>(null)
  const sessionGenerationRef = useRef(0)
  const actionEpochRef = useRef(0)
  const actionControllersRef = useRef<Set<AbortController>>(new Set())
  const submitBusyRef = useRef(false)
  const hintBusyRef = useRef(false)
  const finishBusyRef = useRef(false)
  const lastLoadedSessionRef = useRef<{
    apiMode: string
    lessonId: string
    restartCounter: number
    mode: PracticeMode
    difficulty: PracticeDifficulty | null
  } | null>(null)

  const abortActionControllers = useCallback(() => {
    actionEpochRef.current += 1
    for (const controller of actionControllersRef.current) {
      controller.abort()
    }
    actionControllersRef.current.clear()
    submitBusyRef.current = false
    hintBusyRef.current = false
    finishBusyRef.current = false
  }, [])

  const cancelInFlightActions = useCallback(() => {
    abortActionControllers()
    setIsSubmitting(false)
    setIsLoadingHint(false)
    setIsFinishing(false)
  }, [abortActionControllers])

  const hasReadySentences = Boolean(lesson && lesson.sentences.length > 0)
  const sessionKey = useMemo(() => {
    if (!lesson || !hasReadySentences) {
      return ''
    }
    return `${apiMode}:${lesson.id}:${mode}:${strategy}:${difficulty ?? 'default'}:${restartCounter}`
  }, [apiMode, lesson, hasReadySentences, mode, strategy, difficulty, restartCounter])

  // 1. Start / restart practice session whenever lesson or practice config changes
  useEffect(() => {
    sessionGenerationRef.current += 1
    const generation = sessionGenerationRef.current

    const prevSession = lastLoadedSessionRef.current
    // A new backend session knows nothing about attempts scored in the old
    // one, and `finishSession` scores unattempted sentences as 0. So once the
    // learner has scored anything, a config change restarts the lesson from
    // sentence 0 instead of silently keeping the index with wiped results.
    const hasScoredProgress =
      Object.keys(playerContext.getSnapshot().resultsByIndex).length > 0
    const isConfigOnlyUpdate =
      lesson !== null &&
      prevSession !== null &&
      prevSession.apiMode === apiMode &&
      prevSession.lessonId === lesson.id &&
      prevSession.restartCounter === restartCounter &&
      !hasScoredProgress
    const isStrategyOnlyUpdate =
      isConfigOnlyUpdate &&
      prevSession.mode === mode &&
      prevSession.difficulty === difficulty

    abortActionControllers()
    if (!isStrategyOnlyUpdate) {
      lastStartedPlaybackKeyRef.current = null
      engineRef.current?.pause()
    }

    if (!lesson || !hasReadySentences) {
      lastLoadedSessionRef.current = null
      playerContext.loadSentences([], { mode, strategy })
      return () => {
        sessionGenerationRef.current += 1
        abortActionControllers()
      }
    }

    const controller = new AbortController()
    let cancelled = false

    practiceService
      .startSession(
        {
          lessonId: lesson.id,
          mode,
          strategy,
          difficulty,
        },
        { signal: controller.signal },
      )
      .then((session) => {
        if (cancelled || generation !== sessionGenerationRef.current) {
          return
        }
        const clozeMap = new Map<number, number[]>()
        for (const prompt of session.sentences) {
          clozeMap.set(prompt.index, prompt.clozeIndexes)
        }
        const merged = mergeLessonWithSessionCloze(lesson, clozeMap)
        const nextSpeed = toPlaybackSpeed(
          useAppConfigStore.getState().defaultPlaybackSpeed,
        )

        if (isConfigOnlyUpdate) {
          playerContext.reconfigureSession(merged, {
            mode: session.mode,
            strategy: session.strategy,
            playbackSpeed: nextSpeed,
            preserveDraft: isStrategyOnlyUpdate,
          })
        } else {
          playerContext.loadSentences(merged, {
            mode: session.mode,
            strategy: session.strategy,
            playbackSpeed: nextSpeed,
          })
          setPlaybackProgress({
            elapsedSeconds: 0,
            durationSeconds: merged[0]
              ? Math.max(0.25, merged[0].endSeconds - merged[0].startSeconds)
              : 0,
          })
        }

        lastLoadedSessionRef.current = {
          apiMode,
          lessonId: lesson.id,
          restartCounter,
          mode,
          difficulty,
        }
        setSessionState({
          key: sessionKey,
          sessionId: session.sessionId,
          error: null,
          errorCode: null,
        })
        setIsSubmitting(false)
        setIsLoadingHint(false)
        setIsFinishing(false)
      })
      .catch((error: unknown) => {
        if (cancelled || generation !== sessionGenerationRef.current) {
          return
        }
        lastLoadedSessionRef.current = null
        playerContext.loadSentences([], { mode, strategy })
        setSessionState({
          key: sessionKey,
          sessionId: null,
          error:
            error instanceof Error
              ? error.message
              : 'Could not start practice session.',
          errorCode: error instanceof ApiError ? error.code : null,
        })
        setIsSubmitting(false)
        setIsLoadingHint(false)
        setIsFinishing(false)
      })

    return () => {
      cancelled = true
      controller.abort()
      sessionGenerationRef.current += 1
      abortActionControllers()
    }
  }, [
    apiMode,
    lesson,
    hasReadySentences,
    mode,
    strategy,
    difficulty,
    restartCounter,
    sessionKey,
    playerContext,
    abortActionControllers,
  ])

  // 2. Manage audio engine & protected Blob URL lifecycle
  useEffect(() => {
    if (audioEngineOverride) {
      engineRef.current = audioEngineOverride
      return () => {
        audioEngineOverride.pause()
      }
    }

    let cancelled = false
    let objectUrl: string | null = null
    let ownedEngine: ISegmentAudioEngine = new SpeechClockSegmentEngine()
    engineRef.current = ownedEngine

    const controller = new AbortController()
    const shouldFetchProtectedMedia =
      apiMode === API_MODES.REAL && Boolean(lesson?.id && lesson.audioUrl)

    if (shouldFetchProtectedMedia && lesson) {
      Promise.resolve().then(() => {
        if (!cancelled) {
          setAudioKind('speech_clock')
          setEngineRevision((rev) => rev + 1)
        }
      })

      lessonService
        .fetchLessonAudioBlob(lesson.id, { signal: controller.signal })
        .then((blob) => {
          if (cancelled) {
            return
          }
          objectUrl = URL.createObjectURL(blob)
          ownedEngine.dispose()
          ownedEngine = new HtmlAudioSegmentEngine(objectUrl)
          engineRef.current = ownedEngine
          setAudioKind('html_audio')
          setEngineRevision((rev) => rev + 1)
        })
        .catch(() => {
          if (!cancelled) {
            setAudioKind('speech_clock')
          }
        })
    } else {
      // Ensure audioKind reflects fallback asynchronously without violating react-hooks/set-state-in-effect
      Promise.resolve().then(() => {
        if (!cancelled) {
          setAudioKind('speech_clock')
          setEngineRevision((rev) => rev + 1)
        }
      })
    }

    return () => {
      cancelled = true
      controller.abort()
      ownedEngine.dispose()
      if (engineRef.current === ownedEngine) {
        engineRef.current = null
      }
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl)
      }
    }
  }, [apiMode, lesson, audioEngineOverride])

  // 3. Drive audio engine strictly from PlayerContext state & primitive sentence metadata
  const currentSentence = snapshot.currentSentence
  const currentSentenceIndex = currentSentence?.index
  const currentSentenceStart = currentSentence?.startSeconds
  const currentSentenceEnd = currentSentence?.endSeconds
  const currentSentenceText = currentSentence?.text
  const currentStateName = snapshot.stateName
  const replayNonce = snapshot.replayNonce
  const playbackSpeed = snapshot.playbackSpeed

  const isStartingSession =
    hasReadySentences && sessionKey !== '' && sessionState.key !== sessionKey

  useEffect(() => {
    const engine = engineRef.current
    if (!engine) {
      return
    }
    engine.setPlaybackRate(playbackSpeed)
  }, [playbackSpeed])

  useEffect(() => {
    const engine = engineRef.current
    if (!engine) {
      return
    }

    if (
      currentStateName !== PLAYER_STATES.PLAYING_SENTENCE ||
      currentSentenceIndex === undefined ||
      currentSentenceStart === undefined ||
      currentSentenceEnd === undefined ||
      currentSentenceText === undefined
    ) {
      if (currentStateName !== PLAYER_STATES.WAITING_INPUT) {
        lastStartedPlaybackKeyRef.current = null
      }
      engine.pause()
      return
    }

    const playbackKey = `${currentSentenceIndex}:${replayNonce}:${engineRevision}:${lesson?.language ?? ''}`
    if (lastStartedPlaybackKeyRef.current === playbackKey && engine.resume()) {
      return () => {
        engine.pause()
      }
    }

    lastStartedPlaybackKeyRef.current = playbackKey
    engine.playSegment(
      {
        startSeconds: currentSentenceStart,
        endSeconds: currentSentenceEnd,
        text: currentSentenceText,
        language: lesson?.language,
        playbackRate: playerContext.getSnapshot().playbackSpeed,
      },
      {
        onProgress: (elapsedSeconds, durationSeconds) => {
          setPlaybackProgress({ elapsedSeconds, durationSeconds })
        },
        onEnded: () => {
          lastStartedPlaybackKeyRef.current = null
          playerContext.onAudioEnded()
        },
        onError: (message) => {
          lastStartedPlaybackKeyRef.current = null
          useToastStore.getState().pushToast({
            title: 'Audio playback paused',
            description: message,
            variant: TOAST_VARIANTS.WARNING,
          })
          playerContext.pause()
        },
      },
    )

    return () => {
      engine.pause()
    }
  }, [
    currentStateName,
    currentSentenceIndex,
    currentSentenceStart,
    currentSentenceEnd,
    currentSentenceText,
    replayNonce,
    audioKind,
    engineRevision,
    lesson?.language,
    playerContext,
  ])

  // --- Delegated synchronous actions (guarded while session config is syncing) ---

  const play = useCallback(() => {
    if (isStartingSession) {
      return
    }
    cancelInFlightActions()
    playerContext.play()
  }, [isStartingSession, cancelInFlightActions, playerContext])

  const pause = useCallback(() => {
    if (isStartingSession) {
      return
    }
    playerContext.pause()
  }, [isStartingSession, playerContext])

  const replay = useCallback(() => {
    if (isStartingSession) {
      return
    }
    cancelInFlightActions()
    playerContext.replay()
  }, [isStartingSession, cancelInFlightActions, playerContext])

  const setInput = useCallback(
    (value: string) => {
      if (isStartingSession) {
        return
      }
      playerContext.typeInput(value)
    },
    [isStartingSession, playerContext],
  )

  const setPlaybackSpeed = useCallback(
    (speed: PlaybackSpeed) => {
      playerContext.setPlaybackSpeed(speed)
      setStoredSpeed(speed)
    },
    [playerContext, setStoredSpeed],
  )

  const prevSentence = useCallback(() => {
    if (isStartingSession) {
      return
    }
    cancelInFlightActions()
    playerContext.prevSentence()
  }, [isStartingSession, cancelInFlightActions, playerContext])

  const retrySentence = useCallback(() => {
    if (isStartingSession) {
      return
    }
    cancelInFlightActions()
    playerContext.retrySentence()
  }, [isStartingSession, cancelInFlightActions, playerContext])

  const jumpToSentence = useCallback(
    (index: number) => {
      if (isStartingSession) {
        return
      }
      cancelInFlightActions()
      playerContext.jumpToSentence(index)
    },
    [isStartingSession, cancelInFlightActions, playerContext],
  )

  // --- Async API-backed actions with stale-response & double-submit guards ---

  const activeSessionId =
    sessionState.key === sessionKey ? sessionState.sessionId : null

  const submitAnswer = useCallback(async () => {
    const snap = playerContext.getSnapshot()
    if (
      submitBusyRef.current ||
      !activeSessionId ||
      !snap.permissions.canSubmit ||
      !snap.currentSentence
    ) {
      return
    }

    submitBusyRef.current = true
    setIsSubmitting(true)
    const generation = sessionGenerationRef.current
    const epoch = actionEpochRef.current
    const targetSentenceIndex = snap.currentSentence.index
    const controller = new AbortController()
    actionControllersRef.current.add(controller)

    try {
      const result = await practiceService.submitAttempt(
        {
          sessionId: activeSessionId,
          sentenceIndex: targetSentenceIndex,
          typedText: snap.currentInput,
        },
        { signal: controller.signal },
      )
      const latest = playerContext.getSnapshot()
      if (
        generation !== sessionGenerationRef.current ||
        epoch !== actionEpochRef.current ||
        latest.currentSentence?.index !== targetSentenceIndex
      ) {
        return
      }
      playerContext.submitAnswer(result)
    } catch {
      // Proxy emits user-facing toast unless aborted; keep state in WAITING_INPUT for retry
    } finally {
      actionControllersRef.current.delete(controller)
      if (
        generation === sessionGenerationRef.current &&
        epoch === actionEpochRef.current
      ) {
        submitBusyRef.current = false
        setIsSubmitting(false)
      }
    }
  }, [activeSessionId, playerContext])

  const skipSentence = useCallback(async () => {
    const snap = playerContext.getSnapshot()
    if (
      submitBusyRef.current ||
      !activeSessionId ||
      !lesson ||
      !snap.permissions.canSkip ||
      !snap.currentSentence
    ) {
      return
    }

    submitBusyRef.current = true
    setIsSubmitting(true)
    const generation = sessionGenerationRef.current
    const epoch = actionEpochRef.current
    const targetSentenceIndex = snap.currentSentence.index
    const controller = new AbortController()
    actionControllersRef.current.add(controller)

    try {
      const result = await practiceService.skipSentence(
        {
          sessionId: activeSessionId,
          sentenceIndex: targetSentenceIndex,
          lessonId: lesson.id,
          mode: snap.mode,
          strategy: snap.strategy,
        },
        { signal: controller.signal },
      )
      const latest = playerContext.getSnapshot()
      if (
        generation !== sessionGenerationRef.current ||
        epoch !== actionEpochRef.current ||
        latest.currentSentence?.index !== targetSentenceIndex
      ) {
        return
      }
      playerContext.skipSentence(result)
    } catch {
      // Keep WaitingInputState so learner can retry or continue
    } finally {
      actionControllersRef.current.delete(controller)
      if (
        generation === sessionGenerationRef.current &&
        epoch === actionEpochRef.current
      ) {
        submitBusyRef.current = false
        setIsSubmitting(false)
      }
    }
  }, [activeSessionId, lesson, playerContext])

  const requestHint = useCallback(async () => {
    const snap = playerContext.getSnapshot()
    if (
      hintBusyRef.current ||
      !activeSessionId ||
      !snap.permissions.canUseHint ||
      !snap.currentSentence
    ) {
      return
    }

    const targetSentenceIndex = snap.currentSentence.index
    const used = (snap.hintsByIndex[targetSentenceIndex] ?? []).length
    const nextLevel = Math.min(3, used + 1) as HintLevel

    hintBusyRef.current = true
    setIsLoadingHint(true)
    const generation = sessionGenerationRef.current
    const epoch = actionEpochRef.current
    const controller = new AbortController()
    actionControllersRef.current.add(controller)

    try {
      const hint = await practiceService.getHint(
        {
          sessionId: activeSessionId,
          sentenceIndex: targetSentenceIndex,
          level: nextLevel,
        },
        { signal: controller.signal },
      )
      const latest = playerContext.getSnapshot()
      if (
        generation !== sessionGenerationRef.current ||
        epoch !== actionEpochRef.current ||
        latest.currentSentence?.index !== targetSentenceIndex
      ) {
        return
      }
      playerContext.recordHint(hint, targetSentenceIndex)
    } catch {
      // Proxy handles error toast
    } finally {
      actionControllersRef.current.delete(controller)
      if (
        generation === sessionGenerationRef.current &&
        epoch === actionEpochRef.current
      ) {
        hintBusyRef.current = false
        setIsLoadingHint(false)
      }
    }
  }, [activeSessionId, playerContext])

  const nextSentence = useCallback(async () => {
    if (isStartingSession) {
      return
    }
    const snap = playerContext.getSnapshot()
    if (finishBusyRef.current || !snap.permissions.canNextSentence) {
      return
    }

    cancelInFlightActions()
    const isLastSentence = snap.currentIndex >= snap.totalSentences - 1
    playerContext.nextSentence()

    if (!isLastSentence || !activeSessionId || !lesson) {
      return
    }

    finishBusyRef.current = true
    setIsFinishing(true)
    const generation = sessionGenerationRef.current
    const epoch = actionEpochRef.current
    const controller = new AbortController()
    actionControllersRef.current.add(controller)

    try {
      const summary = await practiceService.finishSession(activeSessionId, {
        signal: controller.signal,
      })
      if (
        generation !== sessionGenerationRef.current ||
        epoch !== actionEpochRef.current
      ) {
        return
      }
      playerContext.setSessionSummary(summary)
    } catch {
      if (
        generation === sessionGenerationRef.current &&
        epoch === actionEpochRef.current
      ) {
        playerContext.setSessionSummary(
          buildFallbackSummary(
            activeSessionId,
            lesson.id,
            playerContext.getSnapshot(),
          ),
        )
      }
    } finally {
      actionControllersRef.current.delete(controller)
      if (
        generation === sessionGenerationRef.current &&
        epoch === actionEpochRef.current
      ) {
        finishBusyRef.current = false
        setIsFinishing(false)
      }
    }
  }, [
    isStartingSession,
    cancelInFlightActions,
    activeSessionId,
    lesson,
    playerContext,
  ])

  const restartLesson = useCallback(async () => {
    if (isStartingSession) {
      return
    }
    const snap = playerContext.getSnapshot()
    if (!snap.permissions.canRestartLesson) {
      return
    }
    cancelInFlightActions()
    playerContext.restartLesson()
    setRestartCounter((prev) => prev + 1)
  }, [isStartingSession, cancelInFlightActions, playerContext])

  const retrySession = useCallback(() => {
    cancelInFlightActions()
    setRestartCounter((prev) => prev + 1)
  }, [cancelInFlightActions])

  const segmentDurationSeconds = currentSentence
    ? Math.max(0.25, currentSentence.endSeconds - currentSentence.startSeconds)
    : playbackProgress.durationSeconds

  const elapsedSeconds =
    currentStateName === PLAYER_STATES.IDLE
      ? 0
      : playbackProgress.elapsedSeconds

  return {
    snapshot,
    audioKind,
    elapsedSeconds,
    segmentDurationSeconds,
    isStartingSession,
    isSubmitting,
    isLoadingHint,
    isFinishing,
    sessionError: sessionState.key === sessionKey ? sessionState.error : null,
    sessionErrorCode:
      sessionState.key === sessionKey ? sessionState.errorCode : null,
    play,
    pause,
    replay,
    setInput,
    setPlaybackSpeed,
    submitAnswer,
    skipSentence,
    requestHint,
    prevSentence,
    nextSentence,
    retrySentence,
    jumpToSentence,
    restartLesson,
    retrySession,
  }
}
