import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { apiClient } from '@/patterns/proxy'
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

  it('loads mock lesson daily-coffee-talk and renders header, sentence 1 / 4, and IdleState', async () => {
    renderPracticeRoute('daily-coffee-talk')

    expect(
      screen.getByRole('heading', { name: /practice player/i }),
    ).toBeInTheDocument()
    expect(screen.getByText(/lesson: daily-coffee-talk/i)).toBeInTheDocument()

    expect(
      await screen.findByText(/ordering coffee like a local in london/i),
    ).toBeInTheDocument()
    expect(screen.getByText(/sentence 1 \/ 4/i)).toBeInTheDocument()
    expect(screen.getByText('IdleState')).toBeInTheDocument()
  })

  it('runs the full end-to-end practice lifecycle from IdleState through ReviewingState to FinishedState and Restart', async () => {
    const user = userEvent.setup()
    renderPracticeRoute('daily-coffee-talk')

    await screen.findByText(/sentence 1 \/ 4/i)

    // IdleState -> Play -> PlayingSentenceState
    await user.click(screen.getByRole('button', { name: /^play sentence$/i }))
    expect(screen.getByText('PlayingSentenceState')).toBeInTheDocument()

    // PlayingSentenceState -> Pause -> WaitingInputState
    await user.click(screen.getByRole('button', { name: /^pause playback$/i }))
    expect(screen.getByText('WaitingInputState')).toBeInTheDocument()

    // Type dictation text and submit -> ReviewingState + WordDiffViewer
    const textarea = screen.getByLabelText(/dictation input/i)
    await user.type(
      textarea,
      'Morning! Could I grab a medium oat flat white to go, please?',
    )
    await user.click(screen.getByRole('button', { name: /submit answer/i }))

    expect(await screen.findByText('ReviewingState')).toBeInTheDocument()
    expect(screen.getByText(/accuracy review/i)).toBeInTheDocument()

    // Retry -> WaitingInputState
    await user.click(screen.getByRole('button', { name: /retry sentence/i }))
    expect(screen.getByText('WaitingInputState')).toBeInTheDocument()

    // Skip sentence 1 -> ReviewingState -> Next Sentence
    await user.click(screen.getByRole('button', { name: /skip/i }))
    expect(await screen.findByText('ReviewingState')).toBeInTheDocument()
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
      await screen.findByText('ReviewingState')

      const advanceBtn =
        step === 4
          ? screen.getByRole('button', { name: /finish lesson/i })
          : screen.getByRole('button', { name: /next sentence/i })
      await user.click(advanceBtn)
    }

    // FinishedState + LessonSummaryPanel
    expect(await screen.findByText('FinishedState')).toBeInTheDocument()
    expect(screen.getByText(/lesson complete/i)).toBeInTheDocument()

    // Restart -> IdleState at sentence 1 / 4
    await user.click(screen.getByRole('button', { name: /restart lesson/i }))
    expect(await screen.findByText('IdleState')).toBeInTheDocument()
    expect(screen.getByText(/sentence 1 \/ 4/i)).toBeInTheDocument()
  }, 15000)

  it('switches to Cloze Mode and Scoring Strategy cleanly', async () => {
    const user = userEvent.setup()
    renderPracticeRoute('daily-coffee-talk')

    await screen.findByText(/sentence 1 \/ 4/i)

    // Switch to Cloze Mode
    await user.click(screen.getByRole('button', { name: /cloze mode/i }))

    await waitFor(() => {
      expect(screen.getByLabelText(/cloze dictation blanks/i)).toBeInTheDocument()
    })

    // Difficulty selector should be enabled in Cloze Mode
    const difficultySelect = screen.getByLabelText(/cloze difficulty/i)
    expect(difficultySelect).toBeEnabled()
    await user.selectOptions(difficultySelect, 'hard')

    // Strategy selector should update active strategy
    const strategySelect = screen.getByLabelText(/scoring strategy/i)
    await user.selectOptions(strategySelect, 'levenshtein')
    expect(strategySelect).toHaveValue('levenshtein')
  })

  it('shows EmptyState while preserving Practice Player header for 404 and empty-sentence lessons', async () => {
    const { unmount } = renderPracticeRoute('non-existent-lesson')

    expect(
      screen.getByRole('heading', { name: /practice player/i }),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/lesson: non-existent-lesson/i),
    ).toBeInTheDocument()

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
    expect(
      screen.getByRole('heading', { name: /practice player/i }),
    ).toBeInTheDocument()
  })

  it('does not hijack plain Space/Enter while typing, and handles Ctrl+Space and Ctrl+Enter shortcuts', async () => {
    const user = userEvent.setup()
    renderPracticeRoute('daily-coffee-talk')

    await screen.findByText(/sentence 1 \/ 4/i)

    // Ctrl+Space in IdleState starts playback -> PlayingSentenceState
    fireEvent.keyDown(window, { key: ' ', code: 'Space', ctrlKey: true })
    expect(screen.getByText('PlayingSentenceState')).toBeInTheDocument()

    // Ctrl+Space in PlayingSentenceState pauses -> WaitingInputState
    fireEvent.keyDown(window, { key: ' ', code: 'Space', ctrlKey: true })
    expect(screen.getByText('WaitingInputState')).toBeInTheDocument()

    // Typing plain Space and Enter in textarea must NOT trigger play or submit
    const textarea = screen.getByLabelText(/dictation input/i)
    await user.click(textarea)
    await user.type(textarea, 'Morning coffee{enter}')
    expect(screen.getByText('WaitingInputState')).toBeInTheDocument()

    // Ctrl+Enter submits when canSubmit is true -> ReviewingState
    fireEvent.keyDown(textarea, { key: 'Enter', code: 'Enter', ctrlKey: true })
    expect(await screen.findByText('ReviewingState')).toBeInTheDocument()

    // Ctrl+Enter in ReviewingState advances to next sentence -> PlayingSentenceState
    fireEvent.keyDown(window, { key: 'Enter', code: 'Enter', ctrlKey: true })
    expect(await screen.findByText(/sentence 2 \/ 4/i)).toBeInTheDocument()
    expect(screen.getByText('PlayingSentenceState')).toBeInTheDocument()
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
})
