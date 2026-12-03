import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it } from 'vitest'
import { ToastViewport } from '@/components/common/ToastViewport'
import { AccuracyTrendChart } from '@/features/analytics/AccuracyTrendChart'
import { LessonCard } from '@/features/library/LessonCard'
import { LessonSummaryPanel } from '@/features/practice/LessonSummaryPanel'
import { LessonLibraryPage } from '@/pages/LessonLibraryPage'
import { apiClient, resetMockHttpClient } from '@/patterns/proxy'
import { DEFAULT_PERMISSIONS } from '@/patterns/state'
import { AppRouter } from '@/routes/AppRouter'
import { ROUTES } from '@/routes/paths'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { useToastStore } from '@/store/toastStore'
import {
  ATTEMPT_STATUS,
  LESSON_STATUS,
  LESSON_VISIBILITY,
  MEDIA_SOURCE_KINDS,
  SCORING_STRATEGIES,
} from '@/types'

function renderLibrary() {
  return render(
    <MemoryRouter initialEntries={['/lessons']}>
      <LessonLibraryPage />
      <ToastViewport />
    </MemoryRouter>,
  )
}

describe('LessonLibraryPage CRUD & visibility actions', () => {
  beforeEach(() => {
    useAppConfigStore.getState().resetConfig()
    useAuthStore.getState().clearSession()
    useToastStore.getState().clearToasts()
    resetMockHttpClient()
    apiClient.invalidateCache()
  })

  it('never nests <button> inside <a> and shows management controls only on owned lessons', async () => {
    const { container } = renderLibrary()
    await screen.findByTestId('library-card-grid')
    expect(container.querySelectorAll('a button')).toHaveLength(0)

    const owned = screen
      .getByText(/engineering standup & sprint demo phrases/i)
      .closest('article')!
    expect(within(owned).getByRole('button', { name: /edit lesson/i })).toBeInTheDocument()

    const publicOther = screen
      .getByText(/ordering coffee like a local in london/i)
      .closest('article')!
    expect(within(publicOther).queryByRole('button', { name: /edit lesson/i })).not.toBeInTheDocument()
  })

  it('edits metadata, submits a ready private lesson for review, and deletes with ConfirmDialog', async () => {
    const user = userEvent.setup()
    renderLibrary()
    await screen.findByTestId('library-card-grid')

    const owned = screen
      .getByText(/engineering standup & sprint demo phrases/i)
      .closest('article')!
    await user.click(within(owned).getByRole('button', { name: /edit lesson/i }))
    const dialog = screen.getByRole('dialog', { name: /edit lesson/i })
    const titleInput = within(dialog).getByLabelText(/lesson title/i)
    await user.clear(titleInput)
    await user.type(titleInput, 'Daily Standup Phrases')
    await user.selectOptions(within(dialog).getByLabelText(/cefr level/i), 'B2')
    await user.click(within(dialog).getByRole('button', { name: /save changes/i }))
    expect(await screen.findByText('Daily Standup Phrases')).toBeInTheDocument()

    const updatedCard = screen.getByText('Daily Standup Phrases').closest('article')!
    await user.click(within(updatedCard).getByRole('button', { name: /submit for review/i }))
    expect(await within(updatedCard).findByText(/pending review/i)).toBeInTheDocument()

    await user.click(within(updatedCard).getByRole('button', { name: /delete lesson/i }))
    const confirmDialog = screen.getByRole('dialog')
    await user.click(within(confirmDialog).getByRole('button', { name: /^delete$/i }))
    expect(screen.queryByText('Daily Standup Phrases')).not.toBeInTheDocument()
  })

  it('disables Submit for review when lesson status is not ready', () => {
    render(
      <MemoryRouter>
        <LessonCard
          lesson={{
            id: 'draft-1',
            title: 'Draft Clip',
            sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
            language: 'en',
            level: null,
            visibility: LESSON_VISIBILITY.PRIVATE,
            status: LESSON_STATUS.DRAFT,
            tags: [],
            durationSeconds: 0,
            sentenceCount: 0,
            ownerId: 'me',
          }}
          canManage
          onEdit={() => {}}
          onToggleVisibility={() => {}}
          onDelete={() => {}}
        />
      </MemoryRouter>,
    )
    expect(screen.getByRole('button', { name: /submit for review/i })).toBeDisabled()
  })

  it('closes EditLessonDialog on Escape and supports switching pending review back to private', async () => {
    const user = userEvent.setup()
    renderLibrary()
    await screen.findByTestId('library-card-grid')

    const pendingCard = screen
      .getByText(/answering behavioral questions with the star method/i)
      .closest('article')!
    await user.click(within(pendingCard).getByRole('button', { name: /edit lesson/i }))
    expect(screen.getByRole('dialog', { name: /edit lesson/i })).toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog', { name: /edit lesson/i })).not.toBeInTheDocument()

    await user.click(within(pendingCard).getByRole('button', { name: /make private/i }))
    expect(await within(pendingCard).findByText(/personal/i)).toBeInTheDocument()
  })
})

