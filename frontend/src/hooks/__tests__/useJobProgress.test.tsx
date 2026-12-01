import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { API_MODES } from '@/config/env'
import { GlobalJobTracker } from '@/components/job/GlobalJobTracker'
import { jobProgressSubject } from '@/patterns/observer'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useJobStore } from '@/store/jobStore'
import { useToastStore } from '@/store/toastStore'
import { JOB_STATUS } from '@/types/job.types'
import { useJobProgress } from '../useJobProgress'

function HookProbe({ jobId }: { jobId: string | null }) {
  const { event, isActive, isDone, isFailed } = useJobProgress(jobId)
  return (
    <div>
      <span data-testid="status">{event?.status ?? 'NONE'}</span>
      <span data-testid="progress">{event?.progress ?? -1}</span>
      <span data-testid="active">{String(isActive)}</span>
      <span data-testid="done">{String(isDone)}</span>
      <span data-testid="failed">{String(isFailed)}</span>
    </div>
  )
}

describe('useJobProgress', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    useAppConfigStore.setState({ apiMode: API_MODES.MOCK })
    useJobStore.getState().resetJobs()
    useToastStore.getState().clearToasts()
  })

  afterEach(() => {
    Object.keys(useJobStore.getState().jobs).forEach((id) => {
      jobProgressSubject.stopTracking(id)
    })
    useJobStore.getState().resetJobs()
    useToastStore.getState().clearToasts()
    vi.restoreAllMocks()
    vi.useRealTimers()
  })

  it('subscribes to jobProgressSubject, tracks realtime progress, and unsubscribes on unmount', () => {
    const unsubscribeSpy = vi.spyOn(jobProgressSubject, 'unsubscribe')

    jobProgressSubject.startTracking('hook-job-1', { title: 'Hook Test Lesson' })

    const { unmount } = render(<HookProbe jobId="hook-job-1" />)

    expect(screen.getByTestId('status')).toHaveTextContent(JOB_STATUS.PENDING)
    expect(screen.getByTestId('active')).toHaveTextContent('true')

    act(() => {
      vi.advanceTimersByTime(5000)
    })

    expect(screen.getByTestId('status')).toHaveTextContent(JOB_STATUS.DONE)
    expect(screen.getByTestId('progress')).toHaveTextContent('100')
    expect(screen.getByTestId('done')).toHaveTextContent('true')
    expect(screen.getByTestId('active')).toHaveTextContent('false')

    unmount()
    expect(unsubscribeSpy).toHaveBeenCalledWith('hook-job-1', expect.any(Object))
  })
})

describe('GlobalJobTracker', () => {
  beforeEach(() => {
    useJobStore.getState().resetJobs()
  })

  afterEach(() => {
    useJobStore.getState().resetJobs()
  })

  it('renders nothing when there are no tracked jobs', () => {
    const { container } = render(
      <MemoryRouter>
        <GlobalJobTracker />
      </MemoryRouter>,
    )

    expect(container).toBeEmptyDOMElement()
  })

  it('renders active job progress and Practice Now link when DONE, and supports Dismiss', async () => {
    const user = userEvent.setup()

    useJobStore.getState().upsertJob({
      jobId: 'tracker-1',
      lessonId: 'lesson-01',
      title: 'BBC Science Podcast',
      status: JOB_STATUS.TRANSCRIBING,
      progress: 65,
      message: 'Transcribing speech...',
      error: null,
      updatedAt: '2026-12-01T00:00:00.000Z',
    })

    render(
      <MemoryRouter>
        <GlobalJobTracker />
      </MemoryRouter>,
    )

    expect(screen.getByText('BBC Science Podcast')).toBeInTheDocument()
    expect(screen.getByText('65%')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /cancel/i })).toBeInTheDocument()

    act(() => {
      useJobStore.getState().upsertJob({
        jobId: 'tracker-1',
        title: 'BBC Science Podcast',
        status: JOB_STATUS.DONE,
        progress: 100,
        message: 'Ready!',
        lessonId: 'lesson-01',
        error: null,
        updatedAt: '2026-12-01T00:01:00.000Z',
      })
    })

    const practiceLink = screen.getByRole('link', { name: /practice now/i })
    expect(practiceLink).toHaveAttribute('href', '/practice/lesson-01')

    await user.click(screen.getByRole('button', { name: /dismiss/i }))
    expect(screen.queryByText('BBC Science Podcast')).not.toBeInTheDocument()
  })
})
