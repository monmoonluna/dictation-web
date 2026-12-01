import { useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import {
  PLAYER_STATES,
  type PlayerSnapshot,
  type PlayerUiPermissions,
  type PracticeSentence,
} from '@/patterns/state'
import {
  ATTEMPT_STATUS,
  PRACTICE_MODES,
  SCORING_STRATEGIES,
  WORD_DIFF_STATUS,
  type PracticeHint,
  type PracticeSessionSummary,
  type SentenceScoreResult,
} from '@/types'
import { AudioSegmentController } from '../AudioSegmentController'
import { buildClozeSlots, reconstructClozeText } from '../clozeUtils'
import { DictationInputBox } from '../DictationInputBox'
import { LessonSummaryPanel } from '../LessonSummaryPanel'
import { StateInspectorBadge } from '../StateInspectorBadge'
import { WordDiffViewer } from '../WordDiffViewer'

const BASE_PERMISSIONS: PlayerUiPermissions = {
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
  canRestartLesson: false,
  showFeedbackDiff: false,
  showLessonSummary: false,
}

const SAMPLE_SENTENCE: PracticeSentence = {
  index: 0,
  text: 'Welcome to "London," friend!',
  startSeconds: 5,
  endSeconds: 12,
  clozeIndexes: [2],
}

describe('clozeUtils', () => {
  it('isolates leading and trailing punctuation around cloze blank words', () => {
    const slots = buildClozeSlots('Welcome to "London," friend!', [2])

    expect(slots).toHaveLength(4)
    expect(slots[2]).toEqual({
      tokenIndex: 2,
      leadingPunctuation: '"',
      coreWord: 'London',
      trailingPunctuation: ',"',
      isBlank: true,
    })
    expect(slots[0]?.isBlank).toBe(false)
    expect(slots[3]?.trailingPunctuation).toBe('!')
  })

  it('reconstructs full text preserving punctuation and omitting empty blanks without double spaces', () => {
    const slots = buildClozeSlots('Welcome to "London," friend!', [2])

    expect(reconstructClozeText(slots, { 2: '  London  ' })).toBe(
      'Welcome to "London," friend!',
    )
    expect(reconstructClozeText(slots, { 2: '' })).toBe('Welcome to friend!')
    expect(reconstructClozeText(slots, { 2: '   ' })).toBe('Welcome to friend!')
  })
})

describe('AudioSegmentController', () => {
  it('gates transport buttons strictly by permissions and updates speed', async () => {
    const user = userEvent.setup()
    const onPlay = vi.fn()
    const onPause = vi.fn()
    const onReplay = vi.fn()
    const onPrevSentence = vi.fn()
    const onSpeedChange = vi.fn()

    render(
      <AudioSegmentController
        sentence={SAMPLE_SENTENCE}
        currentIndex={1}
        totalSentences={4}
        elapsedSeconds={2.5}
        segmentDurationSeconds={7}
        playbackSpeed={1.0}
        audioKind="speech_clock"
        permissions={{
          ...BASE_PERMISSIONS,
          canPlay: true,
          canPause: false,
          canReplay: true,
          canPrevSentence: true,
        }}
        onPlay={onPlay}
        onPause={onPause}
        onReplay={onReplay}
        onPrevSentence={onPrevSentence}
        onSpeedChange={onSpeedChange}
      />,
    )

    expect(screen.getByText('00:05')).toBeInTheDocument()
    expect(screen.getByText('00:12')).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /^play sentence$/i }),
    ).toBeEnabled()
    expect(
      screen.getByRole('button', { name: /^pause playback$/i }),
    ).toBeDisabled()
    expect(
      screen.getByRole('button', { name: /^replay sentence$/i }),
    ).toBeEnabled()
    expect(
      screen.getByRole('button', { name: /^previous sentence$/i }),
    ).toBeEnabled()

    await user.click(screen.getByRole('button', { name: /^play sentence$/i }))
    await user.click(screen.getByRole('button', { name: /^replay sentence$/i }))
    await user.click(
      screen.getByRole('button', { name: /^previous sentence$/i }),
    )
    await user.click(screen.getByRole('button', { name: '0.75x' }))

    expect(onPlay).toHaveBeenCalledTimes(1)
    expect(onReplay).toHaveBeenCalledTimes(1)
    expect(onPrevSentence).toHaveBeenCalledTimes(1)
    expect(onSpeedChange).toHaveBeenCalledWith(0.75)
  })
})