describe('Cross-page navigation flow (Library -> Practice -> Dashboard -> Admin) & polish', () => {
  beforeEach(() => {
    useAppConfigStore.getState().resetConfig()
    useAuthStore.getState().clearSession()
    useToastStore.getState().clearToasts()
    resetMockHttpClient()
    apiClient.invalidateCache()
  })

  it('navigates smoothly across Library -> Practice -> Dashboard -> Admin without nested <a button>', async () => {
    const user = userEvent.setup()
    const { container } = render(
      <MemoryRouter initialEntries={[ROUTES.LESSONS]}>
        <AppRouter />
        <ToastViewport />
      </MemoryRouter>,
    )

    // 1. Library -> Practice via Open Card
    await screen.findByTestId('library-card-grid')
    expect(container.querySelectorAll('a button')).toHaveLength(0)

    const coffeeCard = screen
      .getByText(/ordering coffee like a local in london/i)
      .closest('article')!
    await user.click(within(coffeeCard).getByRole('link', { name: /open card/i }))

    expect(await screen.findByTestId('practice-container')).toBeInTheDocument()
    expect(await screen.findByText(/sentence 1 \/ 4/i)).toBeInTheDocument()
    expect(screen.getByTestId('lesson-stamp')).toHaveTextContent(
      /ordering coffee like a local in london/i,
    )
    expect(container.querySelectorAll('a button')).toHaveLength(0)

    // 2. Practice -> Dashboard via bottom navigation Journal link
    const nav = screen.getByRole('navigation', { name: /main navigation/i })
    await user.click(within(nav).getByRole('link', { name: /^journal$/i }))

    expect(await screen.findByTestId('kpi-total-sessions')).toBeInTheDocument()
    expect(screen.getByTestId('kpi-average-accuracy')).toHaveTextContent(/%$/)
    expect(screen.getByTestId('kpi-current-streak')).toHaveTextContent(/day/i)
    expect(screen.getByTestId('kpi-total-attempts')).toBeInTheDocument()
    expect(container.querySelectorAll('a button')).toHaveLength(0)

    // 3. Dashboard -> Admin as guest shows AdminRouteGuard sign-in gate
    await user.click(within(nav).getByRole('link', { name: /^admin$/i }))
    expect(
      await screen.findByRole('heading', { name: /admin sign-in required/i }),
    ).toBeInTheDocument()
    expect(container.querySelectorAll('a button')).toHaveLength(0)

    // 4. Sign in as admin via LoginPage helper and verify AdminPage 3-tab console
    const main = container.querySelector('main')!
    await user.click(within(main).getByRole('link', { name: /^sign in$/i }))
    expect(
      await screen.findByRole('heading', { name: /sign in to dictation web/i }),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /use admin/i }))
    await user.click(screen.getByRole('button', { name: /^sign in$/i }))

    await screen.findByRole('heading', { name: /lesson library/i })
    const authedNav = screen.getByRole('navigation', {
      name: /main navigation/i,
    })
    await user.click(within(authedNav).getByRole('link', { name: /^admin$/i }))

    const tablist = await screen.findByRole('tablist')
    expect(
      within(tablist).getByRole('tab', { name: /^users$/i }),
    ).toBeInTheDocument()
    expect(
      within(tablist).getByRole('tab', { name: /public lesson review/i }),
    ).toBeInTheDocument()
    expect(
      within(tablist).getByRole('tab', { name: /jobs monitor/i }),
    ).toBeInTheDocument()
    expect(
      await screen.findByRole('table', { name: /registered users/i }),
    ).toBeInTheDocument()
    expect(container.querySelectorAll('a button')).toHaveLength(0)
  })

  it('renders a View Progress Journal link to /dashboard alongside Back to Library and Restart Lesson in LessonSummaryPanel', () => {
    const { container } = render(
      <MemoryRouter>
        <LessonSummaryPanel
          lessonTitle="Ordering Coffee Like a Local in London"
          summary={{
            sessionId: 'sess-1',
            lessonId: 'daily-coffee-talk',
            strategy: SCORING_STRATEGIES.WORD_BY_WORD,
            totalScore: 0.92,
            totalScorePercent: 92,
            finishedAt: '2026-12-03T12:00:00Z',
            weakestSentenceIndex: 0,
            sentences: [
              {
                sentenceIndex: 0,
                score: 0.92,
                status: ATTEMPT_STATUS.SUBMITTED,
                attempts: 1,
                wordDiff: [],
              },
            ],
          }}
          resultsByIndex={{}}
          totalSentences={1}
          permissions={{
            ...DEFAULT_PERMISSIONS,
            canRestartLesson: true,
            showLessonSummary: true,
          }}
          isFinishing={false}
          onRestartLesson={() => {}}
        />
      </MemoryRouter>,
    )

    expect(
      screen.getByRole('link', { name: /back to library/i }),
    ).toHaveAttribute('href', ROUTES.LESSONS)
    expect(
      screen.getByRole('link', { name: /view progress journal/i }),
    ).toHaveAttribute('href', ROUTES.DASHBOARD)
    expect(
      screen.getByRole('button', { name: /restart lesson/i }),
    ).toBeEnabled()
    expect(container.querySelectorAll('a button')).toHaveLength(0)
  })

  it('places the single-point 100% accuracy label below the circle so it never overlaps the dot', () => {
    render(
      <AccuracyTrendChart
        points={[
          {
            date: '2026-12-03',
            averageScore: 1,
            averageScorePercent: 100,
            attempts: 3,
          },
        ]}
        selectedRange="7d"
        onRangeChange={() => {}}
      />,
    )

    const svg = screen.getByRole('img', { name: /daily accuracy trend/i })
    const circle = svg.querySelector('circle')!
    const cy = Number(circle.getAttribute('cy'))
    const r = Number(circle.getAttribute('r'))
    const label = Array.from(svg.querySelectorAll('text')).find(
      (node) => node.textContent === '100%' && node.getAttribute('text-anchor') === 'middle',
    )

    expect(label).toBeDefined()
    expect(Number(label!.getAttribute('y'))).toBeGreaterThanOrEqual(cy + r + 10)
  })
})
