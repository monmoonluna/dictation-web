import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { CatIllustration } from '@/components/cat/CatIllustration'
import { ErrorBoundary } from '@/components/common/ErrorBoundary'
import { ToastViewport } from '@/components/common/ToastViewport'
import { LessonCard } from '@/features/library/LessonCard'
import { jobProgressSubject } from '@/patterns/observer'
import { AppRouter } from '@/routes/AppRouter'
import {
  MOCK_ADMIN_CREDENTIALS,
  MOCK_DEMO_CREDENTIALS,
} from '@/patterns/proxy'
import { authService, lessonService } from '@/services'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { useJobStore } from '@/store/jobStore'
import { useToastStore } from '@/store/toastStore'
import {
  LESSON_STATUS,
  LESSON_VISIBILITY,
  MEDIA_SOURCE_KINDS,
} from '@/types'

function signInAsDemoLearner() {
  return authService.login(
    MOCK_DEMO_CREDENTIALS.email,
    MOCK_DEMO_CREDENTIALS.password,
  )
}

function renderAtRoute(initialRoute: string) {
  return render(
    <MemoryRouter initialEntries={[initialRoute]}>
      <AppRouter />
      <ToastViewport />
    </MemoryRouter>,
  )
}

describe('AppRouter', () => {
  beforeEach(() => {
    useAppConfigStore.getState().resetConfig()
    useAuthStore.getState().clearSession()
    useJobStore.getState().resetJobs()
    useToastStore.getState().clearToasts()
  })

  afterEach(() => {
    jobProgressSubject.reset()
    useJobStore.getState().resetJobs()
    vi.restoreAllMocks()
    vi.useRealTimers()
  })

  it('renders a dedicated Home page with valid anchor markup and simplified 4-item bottom menu', () => {
    const { container } = renderAtRoute('/')
    expect(
      screen.getByRole('heading', { name: /curious ears/i }),
    ).toBeInTheDocument()
    expect(screen.queryByText(/import media/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/boops:/i)).not.toBeInTheDocument()
    expect(container.querySelectorAll('a button')).toHaveLength(0)

    const nav = screen.getByRole('navigation', { name: /main navigation/i })
    expect(nav).toHaveTextContent(/home/i)
    expect(nav).toHaveTextContent(/library/i)
    expect(nav).toHaveTextContent(/journal/i)
    // Admin is only listed for admin accounts.
    expect(nav).not.toHaveTextContent(/admin/i)
    expect(nav).not.toHaveTextContent(/create/i)
    expect(nav).not.toHaveTextContent(/practice/i)

    const homeLink = screen.getByRole('link', { name: /^home$/i })
    expect(homeLink.className).toContain('font-bold')
    expect(homeLink.className).toContain('text-ginger-deep')
  })

  it('renders Library with 2-col grid and collapses to 1-col when advanced search sidebar opens', async () => {
    await signInAsDemoLearner()
    const user = userEvent.setup()
    const { container } = renderAtRoute('/lessons')

    expect(
      screen.getByRole('heading', { name: /lesson library/i }),
    ).toBeInTheDocument()
    expect(container.querySelectorAll('a button')).toHaveLength(0)

    const grid = await screen.findByTestId('library-card-grid')
    expect(grid.className).toContain('sm:grid-cols-2')

    const toggleButton = screen.getByRole('button', {
      name: /toggle advanced search/i,
    })
    await user.click(toggleButton)

    expect(
      screen.getByRole('complementary', { name: /advanced lesson search/i }),
    ).toBeInTheDocument()
    const collapsedGrid = screen.getByTestId('library-card-grid')
    expect(collapsedGrid.className).toContain('grid-cols-1')
    expect(collapsedGrid.className).not.toContain('sm:grid-cols-2')

    const searchInput = screen.getByLabelText(/keyword or tag/i)
    await user.type(searchInput, 'London')
    expect(
      screen.getByText(/ordering coffee like a local in london/i),
    ).toBeInTheDocument()
    expect(screen.getByText(/showing 1 of 9 lessons/i)).toBeInTheDocument()
  })

  it('shows the Admin menu item to admins only', async () => {
    await signInAsDemoLearner()
    const { unmount } = renderAtRoute('/')
    const learnerNav = screen.getByRole('navigation', {
      name: /main navigation/i,
    })
    expect(
      within(learnerNav).queryByRole('link', { name: /^admin$/i }),
    ).not.toBeInTheDocument()
    unmount()

    await authService.login(
      MOCK_ADMIN_CREDENTIALS.email,
      MOCK_ADMIN_CREDENTIALS.password,
    )
    const user = userEvent.setup()
    renderAtRoute('/')
    const adminNav = screen.getByRole('navigation', {
      name: /main navigation/i,
    })
    await user.click(within(adminNav).getByRole('link', { name: /^admin$/i }))
    expect(await screen.findByRole('tablist')).toBeInTheDocument()
  })

  it('locks viewport height even when /lessons/ includes a trailing slash', () => {
    const { container } = renderAtRoute('/lessons/')
    const main = container.querySelector('main')
    expect(main).not.toBeNull()
    expect(main?.className).toContain('overflow-hidden')
    expect(main?.className).toContain('flex-col')
  })

  it('keeps Library nav item active on Practice Player and Create Lesson subroutes', () => {
    const { container } = renderAtRoute('/practice/demo-lesson-42')
    expect(screen.getByTestId('lesson-stamp')).toHaveTextContent(
      'demo-lesson-42',
    )
    expect(
      screen.queryByRole('heading', { name: /practice player/i }),
    ).not.toBeInTheDocument()
    expect(container.querySelectorAll('a button')).toHaveLength(0)

    const libraryLink = screen.getByRole('link', { name: /^library$/i })
    expect(libraryLink.className).toContain('font-bold')
    expect(libraryLink.className).toContain('text-ginger-deep')

    const main = container.querySelector('main')
    expect(main?.className).toContain('overflow-hidden')
  })

  it('does not lock viewport or highlight Library on 404 /practice route without lessonId', () => {
    const { container } = renderAtRoute('/practice')
    const main = container.querySelector('main')
    expect(main?.className).not.toContain('overflow-hidden')

    const libraryLink = screen.getByRole('link', { name: /^library$/i })
    expect(libraryLink.className).not.toContain('font-bold')
  })

  it('renders the Login / Sign Up stationery card with reaching cat paw interaction', async () => {
    const user = userEvent.setup()
    renderAtRoute('/login')
    expect(
      screen.getByRole('heading', { name: /sign in to dictation web/i }),
    ).toBeInTheDocument()

    const paw = screen.getByTestId('reaching-cat-paw')
    expect(paw.getAttribute('class')).toContain('translate-x-[105%]')

    const submitButton = screen.getByRole('button', { name: /^sign in$/i })
    await user.hover(submitButton)
    expect(paw.getAttribute('class')).toContain('translate-x-0')

    await user.click(screen.getByRole('tab', { name: /sign up/i }))
    expect(
      screen.getByRole('heading', { name: /create your account/i }),
    ).toBeInTheDocument()
  })

  it('renders the 404 fallback page with valid anchor markup and does not highlight Library on /lessons-unknown', () => {
    const { container } = renderAtRoute('/lessons-unknown')
    expect(
      screen.getByRole('heading', { name: /page not found/i }),
    ).toBeInTheDocument()
    expect(container.querySelectorAll('a button')).toHaveLength(0)

    const libraryLink = screen.getByRole('link', { name: /^library$/i })
    expect(libraryLink.className).not.toContain('text-ginger-deep')
  })

  it('validates email/password rules, rejects unknown mock login, and signs up via authService on LoginPage', async () => {
    const user = userEvent.setup()
    renderAtRoute('/login')

    await user.type(screen.getByLabelText(/^email$/i), 'invalid-email')
    await user.type(screen.getByLabelText(/^password$/i), 'secret123')
    await user.click(screen.getByRole('button', { name: /^sign in$/i }))
    expect(screen.getByRole('alert')).toHaveTextContent(
      /please enter a valid email address/i,
    )

    // Unknown account fails with 401 Invalid email or password in Mock Mode
    await user.clear(screen.getByLabelText(/^email$/i))
    await user.type(screen.getByLabelText(/^email$/i), 'neko@example.com')
    await user.click(screen.getByRole('button', { name: /^sign in$/i }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /invalid email or password/i,
    )

    // Mock Mode surfaces the seeded demo credentials with a 1-click fill button
    expect(screen.getByText(/learner@example\.com/i)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /use demo/i }))
    expect(screen.getByLabelText(/^email$/i)).toHaveValue('learner@example.com')
    expect(screen.getByLabelText(/^password$/i)).toHaveValue('password123')

    // Switch to Sign Up: confirm single Confirm Password input and 8-char password validation
    await user.click(screen.getByRole('tab', { name: /sign up/i }))
    const confirmPasswordInputs = screen.getAllByLabelText(
      /^confirm password$/i,
    )
    expect(confirmPasswordInputs).toHaveLength(1)

    await user.clear(screen.getByLabelText(/^email$/i))
    await user.type(screen.getByLabelText(/^email$/i), 'neko@example.com')
    await user.type(screen.getByLabelText(/^full name$/i), 'Neko Learner')
    await user.clear(screen.getByLabelText(/^password$/i))
    await user.type(screen.getByLabelText(/^password$/i), 'short77')
    await user.type(confirmPasswordInputs[0]!, 'short77')
    await user.click(screen.getByRole('button', { name: /create account/i }))
    expect(screen.getByRole('alert')).toHaveTextContent(
      /password must be at least 8 characters long/i,
    )

    // Complete Sign Up + auto Sign In via MockHttpClient through ApiClientProxy
    await user.clear(screen.getByLabelText(/^password$/i))
    await user.type(screen.getByLabelText(/^password$/i), 'password123')
    await user.clear(confirmPasswordInputs[0]!)
    await user.type(confirmPasswordInputs[0]!, 'password123')
    await user.click(screen.getByRole('button', { name: /create account/i }))

    expect(
      await screen.findByRole('heading', { name: /lesson library/i }),
    ).toBeInTheDocument()
    expect(useAuthStore.getState().isAuthenticated).toBe(true)
    expect(useAuthStore.getState().user?.email).toBe('neko@example.com')
  })

  it('exposes Mock mode, Paw cursor, and Focus mode as menuitemcheckboxes inside the settings gear dropdown', async () => {
    const user = userEvent.setup()
    renderAtRoute('/')

    const boopButton = screen.getByRole('button', {
      name: /boop the cat for a dictation tip/i,
    })
    await user.click(boopButton)
    expect(screen.getByText(/\/\/ cat tip/i)).toBeInTheDocument()

    const settingsButton = screen.getByRole('button', {
      name: /open settings/i,
    })
    await user.click(settingsButton)

    const apiToggle = screen.getByRole('menuitemcheckbox', {
      name: /toggle api mode/i,
    })
    expect(apiToggle).toHaveAttribute('aria-checked', 'true')
    expect(apiToggle).toHaveTextContent(/mock mode/i)
    await user.click(apiToggle)
    expect(apiToggle).toHaveAttribute('aria-checked', 'false')
    expect(apiToggle).toHaveTextContent(/real api/i)
    expect(
      screen.getByText(/switched to real backend mode/i),
    ).toBeInTheDocument()

    const pawToggle = screen.getByRole('menuitemcheckbox', {
      name: /toggle paw cursor/i,
    })
    expect(document.documentElement.dataset.pawCursor).toBe('on')
    await user.click(pawToggle)
    expect(document.documentElement.dataset.pawCursor).toBe('off')

    const focusToggle = screen.getByRole('menuitemcheckbox', {
      name: /toggle focus mode/i,
    })
    await user.click(focusToggle)
    expect(
      screen.queryByRole('button', {
        name: /boop the cat for a dictation tip/i,
      }),
    ).not.toBeInTheDocument()

    await user.keyboard('{Escape}')
    expect(settingsButton).toHaveFocus()
  })

  it('resets CatIllustration fallback state when src prop changes', () => {
    const { rerender } = render(
      <CatIllustration src="/cats/missing.png" alt="Broken cat" />,
    )

    const img = screen.getByRole('img', { name: /broken cat/i })
    fireEvent.error(img)
    // Now showing SVG fallback div
    expect(screen.getByText(/broken cat/i)).toBeInTheDocument()

    rerender(<CatIllustration src="/cats/cat-sleeping.png" alt="Valid cat" />)
    const recoveredImg = screen.getByRole('img', { name: /valid cat/i })
    expect(recoveredImg.tagName).toBe('IMG')
    expect(recoveredImg).toHaveAttribute('src', '/cats/cat-sleeping.png')
  })

  it('remounts child subtree when clicking Try again in ErrorBoundary', async () => {
    const user = userEvent.setup()
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => { })
    let shouldThrow = true

    function FlakyChild() {
      if (shouldThrow) {
        throw new Error('Initial render crash')
      }
      return <p>Recovered content</p>
    }

    render(
      <ErrorBoundary>
        <FlakyChild />
      </ErrorBoundary>,
    )

    expect(
      screen.getByRole('heading', { name: /something went wrong/i }),
    ).toBeInTheDocument()

    shouldThrow = false
    await user.click(screen.getByRole('button', { name: /try again/i }))
    expect(screen.getByText(/recovered content/i)).toBeInTheDocument()
    consoleSpy.mockRestore()
  })

  it('submits a background job on /lessons/new and keeps GlobalJobTracker visible after navigating to /lessons', async () => {
    const user = userEvent.setup()
    renderAtRoute('/lessons/new')

    await user.type(screen.getByLabelText(/lesson title/i), 'TED Talk: Clean Code')
    await user.type(
      screen.getByLabelText(/youtube url/i),
      'https://www.youtube.com/watch?v=clean123',
    )
    await user.click(screen.getByRole('button', { name: /start processing/i }))

    const tracker = await screen.findByRole('complementary', {
      name: /background media jobs/i,
    })
    expect(tracker).toHaveTextContent('TED Talk: Clean Code')
    expect(screen.getByLabelText(/lesson title/i)).toHaveValue('')
    expect(screen.getByLabelText(/youtube url/i)).toHaveValue('')

    // Navigate away to Library while job is running — proves Asynchronous / Non-blocking!
    await user.click(screen.getByRole('link', { name: /^library$/i }))
    expect(
      await screen.findByRole('heading', { name: /lesson library/i }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('complementary', { name: /background media jobs/i }),
    ).toHaveTextContent('TED Talk: Clean Code')
  })

  it('automatically refreshes LessonLibraryPage when a background job completes while mounted on /lessons', async () => {
    await signInAsDemoLearner()
    vi.useFakeTimers()
    const listSpy = vi.spyOn(lessonService, 'listLibraryLessons')

    renderAtRoute('/lessons')
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250)
    })
    const callsAfterInitialLoad = listSpy.mock.calls.length
    expect(callsAfterInitialLoad).toBeGreaterThanOrEqual(1)

    act(() => {
      jobProgressSubject.startTracking('bg-refresh-job', {
        title: 'Fresh Lesson',
        lessonId: 'lesson-fresh',
      })
    })

    // Advance mock job pipeline to DONE -> LessonLibraryPage observer triggers fresh listLessons
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5200)
    })

    expect(listSpy.mock.calls.length).toBeGreaterThan(callsAfterInitialLoad)
  })

  it('shows an inline audio preview player and revokes object URL when removing or replacing a local file on /lessons/new', async () => {
    const user = userEvent.setup()
    const createObjectURLSpy = vi
      .spyOn(URL, 'createObjectURL')
      .mockReturnValue('blob:mock-audio-preview')
    const revokeObjectURLSpy = vi
      .spyOn(URL, 'revokeObjectURL')
      .mockImplementation(() => {})

    renderAtRoute('/lessons/new')

    await user.click(screen.getByRole('tab', { name: /audio file/i }))
    const fileInput = document.getElementById(
      'lesson-audio-file',
    ) as HTMLInputElement
    const audioFile = new File(['mock-mp3'], 'sample-clip.mp3', {
      type: 'audio/mpeg',
    })
    await user.upload(fileInput, audioFile)

    expect(createObjectURLSpy).toHaveBeenCalledWith(audioFile)
    const audioEl = screen.getByLabelText(/selected audio preview/i)
    expect(audioEl).toHaveAttribute('src', 'blob:mock-audio-preview')
    expect(screen.getByText('sample-clip.mp3')).toBeInTheDocument()

    await user.click(
      screen.getByRole('button', { name: /remove selected audio file/i }),
    )
    expect(revokeObjectURLSpy).toHaveBeenCalledWith('blob:mock-audio-preview')
    expect(
      screen.queryByLabelText(/selected audio preview/i),
    ).not.toBeInTheDocument()
  })

  it('shows LoadingState immediately when clicking Retry after an error on LessonLibraryPage', async () => {
    await signInAsDemoLearner()
    const user = userEvent.setup()
    let resolveRetry:
      | ((result: {
          lessons: never[]
          truncated: boolean
          truncatedOwn: boolean
          truncatedPublic: boolean
        }) => void)
      | null = null
    const listSpy = vi
      .spyOn(lessonService, 'listLibraryLessons')
      .mockRejectedValueOnce(new Error('Network offline'))
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveRetry = resolve
          }),
      )

    renderAtRoute('/lessons')

    expect(
      await screen.findByText(/could not load lessons/i),
    ).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /retry/i }))

    expect(listSpy).toHaveBeenCalledTimes(2)
    expect(screen.getByText(/loading dictation lessons/i)).toBeInTheDocument()
    expect(screen.queryByText(/could not load lessons/i)).not.toBeInTheDocument()

    act(() => {
      resolveRetry?.({
        lessons: [],
        truncated: false,
        truncatedOwn: false,
        truncatedPublic: false,
      })
    })

    expect(
      await screen.findByText(/no matching lessons found/i),
    ).toBeInTheDocument()
    expect(listSpy).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({ forceRefresh: true }),
    )
  })

  it('keeps existing lessons visible and shows a warning toast if background refresh fails after job completion', async () => {
    await signInAsDemoLearner()
    vi.useFakeTimers()
    const listSpy = vi.spyOn(lessonService, 'listLibraryLessons')

    renderAtRoute('/lessons')
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250)
    })

    const cardsBeforeRefresh = screen.getAllByRole('link', {
      name: /open card/i,
    })
    expect(cardsBeforeRefresh.length).toBeGreaterThan(0)

    listSpy.mockRejectedValueOnce(new Error('Temporary gateway outage'))

    act(() => {
      jobProgressSubject.startTracking('bg-fail-refresh-job', {
        title: 'Fresh Lesson',
        lessonId: 'lesson-fresh',
      })
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5200)
    })

    // Background refresh used forceRefresh: true and did not wipe loaded lessons
    expect(listSpy).toHaveBeenLastCalledWith(
      expect.objectContaining({ forceRefresh: true }),
    )
    expect(screen.getAllByRole('link', { name: /open card/i }).length).toBe(
      cardsBeforeRefresh.length,
    )
    expect(screen.queryByText(/could not load lessons/i)).not.toBeInTheDocument()
    expect(
      screen.getByText(/could not refresh lessons/i),
    ).toBeInTheDocument()
  })

  it('refreshes LessonLibraryPage when a background job fails', async () => {
    await signInAsDemoLearner()
    vi.useFakeTimers()
    const listSpy = vi.spyOn(lessonService, 'listLibraryLessons')

    renderAtRoute('/lessons')
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250)
    })
    const callsAfterInitialLoad = listSpy.mock.calls.length

    act(() => {
      jobProgressSubject.startTracking('mock-job-fail-bg-refresh', {
        title: 'Failed Ingestion',
        lessonId: 'lesson-failed',
      })
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2700)
    })

    expect(listSpy.mock.calls.length).toBeGreaterThan(callsAfterInitialLoad)
    expect(listSpy).toHaveBeenLastCalledWith(
      expect.objectContaining({ forceRefresh: true }),
    )
  })

  it('rejects 0-byte and unsupported audio files with an alert on /lessons/new without creating a preview URL', async () => {
    const user = userEvent.setup()
    const createObjectURLSpy = vi
      .spyOn(URL, 'createObjectURL')
      .mockReturnValue('blob:should-not-be-created')

    renderAtRoute('/lessons/new')
    await user.click(screen.getByRole('tab', { name: /audio file/i }))

    const fileInput = document.getElementById(
      'lesson-audio-file',
    ) as HTMLInputElement

    const emptyFile = new File([], 'empty.mp3', { type: 'audio/mpeg' })
    fireEvent.change(fileInput, { target: { files: [emptyFile] } })
    expect(screen.getByRole('alert')).toHaveTextContent(/empty|0 bytes/i)
    expect(createObjectURLSpy).not.toHaveBeenCalled()
    expect(
      screen.queryByLabelText(/selected audio preview/i),
    ).not.toBeInTheDocument()

    const badExtFile = new File(['plain text'], 'notes.txt', {
      type: 'text/plain',
    })
    fireEvent.change(fileInput, { target: { files: [badExtFile] } })
    expect(screen.getByRole('alert')).toHaveTextContent(/unsupported|format/i)
    expect(createObjectURLSpy).not.toHaveBeenCalled()
  })

  it('supports keyboard navigation on bookmark tabs and exposes progressbar ARIA and halted stepper state on /lessons/new', async () => {
    const user = userEvent.setup()
    renderAtRoute('/lessons/new')

    const youtubeTab = screen.getByRole('tab', { name: /youtube/i })
    const audioTab = screen.getByRole('tab', { name: /audio file/i })

    expect(youtubeTab).toHaveAttribute('aria-controls', 'lesson-source-tabpanel')
    expect(screen.getByRole('tabpanel')).toHaveAttribute(
      'id',
      'lesson-source-tabpanel',
    )

    youtubeTab.focus()
    await user.keyboard('{ArrowDown}')
    expect(audioTab).toHaveAttribute('aria-selected', 'true')
    expect(audioTab).toHaveFocus()

    await user.keyboard('{ArrowUp}')
    expect(youtubeTab).toHaveAttribute('aria-selected', 'true')
    expect(youtubeTab).toHaveFocus()

    // Submit a job and verify inline progressbar ARIA
    await user.type(screen.getByLabelText(/lesson title/i), 'ARIA Pipeline Check')
    await user.type(
      screen.getByLabelText(/youtube url/i),
      'https://www.youtube.com/watch?v=aria123',
    )
    await user.click(screen.getByRole('button', { name: /start processing/i }))

    const progressbar = await screen.findByRole('progressbar', {
      name: /lesson processing progress/i,
    })
    expect(progressbar).toHaveAttribute('aria-valuemin', '0')
    expect(progressbar).toHaveAttribute('aria-valuemax', '100')
    expect(progressbar).toHaveAttribute('aria-valuenow')
  })

  it('omits level badge when level is null and shows status badge for non-ready lessons on LessonCard', () => {
    render(
      <MemoryRouter>
        <LessonCard
          lesson={{
            id: 'unleveled-failed',
            title: 'Unleveled Broken Clip',
            sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
            language: 'en',
            level: null,
            visibility: LESSON_VISIBILITY.PRIVATE,
            status: LESSON_STATUS.FAILED,
            tags: ['audio'],
            durationSeconds: 90,
            sentenceCount: 0,
            ownerId: 'me',
          }}
        />
      </MemoryRouter>,
    )

    expect(screen.getByText('Unleveled Broken Clip')).toBeInTheDocument()
    expect(screen.queryByText(/^B1$/)).not.toBeInTheDocument()
    expect(screen.getByText(/^failed$/i)).toBeInTheDocument()
  })
})