describe('DictationInputBox', () => {
  it('gates textarea, Submit, Hint, and Skip controls by permissions and busy flags in full mode', () => {
    const hints: PracticeHint[] = [
      { level: 1, text: '4 words', hintsUsed: 1 },
      { level: 2, text: 'w****** t* l***** f*****', hintsUsed: 2 },
    ]

    render(
      <DictationInputBox
        mode={PRACTICE_MODES.FULL}
        sentence={SAMPLE_SENTENCE}
        value="Welcome to London"
        hints={hints}
        permissions={{
          ...BASE_PERMISSIONS,
          canTypeInput: false,
          canSubmit: true,
          canUseHint: true,
          canSkip: true,
        }}
        isSubmitting={true}
        isLoadingHint={false}
        onInputChange={vi.fn()}
        onSubmit={vi.fn()}
        onSkip={vi.fn()}
        onRequestHint={vi.fn()}
      />,
    )

    expect(screen.getByLabelText(/dictation input/i)).toBeDisabled()
    expect(
      screen.getByRole('button', { name: /submit answer/i }),
    ).toBeDisabled()
    expect(screen.getByRole('button', { name: /skip/i })).toBeDisabled()
    expect(screen.getByRole('button', { name: /hint/i })).toBeEnabled()
    expect(screen.getByText(/level 1/i)).toBeInTheDocument()
    expect(screen.getByText('4 words')).toBeInTheDocument()
    expect(screen.getByText(/level 2/i)).toBeInTheDocument()
  })

  it('renders inline inputs only for cloze blanks and reconstructs full text on change', async () => {
    const user = userEvent.setup()
    const onInputChange = vi.fn()

    function ControlledClozeHarness() {
      const [val, setVal] = useState('')
      return (
        <DictationInputBox
          mode={PRACTICE_MODES.CLOZE}
          sentence={SAMPLE_SENTENCE}
          value={val}
          hints={[]}
          permissions={{
            ...BASE_PERMISSIONS,
            canTypeInput: true,
            canSubmit: val.trim().length > 0,
            canUseHint: true,
            canSkip: true,
          }}
          isSubmitting={false}
          isLoadingHint={false}
          onInputChange={(next) => {
            setVal(next)
            onInputChange(next)
          }}
          onSubmit={vi.fn()}
          onSkip={vi.fn()}
          onRequestHint={vi.fn()}
        />
      )
    }

    render(<ControlledClozeHarness />)

    const blankInputs = screen.getAllByRole('textbox')
    expect(blankInputs).toHaveLength(1)

    await user.type(blankInputs[0]!, 'London')

    expect(onInputChange).toHaveBeenLastCalledWith(
      'Welcome to "London," friend!',
    )
  })
})

describe('WordDiffViewer', () => {
  it('renders all four word diff operations and gates Retry and Finish Lesson by permissions', async () => {
    const user = userEvent.setup()
    const onRetrySentence = vi.fn()
    const onNextSentence = vi.fn()

    const result: SentenceScoreResult = {
      attemptId: 'att-1',
      lessonId: 'daily-coffee-talk',
      sentenceIndex: 2,
      strategy: SCORING_STRATEGIES.WORD_BY_WORD,
      mode: PRACTICE_MODES.FULL,
      status: ATTEMPT_STATUS.SUBMITTED,
      score: 0.5,
      scorePercent: 50,
      userInput: 'Welcome two extra friend',
      wordDiff: [
        {
          op: WORD_DIFF_STATUS.CORRECT,
          expected: 'welcome',
          actual: 'welcome',
          position: 0,
        },
        {
          op: WORD_DIFF_STATUS.WRONG,
          expected: 'to',
          actual: 'two',
          position: 1,
        },
        {
          op: WORD_DIFF_STATUS.MISSING,
          expected: 'london',
          actual: null,
          position: 2,
        },
        {
          op: WORD_DIFF_STATUS.EXTRA,
          expected: null,
          actual: 'extra',
          position: 3,
        },
      ],
      errorSummary: { wrong: 1, missing: 1, extra: 1 },
      details: {},
      clozeIndexes: [],
      hintsUsed: 0,
      createdAt: '2026-12-01T00:00:00Z',
    }

    const { container } = render(
      <WordDiffViewer
        result={result}
        referenceText="Welcome to London friend"
        isLastSentence={true}
        permissions={{
          ...BASE_PERMISSIONS,
          canRetrySentence: true,
          canNextSentence: true,
          showFeedbackDiff: true,
        }}
        isFinishing={false}
        onRetrySentence={onRetrySentence}
        onNextSentence={onNextSentence}
      />,
    )

    expect(screen.getByText('50%')).toBeInTheDocument()
    expect(
      container.querySelector('[data-diff-op="correct"]'),
    ).toHaveTextContent('welcome')
    expect(container.querySelector('[data-diff-op="wrong"]')).toHaveTextContent(
      'two',
    )
    expect(container.querySelector('[data-diff-op="wrong"]')).toHaveTextContent(
      'to',
    )
    expect(
      container.querySelector('[data-diff-op="missing"]'),
    ).toHaveTextContent('london')
    expect(container.querySelector('[data-diff-op="extra"]')).toHaveTextContent(
      'extra',
    )

    await user.click(screen.getByRole('button', { name: /retry sentence/i }))
    await user.click(screen.getByRole('button', { name: /finish lesson/i }))

    expect(onRetrySentence).toHaveBeenCalledTimes(1)
    expect(onNextSentence).toHaveBeenCalledTimes(1)
  })
})

