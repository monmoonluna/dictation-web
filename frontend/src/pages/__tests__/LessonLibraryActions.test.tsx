import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ToastViewport } from '@/components/common/ToastViewport'
import { AccuracyTrendChart } from '@/features/analytics/AccuracyTrendChart'
import { LessonCard } from '@/features/library/LessonCard'
import { LessonSummaryPanel } from '@/features/practice/LessonSummaryPanel'
import { LessonLibraryPage } from '@/pages/LessonLibraryPage'
import {
  ApiError,
  apiClient,
  MOCK_ADMIN_CREDENTIALS,
  MOCK_DEMO_CREDENTIALS,
  resetMockHttpClient,
} from '@/patterns/proxy'
import { DEFAULT_PERMISSIONS } from '@/patterns/state'
import { AppRouter } from '@/routes/AppRouter'
import { ROUTES } from '@/routes/paths'
import { authService, lessonService } from '@/services'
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

function signInAsDemoLearner() {
  return authService.login(
    MOCK_DEMO_CREDENTIALS.email,
    MOCK_DEMO_CREDENTIALS.password,
  )
}

function findCard(title: RegExp): HTMLElement {
  return screen.getByText(title).closest('article')!
}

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

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('never nests <button> inside <a> and shows management controls only on owned lessons', async () => {
    await signInAsDemoLearner()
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
    await signInAsDemoLearner()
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
            ownerId: 'mock-user-demo',
          }}
          canEdit
          canModerate
          onEdit={() => {}}
          onToggleVisibility={() => {}}
          onDelete={() => {}}
        />
      </MemoryRouter>,
    )
    expect(screen.getByRole('button', { name: /submit for review/i })).toBeDisabled()
  })

  it('still allows making a shared lesson private while it is reprocessing', () => {
    render(
      <MemoryRouter>
        <LessonCard
          lesson={{
            id: 'shared-reprocessing',
            title: 'Shared Clip',
            sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
            language: 'en',
            level: null,
            visibility: LESSON_VISIBILITY.PUBLIC,
            status: LESSON_STATUS.PROCESSING,
            tags: [],
            durationSeconds: 0,
            sentenceCount: 0,
            ownerId: 'mock-user-demo',
          }}
          canEdit
          canModerate
          onEdit={() => {}}
          onToggleVisibility={() => {}}
          onDelete={() => {}}
        />
      </MemoryRouter>,
    )
    const makePrivate = screen.getByRole('button', { name: /make private/i })
    expect(makePrivate).toBeEnabled()
    expect(makePrivate).toHaveAttribute('title', 'Make private')
  })

  it('closes EditLessonDialog on Escape and supports switching pending review back to private', async () => {
    const user = userEvent.setup()
    await signInAsDemoLearner()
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

  it('asks guests to sign in and never calls the lesson endpoints', async () => {
    const getSpy = vi.spyOn(apiClient, 'get')
    renderLibrary()

    expect(
      await screen.findByText(/sign in to browse lessons/i),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /^sign in$/i })).toHaveAttribute(
      'href',
      ROUTES.LOGIN,
    )
    expect(screen.queryByTestId('library-card-grid')).not.toBeInTheDocument()
    expect(
      getSpy.mock.calls.some(([path]) => String(path).startsWith('/lessons')),
    ).toBe(false)
  })

  it("lists the learner's own lessons plus the public catalog, but not other users' private lessons", async () => {
    await authService.login('maya@example.com', 'password123')
    renderLibrary()
    await screen.findByTestId('library-card-grid')

    // Demo learner's private lesson is not returned by either endpoint.
    expect(
      screen.queryByText(/engineering standup & sprint demo phrases/i),
    ).not.toBeInTheDocument()

    const ownPublic = findCard(/the secret social lives of city cats/i)
    expect(within(ownPublic).getByRole('button', { name: /edit lesson/i })).toBeInTheDocument()

    const adminPublic = findCard(/ordering coffee like a local in london/i)
    expect(within(adminPublic).queryByRole('button', { name: /edit lesson/i })).not.toBeInTheDocument()
    expect(within(adminPublic).queryByRole('button', { name: /delete lesson/i })).not.toBeInTheDocument()
  })

  it("lets admins change visibility and delete, but not edit, another user's public lesson", async () => {
    await authService.login(
      MOCK_ADMIN_CREDENTIALS.email,
      MOCK_ADMIN_CREDENTIALS.password,
    )
    renderLibrary()
    await screen.findByTestId('library-card-grid')

    const mayaPublic = findCard(/the secret social lives of city cats/i)
    expect(within(mayaPublic).queryByRole('button', { name: /edit lesson/i })).not.toBeInTheDocument()
    expect(within(mayaPublic).getByRole('button', { name: /make private/i })).toBeEnabled()
    expect(
      within(mayaPublic).getByRole('button', {
        name: /admin delete user lesson/i,
      }),
    ).toBeInTheDocument()

    const adminOwned = findCard(/ordering coffee like a local in london/i)
    expect(within(adminOwned).getByRole('button', { name: /edit lesson/i })).toBeInTheDocument()
    expect(within(adminOwned).getByRole('button', { name: /^delete lesson$/i })).toBeInTheDocument()
  })

  it("warns explicitly in dialog and toast when an admin permanently deletes another user's public lesson", async () => {
    const user = userEvent.setup()
    await authService.login(
      MOCK_ADMIN_CREDENTIALS.email,
      MOCK_ADMIN_CREDENTIALS.password,
    )
    renderLibrary()
    await screen.findByTestId('library-card-grid')

    const mayaPublic = findCard(/the secret social lives of city cats/i)
    await user.click(
      within(mayaPublic).getByRole('button', {
        name: /admin delete user lesson/i,
      }),
    )

    const dialog = screen.getByRole('dialog')
    expect(
      within(dialog).getByRole('heading', {
        name: /permanently delete user lesson\?/i,
      }),
    ).toBeInTheDocument()
    expect(dialog).toHaveTextContent(/another user's lesson/i)

    await user.click(
      within(dialog).getByRole('button', { name: /^delete permanently$/i }),
    )

    expect(
      await screen.findByText(/was permanently deleted from the platform/i),
    ).toBeInTheDocument()
    expect(
      screen.queryByText(/was removed from your library/i),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByText('The Secret Social Lives of City Cats'),
    ).not.toBeInTheDocument()
  })

  it("removes another user's lesson from the admin's library once it is made private", async () => {
    const user = userEvent.setup()
    await authService.login(
      MOCK_ADMIN_CREDENTIALS.email,
      MOCK_ADMIN_CREDENTIALS.password,
    )
    renderLibrary()
    await screen.findByTestId('library-card-grid')

    const mayaPublic = findCard(/the secret social lives of city cats/i)
    await user.click(within(mayaPublic).getByRole('button', { name: /make private/i }))

    expect(
      await screen.findByText(/was removed from the public catalog/i),
    ).toBeInTheDocument()
    // Exact match: the card title, not the toast that quotes it.
    expect(
      screen.queryByText('The Secret Social Lives of City Cats'),
    ).not.toBeInTheDocument()
  })

  it('reloads the library after a delete so an older in-flight load cannot resurrect the row', async () => {
    const user = userEvent.setup()
    await signInAsDemoLearner()
    const listSpy = vi.spyOn(lessonService, 'listLibraryLessons')
    renderLibrary()
    await screen.findByTestId('library-card-grid')
    listSpy.mockClear()

    const owned = findCard(/engineering standup & sprint demo phrases/i)
    await user.click(within(owned).getByRole('button', { name: /delete lesson/i }))
    await user.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: /^delete$/i }),
    )

    await vi.waitFor(() => {
      expect(listSpy).toHaveBeenCalledWith(
        expect.objectContaining({ forceRefresh: true }),
      )
    })
    expect(
      screen.queryByText('Engineering Standup & Sprint Demo Phrases'),
    ).not.toBeInTheDocument()
  })

  it('skips /lessons/public when filtered to My Lessons and displays a truncation notice when the catalog hits the page cap', async () => {
    const user = userEvent.setup()
    await signInAsDemoLearner()
    const getSpy = vi.spyOn(apiClient, 'get')
    const listSpy = vi.spyOn(lessonService, 'listLibraryLessons')

    renderLibrary()
    await screen.findByTestId('library-card-grid')

    getSpy.mockClear()
    listSpy.mockClear()

    await user.click(
      screen.getByRole('button', { name: /toggle advanced search/i }),
    )
    await user.click(screen.getByRole('button', { name: /^my lessons$/i }))

    await vi.waitFor(() => {
      expect(listSpy).toHaveBeenCalledWith(
        expect.objectContaining({ includePublic: false }),
      )
    })
    expect(getSpy.mock.calls.some(([path]) => path === '/lessons/public')).toBe(
      false,
    )

    // Verify public truncation banner suggests My Lessons
    listSpy.mockResolvedValueOnce({
      lessons: [
        {
          id: 'my-standup-notes',
          title: 'Engineering Standup & Sprint Demo Phrases',
          sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
          language: 'en',
          level: null,
          visibility: LESSON_VISIBILITY.PRIVATE,
          status: LESSON_STATUS.READY,
          tags: [],
          durationSeconds: 120,
          sentenceCount: 5,
          ownerId: 'mock-user-demo',
        },
      ],
      truncated: true,
      truncatedOwn: false,
      truncatedPublic: true,
    })

    await user.click(screen.getByRole('button', { name: /^community$/i }))
    const publicNotice = await screen.findByTestId('library-truncated-notice')
    expect(publicNotice).toHaveTextContent(/capped at 5 pages per list/i)
    expect(publicNotice).toHaveTextContent(/switch to my lessons/i)

    // When only the caller's own list is truncated while browsing All,
    // do not misattribute it to the public catalog or suggest My Lessons.
    await user.click(screen.getByRole('button', { name: /^my lessons$/i }))
    await screen.findByTestId('library-card-grid')

    listSpy.mockResolvedValueOnce({
      lessons: [
        {
          id: 'my-standup-notes',
          title: 'Engineering Standup & Sprint Demo Phrases',
          sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
          language: 'en',
          level: null,
          visibility: LESSON_VISIBILITY.PRIVATE,
          status: LESSON_STATUS.READY,
          tags: [],
          durationSeconds: 120,
          sentenceCount: 5,
          ownerId: 'mock-user-demo',
        },
      ],
      truncated: true,
      truncatedOwn: true,
      truncatedPublic: false,
    })

    const sidebar = screen.getByRole('complementary', {
      name: /advanced lesson search/i,
    })
    await user.click(within(sidebar).getAllByRole('button', { name: /^all$/i })[0]!)
    const ownNotice = await screen.findByTestId('library-truncated-notice')
    expect(ownNotice).toHaveTextContent(/your own lessons/i)
    expect(ownNotice).not.toHaveTextContent(/switch to my lessons/i)

    // Own-only truncation is hidden when browsing Community (which excludes own lessons).
    await user.click(within(sidebar).getByRole('button', { name: /^community$/i }))
    expect(
      screen.queryByTestId('library-truncated-notice'),
    ).not.toBeInTheDocument()

    // When both lists hit the cap, mention both lists without blaming only one.
    await user.click(screen.getByRole('button', { name: /^my lessons$/i }))
    await screen.findByTestId('library-card-grid')
    listSpy.mockResolvedValueOnce({
      lessons: [
        {
          id: 'my-standup-notes',
          title: 'Engineering Standup & Sprint Demo Phrases',
          sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
          language: 'en',
          level: null,
          visibility: LESSON_VISIBILITY.PRIVATE,
          status: LESSON_STATUS.READY,
          tags: [],
          durationSeconds: 120,
          sentenceCount: 5,
          ownerId: 'mock-user-demo',
        },
      ],
      truncated: true,
      truncatedOwn: true,
      truncatedPublic: true,
    })
    await user.click(within(sidebar).getAllByRole('button', { name: /^all$/i })[0]!)
    const bothNotice = await screen.findByTestId('library-truncated-notice')
    expect(bothNotice).toHaveTextContent(
      /both your lessons and the public catalog/i,
    )
    // In Community mode, own truncation is excluded so the banner shows public-only copy.
    await user.click(within(sidebar).getByRole('button', { name: /^community$/i }))
    const communityBothNotice = await screen.findByTestId(
      'library-truncated-notice',
    )
    expect(communityBothNotice).toHaveTextContent(/older public catalog items/i)
    expect(communityBothNotice).not.toHaveTextContent(
      /both your lessons and the public catalog/i,
    )
  })

  it('shows error state with Retry when switching from My Lessons to Community fails to load public lessons', async () => {
    const user = userEvent.setup()
    await signInAsDemoLearner()
    const listSpy = vi.spyOn(lessonService, 'listLibraryLessons')

    renderLibrary()
    await screen.findByTestId('library-card-grid')

    await user.click(
      screen.getByRole('button', { name: /toggle advanced search/i }),
    )
    await user.click(screen.getByRole('button', { name: /^my lessons$/i }))
    await screen.findByTestId('library-card-grid')

    listSpy.mockRejectedValueOnce(
      new ApiError({
        status: 503,
        code: 'HTTP_503',
        message: 'Public catalog unavailable',
      }),
    )

    await user.click(screen.getByRole('button', { name: /^community$/i }))
    expect(
      await screen.findByText(/could not load lessons/i),
    ).toBeInTheDocument()
    expect(screen.getByText(/public catalog unavailable/i)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /retry/i }))
    expect(
      await screen.findByText(/ordering coffee like a local in london/i),
    ).toBeInTheDocument()
  })

  it('rejects more than 10 tags in the edit dialog before calling the API', async () => {
    const user = userEvent.setup()
    await signInAsDemoLearner()
    const updateSpy = vi.spyOn(lessonService, 'updateLesson')
    renderLibrary()
    await screen.findByTestId('library-card-grid')

    const owned = findCard(/engineering standup & sprint demo phrases/i)
    await user.click(within(owned).getByRole('button', { name: /edit lesson/i }))
    const dialog = screen.getByRole('dialog', { name: /edit lesson/i })
    const tagsInput = within(dialog).getByLabelText(/^tags$/i)
    await user.clear(tagsInput)
    await user.type(
      tagsInput,
      Array.from({ length: 11 }, (_, index) => `tag${index}`).join(','),
    )
    await user.click(within(dialog).getByRole('button', { name: /save changes/i }))

    expect(within(dialog).getByRole('alert')).toHaveTextContent(
      /at most 10 tags \(you entered 11\)/i,
    )
    expect(updateSpy).not.toHaveBeenCalled()
    expect(within(dialog).getByLabelText(/lesson title/i)).toHaveAttribute(
      'maxLength',
      '200',
    )
  })

  it('filters the merged library by Source (My Lessons / Community)', async () => {
    const user = userEvent.setup()
    await signInAsDemoLearner()
    renderLibrary()
    await screen.findByTestId('library-card-grid')

    await user.click(screen.getByRole('button', { name: /toggle advanced search/i }))
    const sidebar = screen.getByRole('complementary', {
      name: /advanced lesson search/i,
    })

    await user.click(within(sidebar).getByRole('button', { name: /^my lessons$/i }))
    expect(screen.getByText(/engineering standup & sprint demo phrases/i)).toBeInTheDocument()
    expect(screen.queryByText(/ordering coffee like a local in london/i)).not.toBeInTheDocument()

    await user.click(within(sidebar).getByRole('button', { name: /^community$/i }))
    expect(screen.getByText(/ordering coffee like a local in london/i)).toBeInTheDocument()
    expect(
      screen.queryByText(/engineering standup & sprint demo phrases/i),
    ).not.toBeInTheDocument()
  })

  it('forwards debounced search text as q to listLibraryLessons for server-side filtering', async () => {
    const user = userEvent.setup()
    await signInAsDemoLearner()
    const listSpy = vi.spyOn(lessonService, 'listLibraryLessons')

    renderLibrary()
    await screen.findByTestId('library-card-grid')
    listSpy.mockClear()

    await user.click(
      screen.getByRole('button', { name: /toggle advanced search/i }),
    )
    const searchInput = screen.getByRole('searchbox')

    // Bare '#' resolves to the same empty serverQueryKey and must not refetch.
    await user.type(searchInput, '#')
    await new Promise((resolve) => window.setTimeout(resolve, 300))
    expect(listSpy).not.toHaveBeenCalled()
    await user.clear(searchInput)

    await user.type(searchInput, 'coffee')

    await vi.waitFor(
      () => {
        expect(listSpy).toHaveBeenCalledWith(
          expect.objectContaining({ q: 'coffee', includePublic: true }),
        )
      },
      { timeout: 5000 },
    )
    expect(
      screen.getByText(/ordering coffee like a local in london/i),
    ).toBeInTheDocument()

    // #tag queries route to `tags` (not `q`) so Real API mode can match tags.
    listSpy.mockClear()
    await user.clear(searchInput)
    await user.type(searchInput, '#workplace')
    await vi.waitFor(
      () => {
        expect(listSpy).toHaveBeenCalledWith(
          expect.objectContaining({
            q: undefined,
            tags: ['workplace'],
            includePublic: true,
          }),
        )
      },
      { timeout: 5000 },
    )
    expect(
      await screen.findByText(/engineering standup & sprint demo phrases/i),
    ).toBeInTheDocument()

    // Multi-tag #daily-life #british must survive server + client composition
    listSpy.mockClear()
    await user.clear(searchInput)
    await user.type(searchInput, '#daily-life #british')
    await vi.waitFor(
      () => {
        expect(listSpy).toHaveBeenCalledWith(
          expect.objectContaining({
            q: undefined,
            tags: ['daily-life', 'british'],
            includePublic: true,
          }),
        )
      },
      { timeout: 5000 },
    )
    expect(
      await screen.findByText(/ordering coffee like a local in london/i),
    ).toBeInTheDocument()
    expect(
      screen.queryByText(/engineering standup & sprint demo phrases/i),
    ).not.toBeInTheDocument()

    // Mixed title + #tag queries work in both orders (coffee #british and #british coffee)
    listSpy.mockClear()
    await user.clear(searchInput)
    await user.type(searchInput, 'coffee #british')
    await vi.waitFor(
      () => {
        expect(listSpy).toHaveBeenCalledWith(
          expect.objectContaining({
            q: 'coffee',
            tags: ['british'],
            includePublic: true,
          }),
        )
      },
      { timeout: 5000 },
    )
    expect(
      await screen.findByText(/ordering coffee like a local in london/i),
    ).toBeInTheDocument()

    listSpy.mockClear()
    await user.clear(searchInput)
    await user.type(searchInput, '#british coffee')
    await vi.waitFor(
      () => {
        expect(listSpy).toHaveBeenCalledWith(
          expect.objectContaining({
            q: 'coffee',
            tags: ['british'],
            includePublic: true,
          }),
        )
      },
      { timeout: 5000 },
    )
    expect(
      await screen.findByText(/ordering coffee like a local in london/i),
    ).toBeInTheDocument()

    // Replacing a narrow search (#tech) with a disjoint query (london) must show
    // Searching loading state rather than a false "No matching lessons found" while pending.
    listSpy.mockClear()
    await user.clear(searchInput)
    await user.type(searchInput, '#tech')
    await vi.waitFor(
      () => {
        expect(listSpy).toHaveBeenCalledWith(
          expect.objectContaining({
            q: undefined,
            tags: ['tech'],
            includePublic: true,
          }),
        )
      },
      { timeout: 5000 },
    )
    await vi.waitFor(() => {
      expect(
        screen.queryByText(/ordering coffee like a local in london/i),
      ).not.toBeInTheDocument()
    })
    let resolveLondon:
      | ((value: Awaited<ReturnType<typeof lessonService.listLibraryLessons>>) => void)
      | null = null
    listSpy.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveLondon = resolve
        }),
    )
    await user.click(searchInput)
    await user.keyboard('{Control>}a{/Control}london')
    expect(screen.getByText(/searching lessons/i)).toBeInTheDocument()
    expect(
      screen.queryByText(/no matching lessons found/i),
    ).not.toBeInTheDocument()
    await vi.waitFor(
      () => {
        expect(resolveLondon).not.toBeNull()
      },
      { timeout: 5000 },
    )
    resolveLondon!({
      lessons: [
        {
          id: 'daily-coffee-talk',
          title: 'Ordering Coffee Like a Local in London',
          sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
          language: 'en',
          level: null,
          visibility: LESSON_VISIBILITY.PUBLIC,
          status: LESSON_STATUS.READY,
          tags: ['daily-life', 'british'],
          durationSeconds: 185,
          sentenceCount: 16,
          ownerId: 'mock-user-admin',
        },
      ],
      truncated: false,
      truncatedOwn: false,
      truncatedPublic: false,
    })
    expect(
      await screen.findByText(/ordering coffee like a local in london/i),
    ).toBeInTheDocument()

    // Once synced, server results are authoritative and never dropped by client query matching
    await user.clear(searchInput)
    await screen.findByText(/engineering standup & sprint demo phrases/i)
    listSpy.mockResolvedValueOnce({
      lessons: [
        {
          id: 'server-synonym-match',
          title: 'Unrelated Title Returned By Server',
          sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
          language: 'en',
          level: null,
          visibility: LESSON_VISIBILITY.PUBLIC,
          status: LESSON_STATUS.READY,
          tags: [],
          durationSeconds: 90,
          sentenceCount: 4,
          ownerId: 'mock-user-demo',
        },
      ],
      truncated: false,
      truncatedOwn: false,
      truncatedPublic: false,
    })
    await user.type(searchInput, 'synonym-only-on-server')
    expect(
      await screen.findByText(/unrelated title returned by server/i),
    ).toBeInTheDocument()

    // A failed search refetch for a new query must show Error + Retry, not stale results.
    await user.clear(searchInput)
    await screen.findByText(/ordering coffee like a local in london/i)

    listSpy.mockRejectedValueOnce(
      new ApiError({
        status: 503,
        code: 'HTTP_503',
        message: 'Search service unavailable',
      }),
    )
    await user.type(searchInput, 'unmatched-query')
    expect(
      await screen.findByText(/could not load lessons/i),
    ).toBeInTheDocument()
    expect(screen.getByText(/search service unavailable/i)).toBeInTheDocument()
  })

  it('splits post-tag title words client-side without flashing Searching lessons when extraTerms change', async () => {
    const user = userEvent.setup()
    await signInAsDemoLearner()
    const listSpy = vi.spyOn(lessonService, 'listLibraryLessons')

    renderLibrary()
    await screen.findByTestId('library-card-grid')
    listSpy.mockClear()

    await user.click(
      screen.getByRole('button', { name: /toggle advanced search/i }),
    )
    const searchInput = screen.getByRole('searchbox')
    await user.type(searchInput, 'coffee #british london')
    await vi.waitFor(
      () => {
        expect(listSpy).toHaveBeenCalledWith(
          expect.objectContaining({
            q: 'coffee',
            tags: ['british'],
            includePublic: true,
          }),
        )
      },
      { timeout: 5000 },
    )
    expect(
      await screen.findByText(/ordering coffee like a local in london/i),
    ).toBeInTheDocument()

    // Appending an unmatched extraTerm must keep serverQueryKey stable and
    // show the empty state immediately without flashing "Searching lessons..." or refetching.
    listSpy.mockClear()
    await user.type(searchInput, ' absent')
    expect(screen.getByText(/no matching lessons found/i)).toBeInTheDocument()
    expect(screen.queryByText(/searching lessons/i)).not.toBeInTheDocument()
    await new Promise((resolve) => window.setTimeout(resolve, 300))
    expect(listSpy).not.toHaveBeenCalled()
  })

  it('shows Updating lessons instead of Searching lessons during a pending forced reload on an empty view', async () => {
    const user = userEvent.setup()
    await signInAsDemoLearner()
    const listSpy = vi.spyOn(lessonService, 'listLibraryLessons')

    renderLibrary()
    await screen.findByTestId('library-card-grid')

    await user.click(
      screen.getByRole('button', { name: /toggle advanced search/i }),
    )
    await user.click(screen.getByRole('button', { name: /^my lessons$/i }))
    await screen.findByText(/engineering standup & sprint demo phrases/i)

    let resolveReload:
      | ((
          value: Awaited<ReturnType<typeof lessonService.listLibraryLessons>>,
        ) => void)
      | null = null
    listSpy.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveReload = resolve
        }),
    )

    const ownCard = findCard(/engineering standup & sprint demo phrases/i)
    await user.click(within(ownCard).getByRole('button', { name: /delete lesson/i }))
    const deleteDialog = screen.getByRole('dialog', { name: /delete lesson\?/i })
    await user.click(within(deleteDialog).getByRole('button', { name: /^delete$/i }))
    await vi.waitFor(() => {
      expect(resolveReload).not.toBeNull()
    })

    // Filter to C1 (0 own lessons) while the forced reload is still in flight.
    await user.click(screen.getByRole('button', { name: /^c1$/i }))
    expect(screen.getByText(/updating lessons/i)).toBeInTheDocument()
    expect(screen.queryByText(/searching lessons/i)).not.toBeInTheDocument()

    resolveReload!({
      lessons: [],
      truncated: false,
      truncatedOwn: false,
      truncatedPublic: false,
    })
    expect(
      await screen.findByText(/no matching lessons found/i),
    ).toBeInTheDocument()
  })

  it('shows the "Action not allowed" toast for backend INVALID_LESSON errors', async () => {
    const user = userEvent.setup()
    await signInAsDemoLearner()
    vi.spyOn(lessonService, 'setLessonVisibility').mockRejectedValueOnce(
      new ApiError({
        status: 400,
        code: 'INVALID_LESSON',
        message: 'A draft lesson cannot be shared',
      }),
    )
    renderLibrary()
    await screen.findByTestId('library-card-grid')

    const owned = findCard(/engineering standup & sprint demo phrases/i)
    await user.click(within(owned).getByRole('button', { name: /submit for review/i }))

    expect(await screen.findByText(/action not allowed/i)).toBeInTheDocument()
    expect(screen.getByText('A draft lesson cannot be shared')).toBeInTheDocument()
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

    // 0. Guest Library asks to sign in; sign in as the demo learner
    expect(
      await screen.findByText(/sign in to browse lessons/i),
    ).toBeInTheDocument()
    const guestMain = container.querySelector('main')!
    await user.click(within(guestMain).getByRole('link', { name: /^sign in$/i }))
    await user.click(await screen.findByRole('button', { name: /use demo/i }))
    await user.click(screen.getByRole('button', { name: /^sign in$/i }))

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

    // 3. Learners do not get an Admin menu item (the route guard still
    //    covers direct /admin visits, see AdminPage tests).
    const authedNav = screen.getByRole('navigation', {
      name: /main navigation/i,
    })
    expect(
      within(authedNav).queryByRole('link', { name: /^admin$/i }),
    ).not.toBeInTheDocument()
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
