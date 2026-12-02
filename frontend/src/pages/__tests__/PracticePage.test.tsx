import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { API_MODES } from '@/config/env'
import { apiClient, ApiError } from '@/patterns/proxy'
import { PracticePage } from '@/pages/PracticePage'
import { lessonService, practiceService } from '@/services'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { useToastStore } from '@/store/toastStore'
import {
  LESSON_LEVELS,
  LESSON_STATUS,
  LESSON_VISIBILITY,
  MEDIA_SOURCE_KINDS,
  type LessonDetail,
} from '@/types'

function renderPracticeRoute(lessonId: string) {
  return render(
    <MemoryRouter initialEntries={[`/practice/${lessonId}`]}>
      <Routes>
        <Route path="/practice/:lessonId" element={<PracticePage />} />
        <Route path="/lessons" element={<div>Lesson Library Destination</div>} />
      </Routes>
    </MemoryRouter>,
  )
}

function expectFollows(earlier: HTMLElement, later: HTMLElement) {
  expect(
    earlier.compareDocumentPosition(later) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()
}

describe('PracticePage', () => {
  beforeEach(() => {
    apiClient.invalidateCache()
    useAppConfigStore.getState().resetConfig()
    useAuthStore.getState().clearSession()
    useToastStore.getState().clearToasts()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('renders a single centered container with top-left Lesson Stamp, exact vertical section order, and no page title, tags, or State Inspector', async () => {
    renderPracticeRoute('daily-coffee-talk')

    expect(screen.getByTestId('practice-container')).toBeInTheDocument()
    expect(screen.getByTestId('lesson-stamp')).toHaveTextContent(
      'daily-coffee-talk',
    )

    expect(
      await screen.findByText(/sentence 1 \/ 4/i),
    ).toBeInTheDocument()
    expect(screen.getByTestId('lesson-stamp')).toHaveTextContent(
      /ordering coffee like a local in london/i,
    )

    // Legacy chrome & State Inspector must be removed
    expect(
      screen.queryByRole('heading', { name: /practice player/i }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByText(/lesson: daily-coffee-talk/i),
    ).not.toBeInTheDocument()
    expect(screen.queryByText(/state inspector/i)).not.toBeInTheDocument()
    expect(screen.queryByText('IdleState')).not.toBeInTheDocument()

    // Full-width container matching other pages
    expect(screen.getByTestId('practice-container').className).toContain(
      'w-full',
    )
    expect(screen.getByTestId('practice-container').className).not.toContain(
      'max-w-4xl',
    )

    // Floating right dock holds Practice Options + Practice Details + vertical Sentence Rail
    const floatingDock = screen.getByTestId('practice-floating-dock')
    const optionsBtn = screen.getByRole('button', {
      name: /practice options/i,
    })
    const detailsBtn = screen.getByRole('button', {
      name: /practice details/i,
    })
    const rail = screen.getByTestId('practice-sentence-rail')
    expect(floatingDock).toContainElement(optionsBtn)
    expect(floatingDock).toContainElement(detailsBtn)
    expect(floatingDock).toContainElement(rail)

    // No inline shortcut bar or redundant strategy label inside the mode switch
    expect(screen.queryByText(/ctrl \+ space/i)).not.toBeInTheDocument()
    const modeSwitch = screen.getByTestId('practice-mode-switch')
    expect(modeSwitch).not.toHaveTextContent(/word by word/i)

    // Centered vertical DOM order: Audio -> Controls -> Input -> Mode Switch
    const audio = screen.getByTestId('practice-audio-section')
    const controls = screen.getByTestId('practice-controls-section')
    const inputGroup = screen.getByRole('group', { name: /dictation input/i })

    expectFollows(audio, controls)
    expectFollows(controls, inputGroup)
    expectFollows(inputGroup, modeSwitch)
  })

  it('runs the full end-to-end practice lifecycle using underline word slots through Review, Finished, and Restart', async () => {
    const user = userEvent.setup()
    renderPracticeRoute('daily-coffee-talk')

    await screen.findByText(/sentence 1 \/ 4/i)

    // IdleState -> Play -> PlayingSentenceState (single toggle switches to Pause)
    await user.click(screen.getByRole('button', { name: /^play sentence$/i }))
    expect(
      screen.queryByRole('button', { name: /^play sentence$/i }),
    ).not.toBeInTheDocument()
    const pauseBtn = screen.getByRole('button', { name: /^pause playback$/i })
    expect(pauseBtn).toBeEnabled()

    // PlayingSentenceState -> Pause -> WaitingInputState (single toggle switches back to Play)
    await user.click(pauseBtn)
    expect(
      screen.queryByRole('button', { name: /^pause playback$/i }),
    ).not.toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /^play sentence$/i }),
    ).toBeEnabled()

    // Type space-separated words into frameless underline slots -> Submit -> Accuracy Review
    const firstWordInput = screen.getByLabelText(/^word 1 of/i)
    await user.click(firstWordInput)
    await user.type(
      firstWordInput,
      'Morning could I grab a medium oat flat white to go please',
    )
    await user.click(screen.getByRole('button', { name: /submit answer/i }))

    expect(await screen.findByText(/accuracy review/i)).toBeInTheDocument()

    // Retry -> back to WaitingInputState (Review hidden, Skip enabled)
    await user.click(screen.getByRole('button', { name: /retry sentence/i }))
    expect(screen.queryByText(/accuracy review/i)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /skip/i })).toBeEnabled()

    // Skip sentence 1 -> Reviewing -> Next Sentence
    await user.click(screen.getByRole('button', { name: /skip/i }))
    expect(await screen.findByText(/sentence skipped/i)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /next sentence/i }))

    // Advance remaining 3 sentences (index 1, 2, 3) via Pause -> Skip -> Next/Finish
    for (let step = 2; step <= 4; step += 1) {
      expect(
        await screen.findByText(new RegExp(`sentence ${step} / 4`, 'i')),
      ).toBeInTheDocument()
      await user.click(
        screen.getByRole('button', { name: /^pause playback$/i }),
      )
      await user.click(screen.getByRole('button', { name: /skip/i }))
      await screen.findByText(/sentence skipped/i)

      const advanceBtn =
        step === 4
          ? screen.getByRole('button', { name: /finish lesson/i })
          : screen.getByRole('button', { name: /next sentence/i })
      await user.click(advanceBtn)
    }

    // FinishedState -> LessonSummaryPanel
    expect(await screen.findByText(/lesson complete/i)).toBeInTheDocument()

    // Restart -> back to sentence 1 with Play enabled
    await user.click(screen.getByRole('button', { name: /restart lesson/i }))
    expect(await screen.findByText(/sentence 1 \/ 4/i)).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /^play sentence$/i }),
    ).toBeEnabled()
  }, 15000)

  it('switches to Cloze Mode and selects Strategy & Cloze Difficulty via the floating options popup menu', async () => {
    const user = userEvent.setup()
    renderPracticeRoute('daily-coffee-talk')

    await screen.findByText(/sentence 1 \/ 4/i)

    // Switch to Cloze Mode
    await user.click(screen.getByRole('button', { name: /cloze mode/i }))

    await waitFor(() => {
      expect(
        screen.getByRole('group', { name: /cloze dictation blanks/i }),
      ).toBeInTheDocument()
    })

    // Open floating Practice Options popup menu
    await user.click(screen.getByRole('button', { name: /practice options/i }))
    expect(
      screen.getByRole('menu', { name: /practice options menu/i }),
    ).toBeInTheDocument()

    // Cloze difficulty buttons should be enabled in Cloze Mode
    const hardBtn = screen.getByRole('button', { name: /^hard$/i })
    expect(hardBtn).toBeEnabled()
    await user.click(hardBtn)
    expect(hardBtn).toHaveAttribute('aria-pressed', 'true')

    // Strategy radio menu item should update active strategy
    const levenshteinItem = screen.getByRole('menuitemradio', {
      name: /levenshtein/i,
    })
    await user.click(levenshteinItem)
    expect(levenshteinItem).toHaveAttribute('aria-checked', 'true')

    // Escape closes the popup menu cleanly
    await user.keyboard('{Escape}')
    expect(
      screen.queryByRole('menu', { name: /practice options menu/i }),
    ).not.toBeInTheDocument()

    // Practice details icon opens keyboard shortcuts popup
    await user.click(screen.getByRole('button', { name: /practice details/i }))
    expect(
      screen.getByRole('menu', { name: /practice details menu/i }),
    ).toBeInTheDocument()
    expect(screen.getByText(/ctrl \+ space/i)).toBeInTheDocument()
    expect(screen.getByText(/ctrl \+ enter/i)).toBeInTheDocument()

    await user.keyboard('{Escape}')
    expect(
      screen.queryByRole('menu', { name: /practice details menu/i }),
    ).not.toBeInTheDocument()
  })

  it('keeps audio and input mounted without flashing loading state when switching mode or strategy on another sentence', async () => {
    const user = userEvent.setup()
    let resolveCloze:
      | ((session: Awaited<ReturnType<typeof practiceService.startSession>>) => void)
      | undefined

    const originalStart = practiceService.startSession.bind(practiceService)
    vi.spyOn(practiceService, 'startSession')
      .mockImplementationOnce((input, opts) => originalStart(input, opts))
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveCloze = resolve
          }),
      )

    renderPracticeRoute('daily-coffee-talk')
    await screen.findByText(/sentence 1 \/ 4/i)

    // Jump to sentence 2
    await user.click(screen.getByRole('button', { name: /jump to sentence 2/i }))
    expect(screen.getByText(/sentence 2 \/ 4/i)).toBeInTheDocument()

    // Switch to Cloze Mode while startSession is still pending -> audio & input must stay mounted (no LoadingState flash!)
    await user.click(screen.getByRole('button', { name: /cloze mode/i }))
    expect(
      screen.queryByText(/preparing practice session/i),
    ).not.toBeInTheDocument()
    expect(screen.getByTestId('practice-audio-section')).toBeInTheDocument()
    expect(screen.getByText(/sentence 2 \/ 4/i)).toBeInTheDocument()

    // Resolve the Cloze session -> still on sentence 2, now with Cloze blanks
    resolveCloze?.({
      sessionId: 'sess-cloze-inplace',
      lessonId: 'daily-coffee-talk',
      mode: 'cloze',
      strategy: 'word_by_word',
      startedAt: '2026-12-02T00:00:00Z',
      sentences: [
        { index: 0, startSeconds: 0, endSeconds: 4.5, clozeIndexes: [1] },
        { index: 1, startSeconds: 4.5, endSeconds: 9.2, clozeIndexes: [1, 4] },
        { index: 2, startSeconds: 9.2, endSeconds: 14.0, clozeIndexes: [1] },
        { index: 3, startSeconds: 14.0, endSeconds: 19.2, clozeIndexes: [1] },
      ],
    })

    await waitFor(() => {
      expect(
        screen.getByRole('group', { name: /cloze dictation blanks/i }),
      ).toBeInTheDocument()
    })
    expect(screen.getByText(/sentence 2 \/ 4/i)).toBeInTheDocument()
  })

  it('shows EmptyState inside the single container with Lesson Stamp for 404 and empty-sentence lessons', async () => {
    const { unmount } = renderPracticeRoute('non-existent-lesson')

    expect(screen.getByTestId('practice-container')).toBeInTheDocument()
    expect(screen.getByTestId('lesson-stamp')).toHaveTextContent(
      'non-existent-lesson',
    )

    expect(
      await screen.findByText(/could not load lesson/i),
    ).toBeInTheDocument()
    expect(
      screen.getAllByRole('link', { name: /back to library/i }).length,
    ).toBeGreaterThanOrEqual(1)

    unmount()

    // Empty-sentence ready lesson
    const emptyLesson: LessonDetail = {
      id: 'empty-lesson',
      title: 'Empty Draft Lesson',
      sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
      audioUrl: null,
      language: 'en',
      level: LESSON_LEVELS.A2,
      visibility: LESSON_VISIBILITY.PRIVATE,
      status: LESSON_STATUS.READY,
      tags: [],
      durationSeconds: 0,
      sentenceCount: 0,
      ownerId: 'user-1',
      sentences: [],
    }
    vi.spyOn(lessonService, 'getLessonById').mockResolvedValueOnce(emptyLesson)

    renderPracticeRoute('empty-lesson')

    expect(
      await screen.findByText(/no sentences available yet/i),
    ).toBeInTheDocument()
    expect(screen.getByTestId('lesson-stamp')).toHaveTextContent(
      'Empty Draft Lesson',
    )
  })

  it('does not hijack plain Space/Enter while typing in word slots, and handles Ctrl+Space and Ctrl+Enter shortcuts', async () => {
    const user = userEvent.setup()
    renderPracticeRoute('daily-coffee-talk')

    await screen.findByText(/sentence 1 \/ 4/i)

    // Ctrl+Space in IdleState starts playback
    fireEvent.keyDown(window, { key: ' ', code: 'Space', ctrlKey: true })
    expect(
      screen.getByRole('button', { name: /^pause playback$/i }),
    ).toBeEnabled()

    // Ctrl+Space in PlayingSentenceState pauses
    fireEvent.keyDown(window, { key: ' ', code: 'Space', ctrlKey: true })
    expect(
      screen.getByRole('button', { name: /^play sentence$/i }),
    ).toBeEnabled()

    // Typing plain Space and Enter in word slots must NOT trigger play or submit
    const word1 = screen.getByLabelText(/^word 1 of/i)
    await user.click(word1)
    await user.type(word1, 'Morning coffee{enter}')
    expect(screen.queryByText(/accuracy review/i)).not.toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /submit answer/i }),
    ).toBeEnabled()

    // Ctrl+Enter submits when canSubmit is true -> Accuracy Review shown
    fireEvent.keyDown(word1, { key: 'Enter', code: 'Enter', ctrlKey: true })
    expect(await screen.findByText(/accuracy review/i)).toBeInTheDocument()

    // Ctrl+Enter in ReviewingState advances to next sentence -> PlayingSentenceState
    fireEvent.keyDown(window, { key: 'Enter', code: 'Enter', ctrlKey: true })
    expect(await screen.findByText(/sentence 2 \/ 4/i)).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /^pause playback$/i }),
    ).toBeEnabled()
  })

  it('clears stale sessionError, hides empty player grid on error, and retries session cleanly', async () => {
    const user = userEvent.setup()
    let resolveRetry:
      | ((session: Awaited<ReturnType<typeof practiceService.startSession>>) => void)
      | undefined

    const startSpy = vi
      .spyOn(practiceService, 'startSession')
      .mockRejectedValueOnce(new Error('Practice backend temporarily unavailable'))
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveRetry = resolve
          }),
      )

    renderPracticeRoute('daily-coffee-talk')

    expect(
      await screen.findByText(/practice backend temporarily unavailable/i),
    ).toBeInTheDocument()
    expect(screen.queryByText(/no sentence loaded/i)).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /retry session/i }))

    await waitFor(() => {
      expect(startSpy).toHaveBeenCalledTimes(2)
      expect(
        screen.queryByText(/practice backend temporarily unavailable/i),
      ).not.toBeInTheDocument()
    })

    resolveRetry?.({
      sessionId: 'sess-retry',
      lessonId: 'daily-coffee-talk',
      mode: 'full',
      strategy: 'word_by_word',
      startedAt: '2026-12-01T00:00:00Z',
      sentences: [
        { index: 0, startSeconds: 0, endSeconds: 4.5, clozeIndexes: [] },
        { index: 1, startSeconds: 4.5, endSeconds: 9.2, clozeIndexes: [] },
        { index: 2, startSeconds: 9.2, endSeconds: 14.0, clozeIndexes: [] },
        { index: 3, startSeconds: 14.0, endSeconds: 19.2, clozeIndexes: [] },
      ],
    })

    expect(await screen.findByText(/sentence 1 \/ 4/i)).toBeInTheDocument()
  })

  it('discovers dynamic backend strategies (e.g. cer) via practiceService.listStrategies', async () => {
    const user = userEvent.setup()
    vi.spyOn(practiceService, 'listStrategies').mockResolvedValueOnce({
      strategies: ['word_by_word', 'exact_match', 'levenshtein', 'wer', 'cer'],
      defaultStrategy: 'word_by_word',
    })

    renderPracticeRoute('daily-coffee-talk')
    await screen.findByText(/sentence 1 \/ 4/i)

    await user.click(screen.getByRole('button', { name: /practice options/i }))
    const cerOption = await screen.findByRole('menuitemradio', {
      name: /^cer$/i,
    })
    await user.click(cerOption)
    expect(cerOption).toHaveAttribute('aria-checked', 'true')
  })

  it('offers Switch to Full Dictation recovery when Cloze Mode fails with 422 MODE_NOT_SUPPORTED', async () => {
    const user = userEvent.setup()
    const originalStart = practiceService.startSession.bind(practiceService)

    vi.spyOn(practiceService, 'startSession')
      .mockImplementationOnce((input, opts) => originalStart(input, opts))
      .mockRejectedValueOnce(
        new ApiError({
          status: 422,
          code: 'MODE_NOT_SUPPORTED',
          message: 'Cloze mode is not supported yet',
        }),
      )
      .mockImplementationOnce((input, opts) => originalStart(input, opts))

    renderPracticeRoute('daily-coffee-talk')
    await screen.findByText(/sentence 1 \/ 4/i)

    await user.click(screen.getByRole('button', { name: /cloze mode/i }))

    expect(
      await screen.findByText(/cloze mode is not supported yet/i),
    ).toBeInTheDocument()
    const recoverBtn = screen.getByRole('button', {
      name: /switch to full dictation/i,
    })
    await user.click(recoverBtn)

    expect(await screen.findByText(/sentence 1 \/ 4/i)).toBeInTheDocument()
  })

  it('disables controls without fake spinners during session sync and keeps mobile popup & scrolling classes safe', async () => {
    const user = userEvent.setup()
    const originalStart = practiceService.startSession.bind(practiceService)
    let resolveStrategySwitch:
      | ((session: Awaited<ReturnType<typeof practiceService.startSession>>) => void)
      | undefined

    vi.spyOn(practiceService, 'startSession')
      .mockImplementationOnce((input, opts) => originalStart(input, opts))
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveStrategySwitch = resolve
          }),
      )

    renderPracticeRoute('daily-coffee-talk')
    await screen.findByText(/sentence 1 \/ 4/i)

    // Verify safe scrolling wrapper (no justify-center on overflow-y-auto) and bounded floating dock
    const scrollColumn = screen.getByTestId('practice-scroll-column')
    expect(scrollColumn.className).toContain('overflow-y-auto')
    expect(scrollColumn.className).not.toContain('justify-center')

    const dock = screen.getByTestId('practice-floating-dock')
    expect(dock.className).toContain('max-w-full')
    expect(screen.getByTestId('practice-sentence-rail').className).toContain(
      'min-w-0',
    )

    // Enter WaitingInputState so inputs are enabled before triggering strategy sync
    await user.click(screen.getByRole('button', { name: /^play sentence$/i }))
    await user.click(screen.getByRole('button', { name: /^pause playback$/i }))
    expect(screen.getByLabelText(/^word 1 of/i)).toBeEnabled()

    // Open options popup and check mobile left-0 anchoring
    await user.click(screen.getByRole('button', { name: /practice options/i }))
    const menu = screen.getByRole('menu', { name: /practice options menu/i })
    expect(menu.className).toContain('left-0')

    // Trigger strategy change -> startSession pending (isStartingSession === true)
    await user.click(screen.getByRole('menuitemradio', { name: /levenshtein/i }))

    const playBtn = screen.getByRole('button', { name: /^play sentence$/i })
    const submitBtn = screen.getByRole('button', { name: /submit answer/i })
    const hintBtn = screen.getByRole('button', { name: /hint/i })
    const firstWordInput = screen.getByLabelText(/^word 1 of/i)
    expect(playBtn).toBeDisabled()
    expect(submitBtn).toBeDisabled()
    expect(hintBtn).toBeDisabled()
    expect(firstWordInput).toBeDisabled()
    expect(submitBtn.querySelector('.animate-spin')).toBeNull()
    expect(hintBtn.querySelector('.animate-spin')).toBeNull()

    resolveStrategySwitch?.({
      sessionId: 'sess-lev',
      lessonId: 'daily-coffee-talk',
      mode: 'full',
      strategy: 'levenshtein',
      startedAt: '2026-12-02T00:00:00Z',
      sentences: [
        { index: 0, startSeconds: 0, endSeconds: 4.5, clozeIndexes: [] },
        { index: 1, startSeconds: 4.5, endSeconds: 9.2, clozeIndexes: [] },
        { index: 2, startSeconds: 9.2, endSeconds: 14.0, clozeIndexes: [] },
        { index: 3, startSeconds: 14.0, endSeconds: 19.2, clozeIndexes: [] },
      ],
    })

    await waitFor(() => {
      expect(playBtn).toBeEnabled()
    })
  })

  it('reconciles strategy when listStrategies drops the selected strategy on apiMode change, and recovers from UNKNOWN_STRATEGY', async () => {
    const user = userEvent.setup()
    const fixtureLesson: LessonDetail = {
      id: 'daily-coffee-talk',
      title: 'Ordering Coffee Like a Local in London',
      sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
      audioUrl: null,
      language: 'en',
      level: LESSON_LEVELS.A2,
      visibility: LESSON_VISIBILITY.PUBLIC,
      status: LESSON_STATUS.READY,
      tags: [],
      durationSeconds: 10,
      sentenceCount: 2,
      ownerId: 'public',
      sentences: [
        { index: 0, text: 'Morning coffee', startSeconds: 0, endSeconds: 4 },
        { index: 1, text: 'Extra shot', startSeconds: 4, endSeconds: 8 },
      ],
    }

    vi.spyOn(lessonService, 'getLessonById').mockResolvedValue(fixtureLesson)
    vi.spyOn(practiceService, 'startSession').mockImplementation(async (input) => ({
      sessionId: `sess-${input.strategy}`,
      lessonId: input.lessonId,
      mode: input.mode,
      strategy: input.strategy,
      startedAt: '2026-12-02T00:00:00Z',
      sentences: [
        { index: 0, startSeconds: 0, endSeconds: 4, clozeIndexes: [] },
        { index: 1, startSeconds: 4, endSeconds: 8, clozeIndexes: [] },
      ],
    }))

    vi.spyOn(practiceService, 'listStrategies')
      .mockResolvedValueOnce({
        strategies: ['word_by_word', 'exact_match', 'levenshtein', 'wer', 'cer'],
        defaultStrategy: 'word_by_word',
      })
      .mockResolvedValueOnce({
        strategies: ['word_by_word', 'exact_match', 'levenshtein', 'wer'],
        defaultStrategy: 'word_by_word',
      })

    const { unmount } = renderPracticeRoute('daily-coffee-talk')
    await screen.findByText(/sentence 1 \/ 2/i)

    // Select dynamic 'cer' strategy
    await user.click(screen.getByRole('button', { name: /practice options/i }))
    const cerOption = await screen.findByRole('menuitemradio', {
      name: /^cer$/i,
    })
    await user.click(cerOption)
    expect(cerOption).toHaveAttribute('aria-checked', 'true')

    // Switch apiMode so listStrategies returns only the 4 built-ins -> strategy must reconcile back to word_by_word
    await act(async () => {
      useAppConfigStore.getState().setApiMode(API_MODES.REAL)
    })

    await waitFor(() => {
      expect(
        screen.queryByRole('menuitemradio', { name: /^cer$/i }),
      ).not.toBeInTheDocument()
      expect(
        screen.getByRole('menuitemradio', { name: /word by word/i }),
      ).toHaveAttribute('aria-checked', 'true')
    })

    unmount()

    // Also verify UNKNOWN_STRATEGY recovery button on sessionError
    vi.restoreAllMocks()
    useAppConfigStore.getState().setApiMode(API_MODES.MOCK)
    vi.spyOn(lessonService, 'getLessonById').mockResolvedValue(fixtureLesson)
    vi.spyOn(practiceService, 'startSession')
      .mockResolvedValueOnce({
        sessionId: 'sess-1',
        lessonId: fixtureLesson.id,
        mode: 'full',
        strategy: 'word_by_word',
        startedAt: '2026-12-02T00:00:00Z',
        sentences: [
          { index: 0, startSeconds: 0, endSeconds: 4, clozeIndexes: [] },
          { index: 1, startSeconds: 4, endSeconds: 8, clozeIndexes: [] },
        ],
      })
      .mockRejectedValueOnce(
        new ApiError({
          status: 400,
          code: 'UNKNOWN_STRATEGY',
          message: 'Unknown scoring strategy',
        }),
      )
      .mockResolvedValueOnce({
        sessionId: 'sess-recovered',
        lessonId: fixtureLesson.id,
        mode: 'full',
        strategy: 'word_by_word',
        startedAt: '2026-12-02T00:00:00Z',
        sentences: [
          { index: 0, startSeconds: 0, endSeconds: 4, clozeIndexes: [] },
          { index: 1, startSeconds: 4, endSeconds: 8, clozeIndexes: [] },
        ],
      })

    renderPracticeRoute('daily-coffee-talk')
    await screen.findByText(/sentence 1 \/ 2/i)

    await user.click(screen.getByRole('button', { name: /practice options/i }))
    await user.click(screen.getByRole('menuitemradio', { name: /levenshtein/i }))

    expect(
      await screen.findByText(/unknown scoring strategy/i),
    ).toBeInTheDocument()
    await user.click(
      screen.getByRole('button', { name: /use default strategy/i }),
    )

    await waitFor(() => {
      expect(
        screen.queryByText(/unknown scoring strategy/i),
      ).not.toBeInTheDocument()
    })
  })

  it('uses an accessible in-app ConfirmDialog (never window.confirm) before restarting scored progress on config switches', async () => {
    const user = userEvent.setup()
    const confirmSpy = vi.spyOn(window, 'confirm')
    renderPracticeRoute('daily-coffee-talk')

    await screen.findByText(/sentence 1 \/ 4/i)

    // Score sentence 1 so scoredSentenceCount === 1
    await user.click(screen.getByRole('button', { name: /^play sentence$/i }))
    await user.click(screen.getByRole('button', { name: /^pause playback$/i }))
    await user.click(screen.getByRole('button', { name: /skip/i }))
    expect(await screen.findByText(/sentence skipped/i)).toBeInTheDocument()

    // Attempt switching to Cloze Mode -> opens in-app ConfirmDialog instead of window.confirm
    await user.click(screen.getByRole('button', { name: /^cloze mode$/i }))
    expect(confirmSpy).not.toHaveBeenCalled()
    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveTextContent(/clears 1 scored sentence/i)

    // Cancelling keeps the current scored progress and stays in Full Dictation
    await user.click(screen.getByRole('button', { name: /keep progress/i }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByText(/sentence skipped/i)).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /^full dictation$/i }),
    ).toHaveAttribute('aria-pressed', 'true')

    // Confirming applies the switch and restarts cleanly in Cloze Mode
    await user.click(screen.getByRole('button', { name: /^cloze mode$/i }))
    await user.click(screen.getByRole('button', { name: /restart lesson/i }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: /^cloze mode$/i }),
      ).toHaveAttribute('aria-pressed', 'true')
    })
    expect(screen.queryByText(/sentence skipped/i)).not.toBeInTheDocument()
  })

  it('restores focus to the Practice Options dock trigger after cancelling a strategy change from the unmounted menu', async () => {
    const user = userEvent.setup()
    renderPracticeRoute('daily-coffee-talk')

    await screen.findByText(/sentence 1 \/ 4/i)

    // Score sentence 1 so strategy change requires confirmation
    await user.click(screen.getByRole('button', { name: /^play sentence$/i }))
    await user.click(screen.getByRole('button', { name: /^pause playback$/i }))
    await user.click(screen.getByRole('button', { name: /skip/i }))
    expect(await screen.findByText(/sentence skipped/i)).toBeInTheDocument()

    // Open options menu, choose Levenshtein (menu closes & unmounts), then dismiss dialog
    const optionsTrigger = screen.getByRole('button', {
      name: /practice options/i,
    })
    await user.click(optionsTrigger)
    await user.click(screen.getByRole('menuitemradio', { name: /levenshtein/i }))

    expect(screen.getByRole('dialog')).toHaveTextContent(
      /clears 1 scored sentence/i,
    )
    await user.click(screen.getByRole('button', { name: /keep progress/i }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(document.activeElement).toBe(optionsTrigger)
  })
})
