import { useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import {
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
import {
  buildClozeSlots,
  buildWordSlots,
  reconstructClozeText,
  reconstructWordInput,
} from '../clozeUtils'
import { DictationInputBox } from '../DictationInputBox'
import { LessonSummaryPanel } from '../LessonSummaryPanel'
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

  it('numbers punctuation-only tokens like backend text.split() so cloze indexes align', () => {
    // Backend: ['Rock', '&', 'roll', 'is', 'here'] -> normal step 3 -> [1, 4]
    const slots = buildClozeSlots('Rock & roll is here', [1, 4])

    expect(slots.map((slot) => slot.tokenIndex)).toEqual([0, 1, 2, 3, 4])
    // '&' stays visible and its blank shifts onto the next word-bearing token ('roll')
    expect(slots[1]).toMatchObject({ leadingPunctuation: '&', isBlank: false })
    expect(slots[2]).toMatchObject({ coreWord: 'roll', isBlank: true })
    expect(slots[4]).toMatchObject({ coreWord: 'here', isBlank: true })

    const fullSlots = buildWordSlots('Rock & roll', PRACTICE_MODES.FULL, [])
    expect(fullSlots.map((slot) => slot.coreWord)).toEqual(['Rock', 'roll'])
  })

  it('reconstructs full text preserving punctuation and omitting empty blanks without double spaces', () => {
    const slots = buildClozeSlots('Welcome to "London," friend!', [2])

    expect(reconstructClozeText(slots, { 2: '  London  ' })).toBe(
      'Welcome to "London," friend!',
    )
    expect(reconstructClozeText(slots, { 2: '' })).toBe('Welcome to friend!')
    expect(reconstructClozeText(slots, { 2: '   ' })).toBe('Welcome to friend!')
  })

  it('builds punctuation-free blank slots for every word in full mode and reconstructs cleanly', () => {
    const slots = buildWordSlots(
      'Welcome to "London," friend!',
      PRACTICE_MODES.FULL,
      [],
    )

    expect(slots).toHaveLength(4)
    expect(slots.every((slot) => slot.isBlank)).toBe(true)
    expect(
      slots.every(
        (slot) =>
          slot.leadingPunctuation === '' && slot.trailingPunctuation === '',
      ),
    ).toBe(true)

    expect(reconstructWordInput(slots, PRACTICE_MODES.FULL, {})).toBe('')
    expect(
      reconstructWordInput(slots, PRACTICE_MODES.FULL, { 0: '   ', 1: '' }),
    ).toBe('')
    expect(
      reconstructWordInput(slots, PRACTICE_MODES.FULL, {
        0: 'Welcome',
        1: 'to',
        2: 'London',
        3: 'friend',
      }),
    ).toBe('Welcome to London friend')
  })

  it('preserves accented and non-ASCII Unicode words in Cloze and Full word slots', () => {
    const clozeSlots = buildClozeSlots('Visit "café," friend!', [1])
    expect(clozeSlots[1]).toEqual({
      tokenIndex: 1,
      leadingPunctuation: '"',
      coreWord: 'café',
      trailingPunctuation: ',"',
      isBlank: true,
    })

    const fullSlots = buildWordSlots(
      'Xin chào café!',
      PRACTICE_MODES.FULL,
      [],
    )
    expect(fullSlots.map((slot) => slot.coreWord)).toEqual([
      'Xin',
      'chào',
      'café',
    ])
  })

  it('shifts punctuation-targeted cloze indexes onto the nearest word-bearing token', () => {
    // Index 2 is "--"; should shift forward to index 3 ("then") while keeping "--" visible
    const forward = buildClozeSlots('He paused -- then spoke again', [2])
    expect(forward[2]).toMatchObject({
      tokenIndex: 2,
      leadingPunctuation: '--',
      isBlank: false,
    })
    expect(forward[3]).toMatchObject({
      tokenIndex: 3,
      coreWord: 'then',
      isBlank: true,
    })
    expect(reconstructClozeText(forward, { 3: 'then' })).toBe(
      'He paused -- then spoke again',
    )

    // Trailing punctuation-only token at index 2 ("...") shifts backward to index 1 ("now")
    const backward = buildClozeSlots('Stop now ...', [2])
    expect(backward[2]?.isBlank).toBe(false)
    expect(backward[1]).toMatchObject({
      tokenIndex: 1,
      coreWord: 'now',
      isBlank: true,
    })

    // Two-pass resolution: punctuation target at 1 must not steal directly targeted word at 3
    const twoPass = buildClozeSlots('Wait -- -- now', [1, 3])
    expect(twoPass.filter((s) => s.isBlank).map((s) => s.coreWord)).toEqual([
      'Wait',
      'now',
    ])
  })

  it('normalizes NFD sentences to NFC and keeps attached combining marks inside coreWord', () => {
    const nfcSlots = buildClozeSlots('Tôi đi chợ'.normalize('NFC'), [2])
    const nfdSlots = buildClozeSlots('Tôi đi chợ'.normalize('NFD'), [2])

    expect(nfdSlots).toEqual(nfcSlots)
    expect(nfdSlots[2]).toEqual({
      tokenIndex: 2,
      leadingPunctuation: '',
      coreWord: 'chợ',
      trailingPunctuation: '',
      isBlank: true,
    })
    // Unaccented learner input must not have the answer's diacritics appended
    expect(reconstructClozeText(nfdSlots, { 2: 'cho' })).toBe('Tôi đi cho')

    // NFD English loanword with diacritic & punctuation
    const cafeNfd = buildClozeSlots('Visit "café," friend!'.normalize('NFD'), [1])
    expect(cafeNfd[1]).toEqual({
      tokenIndex: 1,
      leadingPunctuation: '"',
      coreWord: 'café',
      trailingPunctuation: ',"',
      isBlank: true,
    })

    // Non-precomposed combining marks stay in coreWord; trailing emoji variation selector is stripped
    const hindiSlots = buildClozeSlots('हिन्दी hi❤️', [0, 1])
    expect(hindiSlots[0]).toMatchObject({
      coreWord: 'हिन्दी',
      trailingPunctuation: '',
      isBlank: true,
    })
    expect(hindiSlots[1]).toMatchObject({
      coreWord: 'hi',
      trailingPunctuation: '❤️',
      isBlank: true,
    })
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

    const { container, rerender } = render(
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

    expect(container.querySelector('section')).toBeNull()
    expect(screen.getByTestId('practice-audio-section')).toBeInTheDocument()
    expect(screen.getByTestId('practice-controls-section')).toBeInTheDocument()
    expect(screen.getByText('00:05')).toBeInTheDocument()
    expect(screen.getByText('00:12')).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /^play sentence$/i }),
    ).toBeEnabled()
    expect(
      screen.queryByRole('button', { name: /^pause playback$/i }),
    ).not.toBeInTheDocument()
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

    // Single Play/Pause toggle switches to Pause when canPause is true
    rerender(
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
          canPlay: false,
          canPause: true,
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
    expect(
      screen.queryByRole('button', { name: /^play sentence$/i }),
    ).not.toBeInTheDocument()
    const pauseBtn = screen.getByRole('button', { name: /^pause playback$/i })
    expect(pauseBtn).toBeEnabled()
    await user.click(pauseBtn)
    expect(onPause).toHaveBeenCalledTimes(1)

    // Both false (Reviewing/Finished) renders disabled Play button
    rerender(
      <AudioSegmentController
        sentence={SAMPLE_SENTENCE}
        currentIndex={1}
        totalSentences={4}
        elapsedSeconds={2.5}
        segmentDurationSeconds={7}
        playbackSpeed={1.0}
        audioKind="speech_clock"
        permissions={{ ...BASE_PERMISSIONS }}
        onPlay={onPlay}
        onPause={onPause}
        onReplay={onReplay}
        onPrevSentence={onPrevSentence}
        onSpeedChange={onSpeedChange}
      />,
    )
    expect(
      screen.getByRole('button', { name: /^play sentence$/i }),
    ).toBeDisabled()

    // isSessionSyncing disables the Pause toggle even while canPause is true
    rerender(
      <AudioSegmentController
        sentence={SAMPLE_SENTENCE}
        currentIndex={1}
        totalSentences={4}
        elapsedSeconds={2.5}
        segmentDurationSeconds={7}
        playbackSpeed={1.0}
        audioKind="speech_clock"
        permissions={{ ...BASE_PERMISSIONS, canPause: true }}
        isSessionSyncing={true}
        onPlay={onPlay}
        onPause={onPause}
        onReplay={onReplay}
        onPrevSentence={onPrevSentence}
        onSpeedChange={onSpeedChange}
      />,
    )
    expect(
      screen.getByRole('button', { name: /^pause playback$/i }),
    ).toBeDisabled()
  })
})

