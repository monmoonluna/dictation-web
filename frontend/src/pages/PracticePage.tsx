import { useEffect, useState } from 'react'
import { AlertTriangle, RefreshCw } from 'lucide-react'
import { Badge } from '@/components/common/Badge'
import { Button } from '@/components/common/Button'
import { ButtonLink } from '@/components/common/ButtonLink'
import { Card } from '@/components/common/Card'
import { EmptyState } from '@/components/common/EmptyState'
import { LoadingState } from '@/components/common/LoadingState'
import { AudioSegmentController } from '@/features/practice/AudioSegmentController'
import { DictationInputBox } from '@/features/practice/DictationInputBox'
import { LessonSummaryPanel } from '@/features/practice/LessonSummaryPanel'
import { StateInspectorBadge } from '@/features/practice/StateInspectorBadge'
import { WordDiffViewer } from '@/features/practice/WordDiffViewer'
import { usePlayerStateMachine } from '@/hooks/usePlayerStateMachine'
import { ApiError } from '@/patterns/proxy'
import { ROUTES } from '@/routes/paths'
import { lessonService } from '@/services'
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
import { useParams } from 'react-router-dom'

interface LessonFetchState {
  key: string
  lesson: LessonDetail | null
  errorMessage: string | null
}

const STRATEGY_OPTIONS: ReadonlyArray<{
  value: ScoringStrategyKind
  label: string
}> = [
  { value: SCORING_STRATEGIES.WORD_BY_WORD, label: 'Word by Word' },
  { value: SCORING_STRATEGIES.EXACT_MATCH, label: 'Exact Match' },
  { value: SCORING_STRATEGIES.LEVENSHTEIN, label: 'Levenshtein' },
  { value: SCORING_STRATEGIES.WER, label: 'Word Error Rate (WER)' },
]

