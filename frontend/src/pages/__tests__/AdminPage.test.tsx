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
  })

  it('blocks signed-in non-admin learner on /admin with 403 FORBIDDEN and makes zero adminService calls', async () => {
    await authService.login(
      MOCK_DEMO_CREDENTIALS.email,
      MOCK_DEMO_CREDENTIALS.password,
    )

    const listUsersSpy = vi.spyOn(adminService, 'listUsers')
    const listPendingSpy = vi.spyOn(adminService, 'listPendingLessons')
    const listJobsSpy = vi.spyOn(adminService, 'listJobs')

    const { container } = renderAtRoute('/admin')

    expect(screen.getByText(/403 forbidden/i)).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: /admin access restricted/i }),
    ).toBeInTheDocument()
    expect(container.querySelectorAll('a button')).toHaveLength(0)

    expect(listUsersSpy).not.toHaveBeenCalled()
    expect(listPendingSpy).not.toHaveBeenCalled()
    expect(listJobsSpy).not.toHaveBeenCalled()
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