describe('StateInspectorBadge', () => {
  it('shows active state class, 5-state rail, and live PlayerUiPermissions matrix', () => {
    const snapshot: PlayerSnapshot = {
      stateName: PLAYER_STATES.WAITING_INPUT,
      stateClassName: 'WaitingInputState',
      currentIndex: 0,
      totalSentences: 3,
      currentSentence: SAMPLE_SENTENCE,
      currentInput: 'Welcome',
      playbackSpeed: 1.0,
      mode: PRACTICE_MODES.FULL,
      strategy: SCORING_STRATEGIES.WORD_BY_WORD,
      currentResult: null,
      resultsByIndex: {},
      hintsByIndex: {},
      sessionSummary: null,
      permissions: {
        ...BASE_PERMISSIONS,
        canPlay: true,
        canReplay: true,
        canTypeInput: true,
        canSubmit: true,
        canUseHint: true,
        canSkip: true,
      },
      replayNonce: 1,
    }

    render(<StateInspectorBadge snapshot={snapshot} />)

    expect(screen.getByText('WaitingInputState')).toBeInTheDocument()
    expect(screen.getByText('canSubmit')).toBeInTheDocument()
    expect(screen.getByTestId('perm-canSubmit')).toHaveTextContent('true')
    expect(screen.getByTestId('perm-canPause')).toHaveTextContent('false')
    expect(
      screen.getByTestId(`state-rail-${PLAYER_STATES.WAITING_INPUT}`),
    ).toHaveAttribute('aria-current', 'step')
  })
})

describe('LessonSummaryPanel', () => {
  it('renders overall score, completed vs skipped counts, weakest sentence, and triggers restart', async () => {
    const user = userEvent.setup()
    const onRestartLesson = vi.fn()

    const summary: PracticeSessionSummary = {
      sessionId: 'sess-1',
      lessonId: 'daily-coffee-talk',
      strategy: SCORING_STRATEGIES.WORD_BY_WORD,
      totalScore: 0.72,
      totalScorePercent: 72,
      finishedAt: '2026-12-01T00:00:00Z',
      weakestSentenceIndex: 1,
      sentences: [
        {
          sentenceIndex: 0,
          score: 1,
          status: ATTEMPT_STATUS.SUBMITTED,
          attempts: 1,
          wordDiff: [],
        },
        {
          sentenceIndex: 1,
          score: 0.44,
          status: ATTEMPT_STATUS.SUBMITTED,
          attempts: 2,
          wordDiff: [],
        },
        {
          sentenceIndex: 2,
          score: 0,
          status: ATTEMPT_STATUS.SKIPPED,
          attempts: 1,
          wordDiff: [],
        },
      ],
    }

    render(
      <MemoryRouter>
        <LessonSummaryPanel
          lessonTitle="Ordering Coffee Like a Local in London"
          summary={summary}
          resultsByIndex={{}}
          totalSentences={3}
          permissions={{
            ...BASE_PERMISSIONS,
            canRestartLesson: true,
            showLessonSummary: true,
          }}
          isFinishing={false}
          onRestartLesson={onRestartLesson}
        />
      </MemoryRouter>,
    )

    expect(screen.getByTestId('summary-overall-score')).toHaveTextContent('72%')
    expect(screen.getByTestId('summary-completed-count')).toHaveTextContent('2')
    expect(screen.getByTestId('summary-skipped-count')).toHaveTextContent('1')
    expect(screen.getByText(/focus next on/i)).toHaveTextContent(
      'Sentence #2',
    )

    await user.click(screen.getByRole('button', { name: /restart lesson/i }))
    expect(onRestartLesson).toHaveBeenCalledTimes(1)
  })
})