describe('DictationInputBox', () => {
  it('renders frameless underline word slots with no textarea and gates controls by permissions in full mode', () => {
    const hints: PracticeHint[] = [
      { level: 1, text: '4 words', hintsUsed: 1 },
      { level: 2, text: 'w****** t* l***** f*****', hintsUsed: 2 },
    ]

    const { container } = render(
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

    expect(container.querySelector('textarea')).toBeNull()
    expect(container.querySelector('section')).toBeNull()

    const wordInputs = screen.getAllByRole('textbox')
    expect(wordInputs).toHaveLength(4)
    for (const input of wordInputs) {
      expect(input).toBeDisabled()
    }
    expect(
      screen.getByRole('button', { name: /submit answer/i }),
    ).toBeDisabled()
    expect(screen.getByRole('button', { name: /skip/i })).toBeDisabled()
    expect(screen.getByRole('button', { name: /hint/i })).toBeEnabled()
    expect(screen.getByText(/level 1/i)).toBeInTheDocument()
    expect(screen.getByText('4 words')).toBeInTheDocument()
    expect(screen.getByText(/level 2/i)).toBeInTheDocument()
  })

  it('advances focus on Space, retreats on Backspace in empty slot, clears to empty string, and distributes pasted phrases', async () => {
    const user = userEvent.setup()
    const onInputChange = vi.fn()

    function ControlledFullHarness() {
      const [val, setVal] = useState('')
      return (
        <DictationInputBox
          mode={PRACTICE_MODES.FULL}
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

    render(<ControlledFullHarness />)

    const wordInputs = screen.getAllByRole('textbox')
    expect(wordInputs).toHaveLength(4)

    // Space advances focus from slot 0 -> slot 1 -> slot 2
    await user.click(wordInputs[0]!)
    await user.type(wordInputs[0]!, 'Welcome to ')
    expect(document.activeElement).toBe(wordInputs[2])
    expect(onInputChange).toHaveBeenLastCalledWith('Welcome to')

    // Backspace on empty slot 2 steps focus back to slot 1
    await user.keyboard('{Backspace}')
    expect(document.activeElement).toBe(wordInputs[1])

    // Clearing remaining words resets emitted value to ''
    await user.clear(wordInputs[1]!)
    await user.clear(wordInputs[0]!)
    expect(onInputChange).toHaveBeenLastCalledWith('')

    // Pasting multi-word phrase distributes words across slots (keeping overflow in last slot)
    await user.click(wordInputs[0]!)
    await user.paste('Welcome to London friend extra')
    expect(wordInputs[0]).toHaveValue('Welcome')
    expect(wordInputs[1]).toHaveValue('to')
    expect(wordInputs[2]).toHaveValue('London')
    expect(wordInputs[3]).toHaveValue('friend extra')
    expect(onInputChange).toHaveBeenLastCalledWith(
      'Welcome to London friend extra',
    )
  })

  it('renders inline inputs only for cloze blanks while preserving context words and punctuation', async () => {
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
    expect(screen.getByText('Welcome')).toBeInTheDocument()
    expect(screen.getByText('friend!')).toBeInTheDocument()

    await user.type(blankInputs[0]!, 'London')

    expect(onInputChange).toHaveBeenLastCalledWith(
      'Welcome to "London," friend!',
    )
  })

  it('handles 1-word Cloze sentences consistently and renders a fallback input for 0-alphanumeric sentences', async () => {
    const user = userEvent.setup()
    const onInputChange = vi.fn()

    function OneWordClozeHarness() {
      const [val, setVal] = useState('')
      return (
        <DictationInputBox
          mode={PRACTICE_MODES.CLOZE}
          sentence={{
            index: 0,
            text: 'Hello!',
            startSeconds: 0,
            endSeconds: 2,
            clozeIndexes: [0],
          }}
          value={val}
          hints={[]}
          permissions={{ ...BASE_PERMISSIONS, canTypeInput: true }}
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

    const { unmount } = render(<OneWordClozeHarness />)
    expect(
      screen.getByRole('group', { name: /cloze dictation blanks/i }),
    ).toBeInTheDocument()
    const input = screen.getByRole('textbox')
    await user.type(input, 'Hello')
    expect(onInputChange).toHaveBeenLastCalledWith('Hello!')

    unmount()

    // 0-alphanumeric sentence must still expose 1 fallback underline input
    const onFallbackChange = vi.fn()
    render(
      <DictationInputBox
        mode={PRACTICE_MODES.FULL}
        sentence={{
          index: 1,
          text: '...',
          startSeconds: 0,
          endSeconds: 1,
          clozeIndexes: [],
        }}
        value=""
        hints={[]}
        permissions={{ ...BASE_PERMISSIONS, canTypeInput: true }}
        isSubmitting={false}
        isLoadingHint={false}
        onInputChange={onFallbackChange}
        onSubmit={vi.fn()}
        onSkip={vi.fn()}
        onRequestHint={vi.fn()}
      />,
    )
    expect(screen.getAllByRole('textbox')).toHaveLength(1)
  })

  it('blocks leading spaces on an empty last slot so Backspace still steps back cleanly', async () => {
    const user = userEvent.setup()

    function ControlledLastSlotHarness() {
      const [val, setVal] = useState('')
      return (
        <DictationInputBox
          mode={PRACTICE_MODES.FULL}
          sentence={SAMPLE_SENTENCE}
          value={val}
          hints={[]}
          permissions={{ ...BASE_PERMISSIONS, canTypeInput: true }}
          isSubmitting={false}
          isLoadingHint={false}
          onInputChange={setVal}
          onSubmit={vi.fn()}
          onSkip={vi.fn()}
          onRequestHint={vi.fn()}
        />
      )
    }

    render(<ControlledLastSlotHarness />)
    const wordInputs = screen.getAllByRole('textbox')

    await user.type(wordInputs[0]!, 'Welcome')
    await user.click(wordInputs[3]!)
    await user.keyboard('   ')
    expect(wordInputs[3]).toHaveValue('')

    await user.keyboard('{Backspace}')
    expect(document.activeElement).toBe(wordInputs[2])
  })

  it('hydrates underline slots when mounted with an initial non-empty controlled value', () => {
    render(
      <DictationInputBox
        mode={PRACTICE_MODES.FULL}
        sentence={SAMPLE_SENTENCE}
        value="Welcome to London"
        hints={[]}
        permissions={{ ...BASE_PERMISSIONS, canTypeInput: true }}
        isSubmitting={false}
        isLoadingHint={false}
        onInputChange={vi.fn()}
        onSubmit={vi.fn()}
        onSkip={vi.fn()}
        onRequestHint={vi.fn()}
      />,
    )

    const wordInputs = screen.getAllByRole('textbox')
    expect(wordInputs[0]).toHaveValue('Welcome')
    expect(wordInputs[1]).toHaveValue('to')
    expect(wordInputs[2]).toHaveValue('London')
    expect(wordInputs[3]).toHaveValue('')
  })

  it('renders uniform baseline slot widths independent of answer lengths and grows only with typed input', async () => {
    const user = userEvent.setup()
    const varyingLengthSentence: PracticeSentence = {
      index: 0,
      text: 'A extraordinarily brief vocabulary',
      startSeconds: 0,
      endSeconds: 4,
      clozeIndexes: [],
    }

    function ControlledWidthHarness() {
      const [val, setVal] = useState('')
      return (
        <DictationInputBox
          mode={PRACTICE_MODES.FULL}
          sentence={varyingLengthSentence}
          value={val}
          hints={[]}
          permissions={{ ...BASE_PERMISSIONS, canTypeInput: true }}
          isSubmitting={false}
          isLoadingHint={false}
          onInputChange={setVal}
          onSubmit={vi.fn()}
          onSkip={vi.fn()}
          onRequestHint={vi.fn()}
        />
      )
    }

    render(<ControlledWidthHarness />)
    const wordInputs = screen.getAllByRole('textbox')
    expect(wordInputs).toHaveLength(4)

    // All empty slots share the same uniform baseline width (7ch), leaking zero word-length info
    for (const input of wordInputs) {
      expect((input as HTMLInputElement).style.width).toBe('7ch')
    }

    // Typing a longer word expands only that slot based on the typed value
    await user.type(wordInputs[0]!, 'international')
    expect((wordInputs[0] as HTMLInputElement).style.width).toBe('15ch')
    expect((wordInputs[1] as HTMLInputElement).style.width).toBe('7ch')
  })

  it('surfaces a status notice instead of silently switching when server clozeIndexes cannot be honoured or is empty', () => {
    const { rerender } = render(
      <DictationInputBox
        mode={PRACTICE_MODES.CLOZE}
        sentence={{
          index: 0,
          text: 'Hello world',
          startSeconds: 0,
          endSeconds: 3,
          clozeIndexes: [99],
        }}
        value=""
        hints={[]}
        permissions={{ ...BASE_PERMISSIONS, canTypeInput: true }}
        isSubmitting={false}
        isLoadingHint={false}
        onInputChange={vi.fn()}
        onSubmit={vi.fn()}
        onSkip={vi.fn()}
        onRequestHint={vi.fn()}
      />,
    )

    expect(screen.getByRole('status')).toHaveTextContent(
      /cloze blanks.*full dictation/i,
    )
    expect(
      screen.getByRole('group', { name: /dictation input/i }),
    ).toBeInTheDocument()
    expect(screen.getAllByRole('textbox')).toHaveLength(2)

    // Empty clozeIndexes while in Cloze Mode also surfaces the status notice
    rerender(
      <DictationInputBox
        mode={PRACTICE_MODES.CLOZE}
        sentence={{
          index: 1,
          text: 'Hello world',
          startSeconds: 0,
          endSeconds: 3,
          clozeIndexes: [],
        }}
        value=""
        hints={[]}
        permissions={{ ...BASE_PERMISSIONS, canTypeInput: true }}
        isSubmitting={false}
        isLoadingHint={false}
        onInputChange={vi.fn()}
        onSubmit={vi.fn()}
        onSkip={vi.fn()}
        onRequestHint={vi.fn()}
      />,
    )
    expect(screen.getByRole('status')).toHaveTextContent(
      /cloze blanks.*full dictation/i,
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

    expect(container.querySelector('section')).toBeNull()
    expect(screen.getByTestId('practice-diff-section')).toBeInTheDocument()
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

    const { container } = render(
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

    expect(container.querySelector('section')).toBeNull()
    expect(screen.getByTestId('practice-summary-section')).toBeInTheDocument()
    expect(screen.getByTestId('summary-overall-score')).toHaveTextContent('72%')
    expect(screen.getByTestId('summary-completed-count')).toHaveTextContent('2')
    expect(screen.getByTestId('summary-skipped-count')).toHaveTextContent('1')
    expect(screen.getByText(/focus next on/i)).toHaveTextContent(
      'Sentence #2',
    )

    await user.click(screen.getByRole('button', { name: /restart lesson/i }))
    expect(onRestartLesson).toHaveBeenCalledTimes(1)
  })

  it('builds fallback rows keyed by sentence.index for non-zero-based sentence indexes', () => {
    const oneBasedSentences: PracticeSentence[] = [
      { index: 1, text: 'First', startSeconds: 0, endSeconds: 3, clozeIndexes: [] },
      { index: 2, text: 'Second', startSeconds: 3, endSeconds: 6, clozeIndexes: [] },
    ]
    const resultsByIndex: Record<number, SentenceScoreResult> = {
      1: {
        attemptId: 'att-1',
        lessonId: 'l1',
        sentenceIndex: 1,
        strategy: SCORING_STRATEGIES.WORD_BY_WORD,
        mode: PRACTICE_MODES.FULL,
        status: ATTEMPT_STATUS.SUBMITTED,
        score: 1,
        scorePercent: 100,
        userInput: 'First',
        wordDiff: [],
        errorSummary: { correct: 1, wrong: 0, missing: 0, extra: 0 },
        details: {},
        clozeIndexes: [],
        hintsUsed: 0,
        createdAt: '2026-12-02T00:00:00Z',
      },
      2: {
        attemptId: 'att-2',
        lessonId: 'l1',
        sentenceIndex: 2,
        strategy: SCORING_STRATEGIES.WORD_BY_WORD,
        mode: PRACTICE_MODES.FULL,
        status: ATTEMPT_STATUS.SUBMITTED,
        score: 0.5,
        scorePercent: 50,
        userInput: 'Sec',
        wordDiff: [],
        errorSummary: { correct: 0, wrong: 1, missing: 0, extra: 0 },
        details: {},
        clozeIndexes: [],
        hintsUsed: 0,
        createdAt: '2026-12-02T00:00:00Z',
      },
    }

    render(
      <MemoryRouter>
        <LessonSummaryPanel
          lessonTitle="1-Based Lesson"
          summary={null}
          resultsByIndex={resultsByIndex}
          sentences={oneBasedSentences}
          totalSentences={2}
          permissions={{
            ...BASE_PERMISSIONS,
            canRestartLesson: true,
            showLessonSummary: true,
          }}
          isFinishing={false}
          onRestartLesson={vi.fn()}
        />
      </MemoryRouter>,
    )

    expect(screen.getByTestId('summary-overall-score')).toHaveTextContent('75%')
    expect(screen.getByTestId('summary-completed-count')).toHaveTextContent('2')
    expect(screen.getByText(/focus next on/i)).toHaveTextContent('Sentence #2')
  })
})
