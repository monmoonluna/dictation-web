import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ToastViewport } from '@/components/common/ToastViewport'
import {
  apiClient,
  MOCK_ADMIN_CREDENTIALS,
  MOCK_DEMO_CREDENTIALS,
  resetMockHttpClient,
} from '@/patterns/proxy'
import { AppRouter } from '@/routes/AppRouter'
import { adminService, authService } from '@/services'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { useToastStore } from '@/store/toastStore'
import {
  JOB_STATUS,
  LESSON_LEVELS,
  LESSON_STATUS,
  LESSON_VISIBILITY,
  MEDIA_SOURCE_KINDS,
  type AdminJob,
} from '@/types'

function makeAdminJob(jobId: string): AdminJob {
  return {
    jobId,
    lessonId: `lesson-${jobId}`,
    lessonTitle: `Lesson ${jobId}`,
    ownerEmail: null,
    status: JOB_STATUS.TRANSCRIBING,
    attempt: 1,
    maxAttempts: 3,
    version: 1,
    error: null,
    errorKind: null,
    cancelRequested: false,
    isStalled: false,
    createdAt: '2026-12-01T00:00:00Z',
    updatedAt: '2026-12-01T00:00:00Z',
  }
}

function renderAtRoute(initialRoute: string) {
  return render(
    <MemoryRouter initialEntries={[initialRoute]}>
      <AppRouter />
      <ToastViewport />
    </MemoryRouter>,
  )
}