const DIFFICULTY_OPTIONS: ReadonlyArray<{
  value: PracticeDifficulty
  label: string
}> = [
  { value: PRACTICE_DIFFICULTIES.EASY, label: 'Easy (fewer blanks)' },
  { value: PRACTICE_DIFFICULTIES.NORMAL, label: 'Normal' },
  { value: PRACTICE_DIFFICULTIES.HARD, label: 'Hard (more blanks)' },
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
  const [difficulty, setDifficulty] = useState<PracticeDifficulty>(
    PRACTICE_DIFFICULTIES.NORMAL,
  )
  const [reloadCount, setReloadCount] = useState(0)
  const [fetchState, setFetchState] = useState<LessonFetchState>({
    key: '',
    lesson: null,
    errorMessage: null,
  })

  const requestKey = lessonId
    ? `${apiMode}:${authScope}:${lessonId}:${reloadCount}`
    : ''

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

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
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

  const renderWorkspace = () => {
    if (!lessonId) {
      return (
        <EmptyState
          title="No lesson selected"
          description="Pick a lesson from your library to start a dictation practice session."
          action={
            <ButtonLink to={ROUTES.LESSONS} variant="primary">
              Back to Library
            </ButtonLink>
          }
        />
      )
    }

    if (isLoadingLesson) {
      return <LoadingState label="Loading lesson transcript & audio..." />
    }

    if (lessonError || !lesson) {
      return (
        <EmptyState
          title="Could not load lesson"
          description={
            lessonError ??
            'The requested lesson could not be found or is unavailable.'
          }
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
          action={
            <ButtonLink to={ROUTES.LESSONS} variant="primary">
              Back to Library
            </ButtonLink>
          }
        />
      )
    }

    return (
      <div className="space-y-5">
        {/* Practice configuration bar */}
        <Card variant="note">
          <div className="flex flex-wrap items-end justify-between gap-4">
            {/* Mode toggle */}
            <div className="space-y-1.5">
              <p className="font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted">
                Practice Mode
              </p>
              <div
                role="group"
                aria-label="Practice mode"
                className="inline-flex rounded-full border border-ink/25 bg-paper p-1"
              >
                <button
                  type="button"
                  aria-pressed={mode === PRACTICE_MODES.FULL}
                  onClick={() => setMode(PRACTICE_MODES.FULL)}
                  className={cn(
                    'rounded-full px-3.5 py-1.5 font-mono text-xs font-bold transition-colors',
                    mode === PRACTICE_MODES.FULL
                      ? 'bg-ink text-paper-soft'
                      : 'text-ink-muted hover:text-ink',
                  )}
                >
                  Full Dictation
                </button>
                <button
                  type="button"
                  aria-pressed={mode === PRACTICE_MODES.CLOZE}
                  onClick={() => setMode(PRACTICE_MODES.CLOZE)}
                  className={cn(
                    'rounded-full px-3.5 py-1.5 font-mono text-xs font-bold transition-colors',
                    mode === PRACTICE_MODES.CLOZE
                      ? 'bg-ink text-paper-soft'
                      : 'text-ink-muted hover:text-ink',
                  )}
                >
                  Cloze Mode
                </button>
              </div>
            </div>

            {/* Strategy & Cloze difficulty selectors */}
            <div className="flex flex-wrap items-end gap-3">
              <label className="flex flex-col gap-1">
                <span className="font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted">
                  Scoring Strategy
                </span>
                <select
                  aria-label="Scoring strategy"
                  value={strategy}
                  onChange={(event) =>
                    setStrategy(event.target.value as ScoringStrategyKind)
                  }
                  className="rounded-sm border border-ink/30 bg-paper-soft px-3 py-1.5 font-mono text-xs font-semibold text-ink focus:border-ginger focus:outline-none"
                >
                  {STRATEGY_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </label>

              <label className="flex flex-col gap-1">
                <span className="font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted">
                  Cloze Difficulty
                </span>
                <select
                  aria-label="Cloze difficulty"
                  value={difficulty}
                  disabled={mode !== PRACTICE_MODES.CLOZE}
                  onChange={(event) =>
                    setDifficulty(event.target.value as PracticeDifficulty)
                  }
                  className={cn(
                    'rounded-sm border border-ink/30 bg-paper-soft px-3 py-1.5 font-mono text-xs font-semibold text-ink focus:border-ginger focus:outline-none',
                    mode !== PRACTICE_MODES.CLOZE &&
                      'cursor-not-allowed opacity-50',
                  )}
                >
                  {DIFFICULTY_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          </div>
        </Card>

        {/* Session error banner if POST /practice/sessions failed */}
        {sessionError ? (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-sm border border-brick/40 bg-brick/10 px-4 py-3 text-sm text-brick"
          >
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{sessionError}</span>
            </div>
            <Button variant="outline" size="sm" onClick={retrySession}>
              Retry Session
            </Button>
          </div>
        ) : isStartingSession ? (
          <LoadingState label="Preparing practice session..." />
        ) : (
          <div className="grid items-start gap-5 lg:grid-cols-12">
            {/* Main practice column */}
            <div className="space-y-5 lg:col-span-8">
              <AudioSegmentController
                sentence={snapshot.currentSentence}
                currentIndex={snapshot.currentIndex}
                totalSentences={snapshot.totalSentences}
                elapsedSeconds={elapsedSeconds}
                segmentDurationSeconds={segmentDurationSeconds}
                playbackSpeed={snapshot.playbackSpeed}
                audioKind={audioKind}
                permissions={permissions}
                onPlay={play}
                onPause={pause}
                onReplay={replay}
                onPrevSentence={prevSentence}
                onSpeedChange={setPlaybackSpeed}
              />

              {!permissions.showLessonSummary ? (
                <DictationInputBox
                  mode={snapshot.mode}
                  sentence={snapshot.currentSentence}
                  value={snapshot.currentInput}
                  hints={currentHints}
                  permissions={permissions}
                  isSubmitting={isSubmitting}
                  isLoadingHint={isLoadingHint}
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
                  totalSentences={snapshot.totalSentences}
                  permissions={permissions}
                  isFinishing={isFinishing}
                  onRestartLesson={() => {
                    void restartLesson()
                  }}
                />
              ) : null}
            </div>

            {/* Sidebar column: Sentence progress rail + live State Inspector */}
            <aside className="space-y-5 lg:col-span-4">
              <Card
                variant="note"
                commentTag="Progress"
                title="Sentence Rail"
              >
                <div
                  aria-label="Sentence progress rail"
                  className="flex flex-wrap gap-2"
                >
                  {lesson.sentences.map((sentence, idx) => {
                    const result = snapshot.resultsByIndex[sentence.index]
                    const isActive =
                      !permissions.showLessonSummary &&
                      snapshot.currentIndex === idx
                    const isSubmitted =
                      result?.status === ATTEMPT_STATUS.SUBMITTED
                    const isSkipped = result?.status === ATTEMPT_STATUS.SKIPPED

                    return (
                      <button
                        key={sentence.index}
                        type="button"
                        disabled={
                          permissions.showLessonSummary ||
                          isSubmitting ||
                          isFinishing
                        }
                        aria-current={isActive ? 'step' : undefined}
                        aria-label={`Jump to sentence ${idx + 1}`}
                        onClick={() => jumpToSentence(idx)}
                        className={cn(
                          'flex h-9 w-9 items-center justify-center rounded-sm border font-mono text-xs font-bold transition-colors disabled:cursor-not-allowed disabled:opacity-60',
                          isActive
                            ? 'border-ink bg-ink text-paper-soft'
                            : isSubmitted
                              ? 'border-moss/50 bg-moss/15 text-moss hover:bg-moss/25'
                              : isSkipped
                                ? 'border-ochre/60 bg-ochre/18 text-ink hover:bg-ochre/30'
                                : 'border-ink/25 bg-paper text-ink-muted hover:border-ink hover:text-ink',
                        )}
                      >
                        {idx + 1}
                      </button>
                    )
                  })}
                </div>
              </Card>

              <StateInspectorBadge snapshot={snapshot} />
            </aside>
          </div>
        )}
      </div>
    )
  }

  return (
    <div className="space-y-5">
      {/* Editorial header — preserved immediately for routing & deep links */}
      <div className="flex shrink-0 flex-wrap items-end justify-between gap-4 border-b border-line pb-4">
        <div>
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-display text-4xl font-bold uppercase tracking-wide text-ink sm:text-5xl">
              Practice Player
            </h1>
            {lessonId ? (
              <Badge tone="neutral">Lesson: {lessonId}</Badge>
            ) : null}
            {lesson?.level ? (
              <Badge tone="ginger">{lesson.level}</Badge>
            ) : null}
            {lesson ? (
              <Badge tone="neutral">
                {lesson.sourceKind.replaceAll('_', ' ')}
              </Badge>
            ) : null}
          </div>
          <p className="mt-1 text-sm text-ink-muted">
            {lesson
              ? lesson.title
              : 'Listen sentence by sentence, adjust playback speed, and check word-by-word accuracy.'}
          </p>
        </div>

        <ButtonLink to={ROUTES.LESSONS} variant="outline">
          Back to Library
        </ButtonLink>
      </div>

      {renderWorkspace()}
    </div>
  )
}
