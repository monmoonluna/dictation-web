import { useEffect, useRef, useState } from 'react'
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  Info,
  RefreshCw,
  SlidersHorizontal,
} from 'lucide-react'
import { useParams } from 'react-router-dom'
import { PawStampIcon } from '@/components/cat/CatDoodles'
import { Button } from '@/components/common/Button'
import { ButtonLink } from '@/components/common/ButtonLink'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { EmptyState } from '@/components/common/EmptyState'
import { LoadingState } from '@/components/common/LoadingState'
import { StationeryFrame } from '@/components/common/StationeryFrame'
import { AudioSegmentController } from '@/features/practice/AudioSegmentController'
import { DictationInputBox } from '@/features/practice/DictationInputBox'
import { LessonSummaryPanel } from '@/features/practice/LessonSummaryPanel'
import { WordDiffViewer } from '@/features/practice/WordDiffViewer'
import { usePlayerStateMachine } from '@/hooks/usePlayerStateMachine'
import { ApiError } from '@/patterns/proxy'
import { ROUTES } from '@/routes/paths'
import { lessonService, practiceService } from '@/services'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import {
  ATTEMPT_STATUS,
  LESSON_STATUS,
  PRACTICE_DIFFICULTIES,
  PRACTICE_MODES,
  SCORING_STRATEGIES,
  type LessonDetail,
  type PracticeDifficulty,
  type PracticeMode,
  type ScoringStrategyKind,
} from '@/types'
import { cn } from '@/utils/cn'

interface LessonFetchState {
  key: string
  lesson: LessonDetail | null
  errorMessage: string | null
}

type DockMenuKind = 'options' | 'details' | null

const DEFAULT_STRATEGY_KEYS: ReadonlyArray<ScoringStrategyKind> = [
  SCORING_STRATEGIES.WORD_BY_WORD,
  SCORING_STRATEGIES.EXACT_MATCH,
  SCORING_STRATEGIES.LEVENSHTEIN,
  SCORING_STRATEGIES.WER,
]

const STRATEGY_LABEL_MAP: Readonly<Record<string, string>> = {
  [SCORING_STRATEGIES.WORD_BY_WORD]: 'Word by Word',
  [SCORING_STRATEGIES.EXACT_MATCH]: 'Exact Match',
  [SCORING_STRATEGIES.LEVENSHTEIN]: 'Levenshtein',
  [SCORING_STRATEGIES.WER]: 'Word Error Rate (WER)',
  cer: 'CER',
}

function formatStrategyDisplayLabel(key: string): string {
  const known = STRATEGY_LABEL_MAP[key]
  if (known) {
    return known
  }
  if (key.length <= 4 && !key.includes('_')) {
    return key.toUpperCase()
  }
  return key
    .split('_')
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ')
}

const DIFFICULTY_OPTIONS: ReadonlyArray<{
  value: PracticeDifficulty
  label: string
}> = [
    { value: PRACTICE_DIFFICULTIES.EASY, label: 'Easy' },
    { value: PRACTICE_DIFFICULTIES.NORMAL, label: 'Normal' },
    { value: PRACTICE_DIFFICULTIES.HARD, label: 'Hard' },
  ]

const SHORTCUT_ITEMS: ReadonlyArray<{ keys: string; label: string }> = [
  { keys: 'Space', label: 'Next word' },
  { keys: 'Backspace', label: 'Previous word' },
  { keys: 'Ctrl + Space', label: 'Play / Pause' },
  { keys: 'Ctrl + Enter', label: 'Submit / Next' },
]