describe('AdminRouteGuard & AdminPage (M7)', () => {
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

  it('blocks guest visitors on /admin with Admin Sign-In Required and makes zero adminService calls', () => {
    const listUsersSpy = vi.spyOn(adminService, 'listUsers')
    const listPendingSpy = vi.spyOn(adminService, 'listPendingLessons')
    const listJobsSpy = vi.spyOn(adminService, 'listJobs')
    const listAuditSpy = vi.spyOn(adminService, 'listAuditLogs')

    const { container } = renderAtRoute('/admin')

    expect(
      screen.getByRole('heading', { name: /admin sign-in required/i }),
    ).toBeInTheDocument()
    const signInLinks = screen.getAllByRole('link', { name: /sign in/i })
    expect(
      signInLinks.some((link) => link.getAttribute('href') === '/login'),
    ).toBe(true)
    expect(container.querySelectorAll('a button')).toHaveLength(0)

    expect(listUsersSpy).not.toHaveBeenCalled()
    expect(listPendingSpy).not.toHaveBeenCalled()
    expect(listJobsSpy).not.toHaveBeenCalled()
    expect(listAuditSpy).not.toHaveBeenCalled()
  })

  it('blocks signed-in non-admin learner on /admin with 403 FORBIDDEN and makes zero adminService calls', async () => {
    await authService.login(
      MOCK_DEMO_CREDENTIALS.email,
      MOCK_DEMO_CREDENTIALS.password,
    )

    const listUsersSpy = vi.spyOn(adminService, 'listUsers')
    const listPendingSpy = vi.spyOn(adminService, 'listPendingLessons')
    const listJobsSpy = vi.spyOn(adminService, 'listJobs')
    const listAuditSpy = vi.spyOn(adminService, 'listAuditLogs')

    const { container } = renderAtRoute('/admin')

    expect(screen.getByText(/403 forbidden/i)).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: /admin access restricted/i }),
    ).toBeInTheDocument()
    expect(container.querySelectorAll('a button')).toHaveLength(0)

    expect(listUsersSpy).not.toHaveBeenCalled()
    expect(listPendingSpy).not.toHaveBeenCalled()
    expect(listJobsSpy).not.toHaveBeenCalled()
    expect(listAuditSpy).not.toHaveBeenCalled()
  })

  it('provides a Use admin helper beside Use demo on LoginPage in Mock Mode', async () => {
    const user = userEvent.setup()
    renderAtRoute('/login')

    await user.click(screen.getByRole('button', { name: /use admin/i }))
    expect(screen.getByLabelText(/^email$/i)).toHaveValue(
      MOCK_ADMIN_CREDENTIALS.email,
    )
    expect(screen.getByLabelText(/^password$/i)).toHaveValue(
      MOCK_ADMIN_CREDENTIALS.password,
    )

    await user.click(screen.getByRole('button', { name: /use demo/i }))
    expect(screen.getByLabelText(/^email$/i)).toHaveValue(
      MOCK_DEMO_CREDENTIALS.email,
    )
    expect(screen.getByLabelText(/^password$/i)).toHaveValue(
      MOCK_DEMO_CREDENTIALS.password,
    )
  })

  it('renders 3-tab Admin Console for admin, locks a learner, approves a pending lesson, and inspects active & stalled jobs', async () => {
    const user = userEvent.setup()
    await authService.login(
      MOCK_ADMIN_CREDENTIALS.email,
      MOCK_ADMIN_CREDENTIALS.password,
    )

    const { container } = renderAtRoute('/admin')

    // 3 tabs present inside tablist
    const tablist = screen.getByRole('tablist')
    const usersTab = within(tablist).getByRole('tab', { name: /^users$/i })
    const reviewTab = within(tablist).getByRole('tab', {
      name: /public lesson review/i,
    })
    const jobsTab = within(tablist).getByRole('tab', {
      name: /jobs monitor/i,
    })
    const auditTab = within(tablist).getByRole('tab', { name: /audit log/i })
    expect(usersTab).toHaveAttribute('aria-selected', 'true')

    // Users table loads with self-lock disabled on own admin row
    const usersTable = await screen.findByRole('table', {
      name: /registered users/i,
    })
    const adminRow = within(usersTable)
      .getByText(MOCK_ADMIN_CREDENTIALS.email)
      .closest('tr')
    expect(adminRow).not.toBeNull()
    expect(
      within(adminRow!).getByRole('button', { name: /lock/i }),
    ).toBeDisabled()

    // Lock learner via ConfirmDialog
    const learnerRow = within(usersTable)
      .getByText(MOCK_DEMO_CREDENTIALS.email)
      .closest('tr')
    expect(learnerRow).not.toBeNull()
    await user.click(within(learnerRow!).getByRole('button', { name: /lock/i }))

    const lockDialog = await screen.findByRole('dialog')
    await user.click(
      within(lockDialog).getByRole('button', { name: /lock account|confirm/i }),
    )

    // Row updates to Locked with Unlock action
    expect(
      await within(learnerRow!).findByRole('button', { name: /unlock/i }),
    ).toBeInTheDocument()
    expect(within(learnerRow!).getByText(/locked/i)).toBeInTheDocument()

    // Keyboard navigation with ArrowRight moves to Public Lesson Review
    usersTab.focus()
    await user.keyboard('{ArrowRight}')
    expect(reviewTab).toHaveAttribute('aria-selected', 'true')
    expect(reviewTab).toHaveFocus()

    // Public Lesson Review shows pending lesson and approves via ConfirmDialog
    expect(
      await screen.findByText(/answering behavioral questions with the star method/i),
    ).toBeInTheDocument()
    expect(container.querySelectorAll('a button')).toHaveLength(0)

    await user.click(
      screen.getByRole('button', { name: /approve & publish/i }),
    )
    const approveDialog = await screen.findByRole('dialog')
    await user.click(
      within(approveDialog).getByRole('button', {
        name: /approve & publish|confirm/i,
      }),
    )

    expect(
      await screen.findByText(/no lessons awaiting review/i),
    ).toBeInTheDocument()

    // Switch to Jobs Monitor and inspect active + stalled jobs
    await user.click(jobsTab)
    expect(jobsTab).toHaveAttribute('aria-selected', 'true')

    const jobsTable = await screen.findByRole('table', {
      name: /background jobs monitor/i,
    })
    expect(within(jobsTable).getByText(/transcribing/i)).toBeInTheDocument()
    expect(within(jobsTable).getByText(/downloading/i)).toBeInTheDocument()
    expect(within(jobsTable).getByText(/^stalled$/i)).toBeInTheDocument()

    // Filter to Stalled only
    await user.click(screen.getByRole('button', { name: /stalled only/i }))
    const filteredJobsTable = await screen.findByRole('table', {
      name: /background jobs monitor/i,
    })
    expect(within(filteredJobsTable).getByText(/downloading/i)).toBeInTheDocument()
    expect(
      within(filteredJobsTable).queryByText(/transcribing/i),
    ).not.toBeInTheDocument()
    expect(container.querySelectorAll('a button')).toHaveLength(0)

    await user.click(auditTab)
    const auditTable = await screen.findByRole('table', {
      name: /admin audit log/i,
    })
    expect(within(auditTable).getByText('user.access_changed')).toBeInTheDocument()
    expect(within(auditTable).getByText('lesson.approved')).toBeInTheDocument()
  })

  it('jumps back to the last page that still has rows when the current page empties', async () => {
    const user = userEvent.setup()
    await authService.login(
      MOCK_ADMIN_CREDENTIALS.email,
      MOCK_ADMIN_CREDENTIALS.password,
    )
    let shrunk = false
    const listJobsSpy = vi
      .spyOn(adminService, 'listJobs')
      .mockImplementation(async (options) => {
        const page = options?.page ?? 1
        if (!shrunk) {
          const ids = page === 1 ? [...Array(10).keys()] : [10, 11, 12]
          return {
            items: ids.map((id) => makeAdminJob(`job-${id}`)),
            total: 13,
            limit: 10,
            offset: (page - 1) * 10,
          }
        }
        // Jobs finished meanwhile: only 3 remain, page 2 is now empty.
        return {
          items:
            page === 1 ? [0, 1, 2].map((id) => makeAdminJob(`job-${id}`)) : [],
          total: 3,
          limit: 10,
          offset: (page - 1) * 10,
        }
      })

    renderAtRoute('/admin')
    await user.click(screen.getByRole('tab', { name: /jobs monitor/i }))
    await screen.findByText(/page 1 of 2/i)
    await user.click(screen.getByRole('button', { name: /^next$/i }))
    await screen.findByText(/page 2 of 2/i)

    shrunk = true
    await user.click(screen.getByRole('button', { name: /refresh/i }))

    expect(await screen.findByText(/page 1 of 1 \(3 total\)/i)).toBeInTheDocument()
    expect(screen.queryByText(/no active jobs/i)).not.toBeInTheDocument()
    expect(listJobsSpy).toHaveBeenLastCalledWith(
      expect.objectContaining({ page: 1 }),
    )
  })

  it('allows approving a pending lesson that is being reprocessed', async () => {
    const user = userEvent.setup()
    await authService.login(
      MOCK_ADMIN_CREDENTIALS.email,
      MOCK_ADMIN_CREDENTIALS.password,
    )
    vi.spyOn(adminService, 'listPendingLessons').mockResolvedValue({
      items: [
        {
          id: 'reprocessing-lesson',
          title: 'Reprocessing Pending Lesson',
          sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
          language: 'en',
          level: LESSON_LEVELS.B1,
          visibility: LESSON_VISIBILITY.PENDING_REVIEW,
          status: LESSON_STATUS.PROCESSING,
          tags: [],
          durationSeconds: 60,
          sentenceCount: 4,
          ownerId: 'mock-user-demo',
        },
      ],
      total: 1,
      limit: 10,
      offset: 0,
    })

    renderAtRoute('/admin')
    await user.click(screen.getByRole('tab', { name: /public lesson review/i }))
    await screen.findByText(/reprocessing pending lesson/i)
    expect(
      screen.getByRole('button', { name: /approve & publish/i }),
    ).toBeEnabled()
  })

  it('paginates the Jobs Monitor and never lists finished jobs under All active', async () => {
    const user = userEvent.setup()
    await authService.login(
      MOCK_ADMIN_CREDENTIALS.email,
      MOCK_ADMIN_CREDENTIALS.password,
    )
    const listJobsSpy = vi.spyOn(adminService, 'listJobs')

    renderAtRoute('/admin')
    await user.click(screen.getByRole('tab', { name: /jobs monitor/i }))

    const jobsTable = await screen.findByRole('table', {
      name: /background jobs monitor/i,
    })
    expect(within(jobsTable).queryByText(/^done$/i)).not.toBeInTheDocument()
    expect(within(jobsTable).queryByText(/^cancelled$/i)).not.toBeInTheDocument()
    expect(screen.getByText(/page 1 of 1 \(\d+ total\)/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^next$/i })).toBeDisabled()
    expect(listJobsSpy).toHaveBeenLastCalledWith(
      expect.objectContaining({ page: 1, pageSize: 10, stalledOnly: false }),
    )
  })
})
