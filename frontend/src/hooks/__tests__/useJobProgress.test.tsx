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
    jobProgressSubject.reset()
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

    // While server reports message: "Cancelling", show Cancelling state and disable Cancel
    act(() => {
      useJobStore.getState().upsertJob({
        jobId: 'tracker-1',
        lessonId: 'lesson-01',
        title: 'BBC Science Podcast',
        status: JOB_STATUS.TRANSCRIBING,
        progress: 65,
        message: 'Cancelling',
        error: null,
        updatedAt: '2026-12-01T00:00:30.000Z',
      })
    })
    expect(screen.getByRole('button', { name: /cancel/i })).toBeDisabled()
    expect(screen.getByRole('button', { name: /cancel/i })).toHaveTextContent(
      /cancelling/i,
    )

    // FAILED + TRANSIENT renders Retry; PERMANENT, stream-error (errorKind: null), and CANCELLED hide Retry
    act(() => {
      useJobStore.getState().upsertJob({
        jobId: 'tracker-failed',
        lessonId: 'lesson-02',
        title: 'Failed Clip',
        status: JOB_STATUS.FAILED,
        progress: 30,
        message: 'Transcription failed.',
        error: 'Temporary queue outage',
        errorKind: 'TRANSIENT',
        updatedAt: '2026-12-01T00:00:40.000Z',
      })
      useJobStore.getState().upsertJob({
        jobId: 'tracker-permanent',
        lessonId: 'lesson-04',
        title: 'Corrupt Audio Clip',
        status: JOB_STATUS.FAILED,
        progress: 30,
        message: 'Transcription failed.',
        error: 'Corrupt audio file',
        errorKind: 'PERMANENT',
        updatedAt: '2026-12-01T00:00:42.000Z',
      })
      useJobStore.getState().upsertJob({
        jobId: 'tracker-stream-lost',
        lessonId: 'lesson-05',
        title: 'Stream Lost Clip',
        status: JOB_STATUS.FAILED,
        progress: 45,
        message: 'Job failed.',
        error: 'Lost connection to job progress stream.',
        errorKind: null,
        updatedAt: '2026-12-01T00:00:43.000Z',
      })
      useJobStore.getState().upsertJob({
        jobId: 'tracker-cancelled',
        lessonId: 'lesson-03',
        title: 'Cancelled Clip',
        status: JOB_STATUS.CANCELLED,
        progress: 30,
        message: 'Processing was cancelled',
        error: null,
        updatedAt: '2026-12-01T00:00:45.000Z',
      })
    })
    expect(
      screen.getByRole('button', { name: /retry failed clip/i }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /retry corrupt audio clip/i }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /retry stream lost clip/i }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /retry cancelled clip/i }),
    ).not.toBeInTheDocument()

    act(() => {
      useJobStore.getState().dismissJob('tracker-failed')
      useJobStore.getState().dismissJob('tracker-permanent')
      useJobStore.getState().dismissJob('tracker-stream-lost')
      useJobStore.getState().dismissJob('tracker-cancelled')
    })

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

  it('exposes role="progressbar" with ARIA values and a single collapse button with aria-expanded and aria-controls', async () => {
    const user = userEvent.setup()

    useJobStore.getState().upsertJob({
      jobId: 'a11y-job-1',
      lessonId: 'lesson-a11y',
      title: 'Accessible Lesson',
      status: JOB_STATUS.DOWNLOADING,
      progress: 42,
      message: 'Downloading audio...',
      error: null,
      updatedAt: '2026-12-01T00:00:00.000Z',
    })

    render(
      <MemoryRouter>
        <GlobalJobTracker />
      </MemoryRouter>,
    )

    const progressbar = screen.getByRole('progressbar', {
      name: /accessible lesson/i,
    })
    expect(progressbar).toHaveAttribute('aria-valuemin', '0')
    expect(progressbar).toHaveAttribute('aria-valuemax', '100')
    expect(progressbar).toHaveAttribute('aria-valuenow', '42')

    const expandButtons = screen
      .getAllByRole('button')
      .filter((btn) => btn.hasAttribute('aria-expanded'))
    expect(expandButtons).toHaveLength(1)
    const toggleBtn = expandButtons[0]!
    expect(toggleBtn).toHaveAttribute('aria-expanded', 'true')
    expect(toggleBtn).toHaveAttribute('aria-controls', 'global-job-tracker-list')
    expect(document.getElementById('global-job-tracker-list')).toBeInTheDocument()

    // No duplicate separate collapse/expand icon button
    expect(
      screen.queryByRole('button', { name: /collapse job tracker/i }),
    ).not.toBeInTheDocument()

    await user.click(toggleBtn)
    expect(toggleBtn).toHaveAttribute('aria-expanded', 'false')
    expect(
      document.getElementById('global-job-tracker-list'),
    ).not.toBeInTheDocument()
  })

  it('shows error header indicator when jobs failed and cleans up subject snapshots on Dismiss and Clear done', async () => {
    const user = userEvent.setup()
    const dismissSubjectSpy = vi.spyOn(jobProgressSubject, 'dismissTerminalJob')

    useJobStore.getState().upsertJob({
      jobId: 'failed-job-1',
      lessonId: 'lesson-fail-1',
      title: 'Broken Audio 1',
      status: JOB_STATUS.FAILED,
      progress: 55,
      message: 'Failed',
      error: 'Decode error',
      updatedAt: '2026-12-01T00:00:00.000Z',
    })
    useJobStore.getState().upsertJob({
      jobId: 'failed-job-2',
      lessonId: 'lesson-fail-2',
      title: 'Broken Audio 2',
      status: JOB_STATUS.FAILED,
      progress: 30,
      message: 'Failed',
      error: 'Timeout',
      updatedAt: '2026-12-01T00:01:00.000Z',
    })

    render(
      <MemoryRouter>
        <GlobalJobTracker />
      </MemoryRouter>,
    )

    expect(screen.getByTestId('tracker-header-error')).toBeInTheDocument()
    expect(screen.queryByTestId('tracker-header-done')).not.toBeInTheDocument()

    await user.click(
      screen.getByRole('button', { name: /dismiss broken audio 1/i }),
    )
    expect(dismissSubjectSpy).toHaveBeenCalledWith('failed-job-1')

    await user.click(screen.getByRole('button', { name: /clear done/i }))
    expect(dismissSubjectSpy).toHaveBeenCalledWith('failed-job-2')
  })
})