export function PracticePage() {
  const { lessonId } = useParams<{ lessonId: string }>()
  const apiMode = useAppConfigStore((state) => state.apiMode)
  const authScope = useAuthStore((state) =>
    state.isAuthenticated ? (state.user?.id ?? 'authed') : 'guest',
  )

  const [mode, setMode] = useState<PracticeMode>(PRACTICE_MODES.FULL)
  const [strategy, setStrategy] = useState<ScoringStrategyKind>(
    SCORING_STRATEGIES.WORD_BY_WORD,
  )
  const [availableStrategies, setAvailableStrategies] = useState<
    ReadonlyArray<ScoringStrategyKind>
  >(DEFAULT_STRATEGY_KEYS)
  const [defaultStrategy, setDefaultStrategy] = useState<ScoringStrategyKind>(
    SCORING_STRATEGIES.WORD_BY_WORD,
  )
  const [difficulty, setDifficulty] = useState<PracticeDifficulty>(
    PRACTICE_DIFFICULTIES.NORMAL,
  )
  const [pendingConfigConfirm, setPendingConfigConfirm] = useState<{
    apply: () => void
    scoredCount: number
    returnFocusEl: HTMLElement | null
  } | null>(null)
  const [openDockMenu, setOpenDockMenu] = useState<DockMenuKind>(null)
  const [reloadCount, setReloadCount] = useState(0)
  const [fetchState, setFetchState] = useState<LessonFetchState>({
    key: '',
    lesson: null,
    errorMessage: null,
  })

  const dockPopupsRef = useRef<HTMLDivElement>(null)
  const optionsTriggerRef = useRef<HTMLButtonElement>(null)
  const detailsTriggerRef = useRef<HTMLButtonElement>(null)

  const requestKey = lessonId
    ? `${apiMode}:${authScope}:${lessonId}:${reloadCount}`
    : ''

  useEffect(() => {
    if (!openDockMenu) {
      return
    }

    const handlePointerDown = (event: MouseEvent) => {
      if (
        dockPopupsRef.current &&
        !dockPopupsRef.current.contains(event.target as Node)
      ) {
        setOpenDockMenu(null)
      }
    }

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        const trigger =
          openDockMenu === 'options'
            ? optionsTriggerRef.current
            : detailsTriggerRef.current
        setOpenDockMenu(null)
        trigger?.focus()
      }
    }

    document.addEventListener('mousedown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('mousedown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [openDockMenu])

  useEffect(() => {
    let cancelled = false
    const controller = new AbortController()

    practiceService
      .listStrategies({ signal: controller.signal })
      .then((res) => {
        if (!cancelled && res.strategies.length > 0) {
          const fallbackDefault = res.strategies.includes(res.defaultStrategy)
            ? res.defaultStrategy
            : res.strategies[0]!
          setAvailableStrategies(res.strategies)
          setDefaultStrategy(fallbackDefault)
          setStrategy((current) =>
            res.strategies.includes(current) ? current : fallbackDefault,
          )
        }
      })
      .catch(() => {
        if (!cancelled) {
          setAvailableStrategies(DEFAULT_STRATEGY_KEYS)
          setDefaultStrategy(SCORING_STRATEGIES.WORD_BY_WORD)
          setStrategy((current) =>
            DEFAULT_STRATEGY_KEYS.includes(current)
              ? current
              : SCORING_STRATEGIES.WORD_BY_WORD,
          )
        }
      })

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [apiMode])

  useEffect(() => {
    if (!lessonId || !requestKey) {
      return
    }

    let cancelled = false
    const controller = new AbortController()

    lessonService
      .getLessonById(lessonId, controller.signal)
      .then((detail) => {
        if (!cancelled) {
          setFetchState({
            key: requestKey,
            lesson: detail,
            errorMessage: null,
          })
        }
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          const message =
            error instanceof ApiError
              ? error.message
              : 'Unable to load this lesson right now.'
          setFetchState({
            key: requestKey,
            lesson: null,
            errorMessage: message,
          })
        }
      })

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [lessonId, requestKey])

  const isLoadingLesson = Boolean(lessonId) && fetchState.key !== requestKey
  const lesson = fetchState.key === requestKey ? fetchState.lesson : null
  const lessonError =
    fetchState.key === requestKey ? fetchState.errorMessage : null

  const readyLesson =
    lesson &&
      lesson.status === LESSON_STATUS.READY &&
      lesson.sentences.length > 0
      ? lesson
      : null

  const {
    snapshot,
    audioKind,
    elapsedSeconds,
    segmentDurationSeconds,
    isStartingSession,
    isSubmitting,
    isLoadingHint,
    isFinishing,
    sessionError,
    sessionErrorCode,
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
  } = usePlayerStateMachine({
    lesson: readyLesson,
    mode,
    strategy,
    difficulty: mode === PRACTICE_MODES.CLOZE ? difficulty : null,
  })

  const { permissions } = snapshot
  const scoredSentenceCount = Object.keys(snapshot.resultsByIndex).length
  const isConfirmDialogOpen = pendingConfigConfirm !== null

  /**
   * Mode / strategy / difficulty changes open a new backend session, which
   * restarts the lesson once anything has been scored. Ask first via an in-app
   * confirmation dialog so the learner does not silently lose their progress.
   */
  const changePracticeConfig = (
    isChange: boolean,
    apply: () => void,
    returnFocusEl: HTMLElement | null = null,
  ) => {
    if (!isChange) {
      return
    }
    if (scoredSentenceCount > 0) {
      setOpenDockMenu(null)
      setPendingConfigConfirm({
        apply,
        scoredCount: scoredSentenceCount,
        returnFocusEl,
      })
      return
    }
    apply()
  }

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (isStartingSession || isConfirmDialogOpen || event.repeat) {
        return
      }
      if (!event.ctrlKey || event.altKey || event.metaKey) {
        return
      }

      if (event.code === 'Space' || event.key === ' ') {
        event.preventDefault()
        if (permissions.canPause) {
          pause()
        } else if (permissions.canPlay) {
          play()
        } else if (permissions.canReplay) {
          replay()
        }
        return
      }

      if (event.key === 'Enter') {
        event.preventDefault()
        if (permissions.canSubmit && !isSubmitting) {
          void submitAnswer()
        } else if (permissions.canNextSentence && !isFinishing) {
          void nextSentence()
        }
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [
    isStartingSession,
    isConfirmDialogOpen,
    permissions.canPause,
    permissions.canPlay,
    permissions.canReplay,
    permissions.canSubmit,
    permissions.canNextSentence,
    isSubmitting,
    isFinishing,
    pause,
    play,
    replay,
    submitAnswer,
    nextSentence,
  ])

  const currentHints = snapshot.currentSentence
    ? (snapshot.hintsByIndex[snapshot.currentSentence.index] ?? [])
    : []
  const isLastSentence =
    snapshot.totalSentences > 0 &&
    snapshot.currentIndex >= snapshot.totalSentences - 1

  const stampLabel = lesson?.title ?? lessonId ?? 'Practice'
  const strategyOptions = availableStrategies.map((value) => ({
    value,
    label: formatStrategyDisplayLabel(value),
  }))
  const activeStrategyLabel = formatStrategyDisplayLabel(strategy)

  const renderWorkspace = () => {
    if (!lessonId) {
      return (
        <EmptyState
          title="No lesson selected"
          description="Pick a lesson from your library to start a dictation practice session."
          className="my-auto border-0 bg-transparent"
          action={
            <ButtonLink to={ROUTES.LESSONS} variant="primary">
              Back to Library
            </ButtonLink>
          }
        />
      )
    }

    if (isLoadingLesson) {
      return (
        <LoadingState
          label="Loading lesson transcript & audio..."
          className="my-auto"
        />
      )
    }

    if (lessonError || !lesson) {
      return (
        <EmptyState
          title="Could not load lesson"
          description={
            lessonError ??
            'The requested lesson could not be found or is unavailable.'
          }
          className="my-auto border-0 bg-transparent"
          action={
            <div className="flex flex-wrap items-center justify-center gap-3">
              <Button
                variant="outline"
                onClick={() => setReloadCount((prev) => prev + 1)}
              >
                <RefreshCw className="h-4 w-4" aria-hidden="true" />
                <span>Try Again</span>
              </Button>
              <ButtonLink to={ROUTES.LESSONS} variant="primary">
                Back to Library
              </ButtonLink>
            </div>
          }
        />
      )
    }

    if (lesson.status !== LESSON_STATUS.READY) {
      return (
        <EmptyState
          title="Lesson is not ready yet"
          description={`Current status is "${lesson.status}". Wait until transcription completes before practicing.`}
          className="my-auto border-0 bg-transparent"
          action={
            <ButtonLink to={ROUTES.LESSONS} variant="primary">
              Back to Library
            </ButtonLink>
          }
        />
      )
    }

    if (lesson.sentences.length === 0) {
      return (
        <EmptyState
          title="No sentences available yet"
          description="This lesson has no segmented sentences to practice. Return to the library to choose another lesson."
          className="my-auto border-0 bg-transparent"
          action={
            <ButtonLink to={ROUTES.LESSONS} variant="primary">
              Back to Library
            </ButtonLink>
          }
        />
      )
    }

    if (sessionError) {
      const canRecoverToFull = mode !== PRACTICE_MODES.FULL
      const canRecoverStrategy =
        sessionErrorCode === 'UNKNOWN_STRATEGY' && strategy !== defaultStrategy
      return (
        <div
          role="alert"
          className="mx-auto my-auto flex max-w-xl flex-col items-center gap-3 rounded-sm border border-brick/40 bg-brick/10 px-5 py-5 text-center text-sm text-brick"
        >
          <div className="flex items-center gap-2 font-medium">
            <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{sessionError}</span>
          </div>
          {sessionErrorCode === 'MODE_NOT_SUPPORTED' ? (
            <p className="text-xs text-ink-muted">
              This backend currently supports Full Dictation mode.
            </p>
          ) : null}
          <div className="flex flex-wrap items-center justify-center gap-2">
            {canRecoverToFull ? (
              <Button
                variant="primary"
                size="sm"
                onClick={() =>
                  changePracticeConfig(true, () => setMode(PRACTICE_MODES.FULL))
                }
              >
                Switch to Full Dictation
              </Button>
            ) : null}
            {canRecoverStrategy ? (
              <Button
                variant="primary"
                size="sm"
                onClick={() =>
                  changePracticeConfig(true, () => setStrategy(defaultStrategy))
                }
              >
                Use Default Strategy
              </Button>
            ) : null}
            <Button variant="outline" size="sm" onClick={retrySession}>
              Retry Session
            </Button>
          </div>
        </div>
      )
    }

    const isInitialSessionLoad =
      isStartingSession && snapshot.totalSentences === 0

    return (
      <div className="relative flex min-h-0 flex-1 flex-col items-center justify-center gap-5">
        {/* Centered Primary Practice Column (my-auto inner wrapper prevents top clipping when scrolling) */}
        <div
          data-testid="practice-scroll-column"
          className="mx-auto flex min-h-0 w-full max-w-4xl flex-1 flex-col items-center overflow-y-auto py-1 lg:px-12"
        >
          <div className="my-auto flex w-full flex-col items-center gap-6">
            {isInitialSessionLoad ? (
              <LoadingState label="Preparing practice session..." />
            ) : (
              <>
                {/* 1. Frameless Audio + Same-Row Compact Controls & Speed */}
                <AudioSegmentController
                  sentence={snapshot.currentSentence}
                  currentIndex={snapshot.currentIndex}
                  totalSentences={snapshot.totalSentences}
                  elapsedSeconds={elapsedSeconds}
                  segmentDurationSeconds={segmentDurationSeconds}
                  playbackSpeed={snapshot.playbackSpeed}
                  audioKind={audioKind}
                  permissions={permissions}
                  isSessionSyncing={isStartingSession}
                  onPlay={play}
                  onPause={pause}
                  onReplay={replay}
                  onPrevSentence={prevSentence}
                  onSpeedChange={setPlaybackSpeed}
                />

                {/* 2. Frameless Underline Word Input + Inline Review / Summary */}
                {!permissions.showLessonSummary ? (
                  <DictationInputBox
                    mode={snapshot.mode}
                    sentence={snapshot.currentSentence}
                    value={snapshot.currentInput}
                    hints={currentHints}
                    permissions={permissions}
                    isSubmitting={isSubmitting}
                    isLoadingHint={isLoadingHint}
                    isSessionSyncing={isStartingSession}
                    onInputChange={setInput}
                    onSubmit={() => {
                      void submitAnswer()
                    }}
                    onSkip={() => {
                      void skipSentence()
                    }}
                    onRequestHint={() => {
                      void requestHint()
                    }}
                  />
                ) : null}

                {permissions.showFeedbackDiff && snapshot.currentResult ? (
                  <WordDiffViewer
                    result={snapshot.currentResult}
                    referenceText={snapshot.currentSentence?.text ?? ''}
                    isLastSentence={isLastSentence}
                    permissions={permissions}
                    isFinishing={isFinishing}
                    isSessionSyncing={isStartingSession}
                    onRetrySentence={retrySentence}
                    onNextSentence={() => {
                      void nextSentence()
                    }}
                  />
                ) : null}

                {permissions.showLessonSummary ? (
                  <LessonSummaryPanel
                    lessonTitle={lesson.title}
                    summary={snapshot.sessionSummary}
                    resultsByIndex={snapshot.resultsByIndex}
                    sentences={snapshot.sentences}
                    totalSentences={snapshot.totalSentences}
                    permissions={permissions}
                    isFinishing={isFinishing}
                    onRestartLesson={() => {
                      void restartLesson()
                    }}
                  />
                ) : null}
              </>
            )}

            {/* 3. Compact, Soft Practice Mode Switch (2 buttons only) */}
            <div
              data-testid="practice-mode-switch"
              className="flex items-center justify-center pt-1"
            >
              <div
                role="group"
                aria-label="Practice mode"
                className="inline-flex items-center rounded-full border border-ink/15 bg-paper/65 p-0.5"
              >
                <button
                  type="button"
                  aria-pressed={mode === PRACTICE_MODES.FULL}
                  onClick={() =>
                    changePracticeConfig(mode !== PRACTICE_MODES.FULL, () =>
                      setMode(PRACTICE_MODES.FULL),
                    )
                  }
                  className={cn(
                    'rounded-full px-3 py-1 font-mono text-[11px] transition-colors',
                    mode === PRACTICE_MODES.FULL
                      ? 'bg-paper-warm/95 font-semibold text-ink shadow-2xs'
                      : 'text-ink-muted/75 hover:text-ink',
                  )}
                >
                  Full Dictation
                </button>
                <button
                  type="button"
                  aria-pressed={mode === PRACTICE_MODES.CLOZE}
                  onClick={() =>
                    changePracticeConfig(mode !== PRACTICE_MODES.CLOZE, () =>
                      setMode(PRACTICE_MODES.CLOZE),
                    )
                  }
                  className={cn(
                    'rounded-full px-3 py-1 font-mono text-[11px] transition-colors',
                    mode === PRACTICE_MODES.CLOZE
                      ? 'bg-paper-warm/95 font-semibold text-ink shadow-2xs'
                      : 'text-ink-muted/75 hover:text-ink',
                  )}
                >
                  Cloze Mode
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* Floating Right-Side Vertical Dock: Options + Details + Vertical Sentence Rail */}
        <aside
          data-testid="practice-floating-dock"
          aria-label="Practice rail and options"
          className="z-20 flex max-w-full shrink-0 flex-row items-center gap-2 rounded-full border border-ink/15 bg-paper/85 px-2.5 py-1.5 shadow-xs backdrop-blur-xs lg:absolute lg:right-0 lg:top-1/2 lg:-translate-y-1/2 lg:flex-col lg:rounded-2xl lg:px-1.5 lg:py-2.5"
        >
          {/* Popup Trigger Group (Options + Details/Shortcuts) */}
          <div
            ref={dockPopupsRef}
            className="relative flex shrink-0 flex-row items-center gap-1.5 lg:flex-col"
          >
            <button
              ref={optionsTriggerRef}
              type="button"
              onClick={() =>
                setOpenDockMenu((prev) =>
                  prev === 'options' ? null : 'options',
                )
              }
              aria-label="Practice options"
              aria-expanded={openDockMenu === 'options'}
              aria-haspopup="menu"
              title="Scoring strategy & Cloze options"
              className={cn(
                'inline-flex h-7 w-7 items-center justify-center rounded-full border transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ginger',
                openDockMenu === 'options'
                  ? 'border-ginger bg-ginger text-paper-soft'
                  : 'border-ink/20 bg-paper-soft text-ink hover:border-ink hover:bg-paper-warm',
              )}
            >
              <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
            </button>

            <button
              ref={detailsTriggerRef}
              type="button"
              onClick={() =>
                setOpenDockMenu((prev) =>
                  prev === 'details' ? null : 'details',
                )
              }
              aria-label="Practice details"
              aria-expanded={openDockMenu === 'details'}
              aria-haspopup="menu"
              title="Keyboard shortcuts & details"
              className={cn(
                'inline-flex h-7 w-7 items-center justify-center rounded-full border transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ginger',
                openDockMenu === 'details'
                  ? 'border-ginger bg-ginger text-paper-soft'
                  : 'border-ink/20 bg-paper-soft text-ink hover:border-ink hover:bg-paper-warm',
              )}
            >
              <Info className="h-3.5 w-3.5" aria-hidden="true" />
            </button>

            {openDockMenu === 'options' ? (
              <div
                role="menu"
                aria-label="Practice options menu"
                className="absolute bottom-10 left-0 z-40 w-60 rounded-sm border border-ink/25 bg-paper-soft p-3 text-left shadow-[0_10px_24px_-8px_rgba(36,28,21,0.28)] lg:bottom-auto lg:left-auto lg:right-10 lg:top-0"
              >
                <p className="px-1.5 pb-1.5 font-mono text-[10px] font-bold uppercase tracking-[0.16em] text-ginger">
                  // SCORING STRATEGY
                </p>
                <div className="space-y-0.5">
                  {strategyOptions.map((opt) => {
                    const selected = strategy === opt.value
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        role="menuitemradio"
                        aria-checked={selected}
                        onClick={() => {
                          changePracticeConfig(
                            !selected,
                            () => setStrategy(opt.value),
                            optionsTriggerRef.current,
                          )
                        }}
                        className={cn(
                          'flex w-full items-center justify-between rounded-md px-2 py-1.5 text-left font-mono text-xs transition-colors',
                          selected
                            ? 'bg-ink font-bold text-paper-soft'
                            : 'text-ink hover:bg-paper-warm/80',
                        )}
                      >
                        <span>{opt.label}</span>
                        {selected ? (
                          <Check className="h-3.5 w-3.5" aria-hidden="true" />
                        ) : null}
                      </button>
                    )
                  })}
                </div>

                <div className="my-2.5 h-px bg-line/60" />

                <div className="space-y-1.5 px-1">
                  <div className="flex items-center justify-between">
                    <p className="font-mono text-[10px] font-bold uppercase tracking-[0.16em] text-ginger">
                      // CLOZE DIFFICULTY
                    </p>
                    {mode !== PRACTICE_MODES.CLOZE ? (
                      <span className="font-mono text-[9px] uppercase text-ink-muted">
                        Cloze only
                      </span>
                    ) : null}
                  </div>

                  <div
                    role="group"
                    aria-label="Cloze difficulty"
                    className="grid grid-cols-3 gap-1"
                  >
                    {DIFFICULTY_OPTIONS.map((opt) => {
                      const selected = difficulty === opt.value
                      return (
                        <button
                          key={opt.value}
                          type="button"
                          disabled={mode !== PRACTICE_MODES.CLOZE}
                          aria-pressed={selected}
                          onClick={() =>
                            changePracticeConfig(
                              !selected,
                              () => setDifficulty(opt.value),
                              optionsTriggerRef.current,
                            )
                          }
                          className={cn(
                            'rounded-full border px-2 py-1 font-mono text-[11px] font-bold transition-colors disabled:cursor-not-allowed disabled:opacity-45',
                            selected && mode === PRACTICE_MODES.CLOZE
                              ? 'border-ink bg-ink text-paper-soft'
                              : 'border-ink/20 bg-paper text-ink-muted hover:border-ink hover:text-ink',
                          )}
                        >
                          {opt.label}
                        </button>
                      )
                    })}
                  </div>
                </div>
              </div>
            ) : null}

            {openDockMenu === 'details' ? (
              <div
                role="menu"
                aria-label="Practice details menu"
                className="absolute bottom-10 left-0 z-40 w-64 rounded-sm border border-ink/25 bg-paper-soft p-3 text-left shadow-[0_10px_24px_-8px_rgba(36,28,21,0.28)] lg:bottom-auto lg:left-auto lg:right-10 lg:top-0"
              >
                <p className="px-1 pb-2 font-mono text-[10px] font-bold uppercase tracking-[0.16em] text-ginger">
                  // KEYBOARD SHORTCUTS
                </p>
                <ul className="space-y-1.5 px-1">
                  {SHORTCUT_ITEMS.map((item) => (
                    <li
                      key={item.keys}
                      className="flex items-center justify-between gap-2 text-xs text-ink"
                    >
                      <span className="text-ink-muted">{item.label}</span>
                      <kbd className="rounded border border-ink/25 bg-paper px-1.5 py-0.5 font-mono text-[10px] font-semibold text-ink">
                        {item.keys}
                      </kbd>
                    </li>
                  ))}
                </ul>

                <div className="my-2.5 h-px bg-line/60" />

                <div className="flex items-center justify-between px-1 font-mono text-[10px] text-ink-muted">
                  <span>ACTIVE SCORING</span>
                  <span className="font-semibold text-ink">
                    {activeStrategyLabel}
                  </span>
                </div>
              </div>
            ) : null}
          </div>

          <span
            aria-hidden="true"
            className="h-4 w-px shrink-0 bg-line/60 lg:h-px lg:w-4"
          />

          {/* Vertical Sentence Rail */}
          <div
            data-testid="practice-sentence-rail"
            aria-label="Sentence progress rail"
            className="flex max-h-64 min-w-0 flex-1 flex-row items-center gap-1.5 overflow-x-auto lg:flex-none lg:flex-col lg:overflow-y-auto"
          >
            {lesson.sentences.map((sentence, idx) => {
              const result = snapshot.resultsByIndex[sentence.index]
              const isActive =
                !permissions.showLessonSummary && snapshot.currentIndex === idx
              const isSubmitted = result?.status === ATTEMPT_STATUS.SUBMITTED
              const isSkipped = result?.status === ATTEMPT_STATUS.SKIPPED

              return (
                <button
                  key={sentence.index}
                  type="button"
                  disabled={
                    isActive ||
                    isStartingSession ||
                    permissions.showLessonSummary ||
                    isSubmitting ||
                    isFinishing
                  }
                  aria-current={isActive ? 'step' : undefined}
                  aria-label={`Jump to sentence ${idx + 1}`}
                  onClick={() => jumpToSentence(idx)}
                  className={cn(
                    'flex h-7 w-7 shrink-0 items-center justify-center rounded-full border font-mono text-[11px] font-bold transition-colors',
                    isActive
                      ? 'cursor-default border-ink bg-ink text-paper-soft'
                      : cn(
                        'disabled:cursor-not-allowed disabled:opacity-60',
                        isSubmitted
                          ? 'border-moss/50 bg-moss/15 text-moss hover:bg-moss/25'
                          : isSkipped
                            ? 'border-ochre/60 bg-ochre/18 text-ink hover:bg-ochre/30'
                            : 'border-ink/25 bg-paper-soft text-ink-muted hover:border-ink hover:text-ink',
                      ),
                  )}
                >
                  {idx + 1}
                </button>
              )
            })}
          </div>
        </aside>
      </div>
    )
  }

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col py-1">
      <StationeryFrame
        data-testid="practice-container"
        className="flex min-h-0 w-full flex-1 flex-col"
        innerClassName="flex min-h-0 flex-1 flex-col px-3 py-4 sm:px-5 sm:py-5"
      >
        {/* Compact Top-Left Lesson Stamp & subtle Top-Right Library link */}
        <div className="mb-3 flex shrink-0 items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <h1
              data-testid="lesson-stamp"
              title={stampLabel}
              className="inline-flex max-w-full -rotate-1 items-center gap-1.5 rounded-sm border-2 border-dashed border-ginger/70 bg-ginger/8 px-3 py-1 font-display text-base font-bold uppercase tracking-wider text-ginger-deep shadow-xs sm:text-lg"
            >
              <PawStampIcon
                className="h-3.5 w-3.5 shrink-0 text-ginger"
                aria-hidden="true"
              />
              <span className="truncate">{stampLabel}</span>
            </h1>
          </div>

          <ButtonLink
            to={ROUTES.LESSONS}
            variant="ghost"
            size="sm"
            className="shrink-0 whitespace-nowrap"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Back to Library</span>
          </ButtonLink>
        </div>

        {renderWorkspace()}
      </StationeryFrame>

      <ConfirmDialog
        open={isConfirmDialogOpen}
        title="Restart lesson with new settings?"
        description={`Changing practice settings restarts this lesson from the first sentence and clears ${pendingConfigConfirm?.scoredCount ?? 0} scored sentence${(pendingConfigConfirm?.scoredCount ?? 0) === 1 ? '' : 's'}.`}
        confirmLabel="Restart Lesson"
        cancelLabel="Keep Progress"
        returnFocusTo={pendingConfigConfirm?.returnFocusEl ?? null}
        onCancel={() => setPendingConfigConfirm(null)}
        onConfirm={() => {
          const action = pendingConfigConfirm
          setPendingConfigConfirm(null)
          action?.apply()
        }}
      />
    </div>
  )
}
