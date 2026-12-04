import { Link } from 'react-router-dom'
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Loader2,
  RotateCcw,
  X,
  XCircle,
} from 'lucide-react'
import { jobProgressSubject } from '@/patterns/observer'
import { ROUTES } from '@/routes/paths'
import { jobService } from '@/services/jobService'
import { useJobStore } from '@/store/jobStore'
import {
  isCancellingJobMessage,
  isJobRetryable,
  isTerminalJobStatus,
  JOB_STATUS,
  type JobStatus,
} from '@/types/job.types'
import { cn } from '@/utils/cn'

const TRACKER_LIST_ID = 'global-job-tracker-list'

const STATUS_LABELS: Record<JobStatus, string> = {
  [JOB_STATUS.PENDING]: 'Queued',
  [JOB_STATUS.DOWNLOADING]: 'Downloading',
  [JOB_STATUS.TRANSCRIBING]: 'Transcribing',
  [JOB_STATUS.SEGMENTING]: 'Segmenting',
  [JOB_STATUS.DONE]: 'Ready',
  [JOB_STATUS.FAILED]: 'Failed',
  [JOB_STATUS.CANCELLED]: 'Cancelled',
}

/**
 * Floating non-blocking progress widget driven by Observer Pattern (#13).
 * Mounted inside MainLayout's `JobTrackerSlot` so learners can browse or practice
 * while background media ingestion jobs continue updating in realtime.
 */
export function GlobalJobTracker() {
  const jobs = useJobStore((state) => state.jobs)
  const jobOrder = useJobStore((state) => state.jobOrder)
  const cancellingJobIds = useJobStore((state) => state.cancellingJobIds)
  const retryingJobIds = useJobStore((state) => state.retryingJobIds)
  const isCollapsed = useJobStore((state) => state.isCollapsed)
  const dismissJob = useJobStore((state) => state.dismissJob)
  const clearCompletedJobs = useJobStore((state) => state.clearCompletedJobs)
  const toggleCollapsed = useJobStore((state) => state.toggleCollapsed)

  const orderedJobs = jobOrder
    .map((id) => jobs[id])
    .filter((job) => job !== undefined)

  if (orderedJobs.length === 0) {
    return null
  }

  const activeCount = orderedJobs.filter(
    (job) => !isTerminalJobStatus(job.status),
  ).length
  const failedCount = orderedJobs.filter(
    (job) => job.status === JOB_STATUS.FAILED,
  ).length
  const cancelledCount = orderedJobs.filter(
    (job) => job.status === JOB_STATUS.CANCELLED,
  ).length
  const doneCount = orderedJobs.filter(
    (job) => job.status === JOB_STATUS.DONE,
  ).length
  const completedCount = orderedJobs.length - activeCount

  const handleDismiss = (jobId: string) => {
    dismissJob(jobId)
    jobProgressSubject.dismissTerminalJob(jobId)
  }

  const handleClearCompleted = () => {
    const terminalIds = orderedJobs
      .filter((job) => isTerminalJobStatus(job.status))
      .map((job) => job.jobId)
    clearCompletedJobs()
    terminalIds.forEach((id) => {
      jobProgressSubject.dismissTerminalJob(id)
    })
  }

  const headerStatusIcon =
    activeCount > 0 ? (
      <Loader2
        data-testid="tracker-header-active"
        className="h-3.5 w-3.5 shrink-0 animate-spin text-ginger-deep"
        aria-hidden="true"
      />
    ) : failedCount > 0 ? (
      <AlertCircle
        data-testid="tracker-header-error"
        className="h-3.5 w-3.5 shrink-0 text-rose-700"
        aria-hidden="true"
      />
    ) : cancelledCount === orderedJobs.length ? (
      <XCircle
        data-testid="tracker-header-cancelled"
        className="h-3.5 w-3.5 shrink-0 text-ink-muted"
        aria-hidden="true"
      />
    ) : (
      <CheckCircle2
        data-testid="tracker-header-done"
        className="h-3.5 w-3.5 shrink-0 text-emerald-700"
        aria-hidden="true"
      />
    )

  return (
    <aside
      aria-label="Background media jobs"
      className="pointer-events-auto w-80 max-w-[calc(100vw-2.5rem)] overflow-hidden rounded-xl border border-ink/25 bg-paper-soft/95 shadow-lg backdrop-blur-md"
    >
      <span className="sr-only" role="status" aria-live="polite">
        {activeCount > 0
          ? `${activeCount} media jobs processing`
          : `${doneCount} ready, ${failedCount} failed, ${cancelledCount} cancelled`}
      </span>

      <div className="flex items-center justify-between gap-2 border-b border-line bg-paper-warm/90 px-3.5 py-2.5">
        <button
          type="button"
          onClick={toggleCollapsed}
          aria-expanded={!isCollapsed}
          aria-controls={TRACKER_LIST_ID}
          className="flex min-w-0 flex-1 items-center justify-between gap-2 rounded text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ginger"
        >
          <span className="flex min-w-0 items-center gap-2">
            {headerStatusIcon}
            <span className="truncate font-mono text-[11px] font-bold uppercase tracking-[0.12em] text-ink">
              {activeCount > 0
                ? `Processing (${activeCount})`
                : `Media Jobs (${orderedJobs.length})`}
            </span>
          </span>
          {isCollapsed ? (
            <ChevronUp
              className="h-3.5 w-3.5 shrink-0 text-ink-muted"
              aria-hidden="true"
            />
          ) : (
            <ChevronDown
              className="h-3.5 w-3.5 shrink-0 text-ink-muted"
              aria-hidden="true"
            />
          )}
        </button>

        {completedCount > 0 && !isCollapsed ? (
          <button
            type="button"
            onClick={handleClearCompleted}
            className="shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-ink-muted transition-colors hover:bg-ink/5 hover:text-ink"
          >
            Clear done
          </button>
        ) : null}
      </div>

      {!isCollapsed ? (
        <ul
          id={TRACKER_LIST_ID}
          className="max-h-72 divide-y divide-line/80 overflow-y-auto"
        >
          {orderedJobs.map((job) => {
            const terminal = isTerminalJobStatus(job.status)
            const isDone = job.status === JOB_STATUS.DONE
            const isFailed = job.status === JOB_STATUS.FAILED
            const isCancelled = job.status === JOB_STATUS.CANCELLED
            const isCancelling =
              !terminal &&
              (Boolean(cancellingJobIds[job.jobId]) ||
                isCancellingJobMessage(job.message))
            const isRetrying = Boolean(retryingJobIds[job.jobId])

            return (
              <li key={job.jobId} className="space-y-2 px-3.5 py-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-xs font-semibold text-ink">
                      {job.title || job.jobId}
                    </p>
                    <p className="mt-0.5 truncate font-mono text-[10px] uppercase tracking-wider text-ink-muted">
                      {isCancelling ? 'Cancelling' : STATUS_LABELS[job.status]}
                      {!isCancelling && job.message ? ` — ${job.message}` : ''}
                    </p>
                  </div>

                  {terminal ? (
                    <button
                      type="button"
                      onClick={() => handleDismiss(job.jobId)}
                      aria-label={`Dismiss ${job.title || job.jobId}`}
                      className="rounded p-0.5 text-ink-muted transition-colors hover:bg-ink/5 hover:text-ink"
                    >
                      <X className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  ) : (
                    <button
                      type="button"
                      disabled={isCancelling}
                      onClick={() =>
                        void jobService.cancelJob(job.jobId).catch(() => {})
                      }
                      aria-label={`Cancel ${job.title || job.jobId}`}
                      className="rounded px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-rose-700 transition-colors hover:bg-rose-100/70 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {isCancelling ? 'Cancelling...' : 'Cancel'}
                    </button>
                  )}
                </div>

                <div className="flex items-center gap-2">
                  <div
                    role="progressbar"
                    aria-label={`${job.title || job.jobId} progress`}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={job.progress}
                    className="h-1.5 flex-1 overflow-hidden rounded-full bg-ink/10"
                  >
                    <div
                      className={cn(
                        'h-full rounded-full transition-all duration-300',
                        isDone && 'bg-emerald-600',
                        isFailed && 'bg-rose-600',
                        isCancelled && 'bg-ink-muted',
                        !terminal && 'bg-ginger-deep',
                      )}
                      style={{ width: `${job.progress}%` }}
                    />
                  </div>
                  <span className="w-8 text-right font-mono text-[10px] font-semibold text-ink-muted">
                    {job.progress}%
                  </span>
                </div>

                {isDone ? (
                  <div className="flex items-center justify-end">
                    <Link
                      to={
                        job.lessonId
                          ? ROUTES.practiceById(job.lessonId)
                          : ROUTES.LESSONS
                      }
                      className="inline-flex items-center gap-1 font-mono text-[11px] font-bold uppercase tracking-wider text-ginger-deep transition-colors hover:text-ink"
                    >
                      <span>{job.lessonId ? 'Practice Now' : 'Open Library'}</span>
                      <ArrowRight className="h-3 w-3" aria-hidden="true" />
                    </Link>
                  </div>
                ) : null}

                {isFailed ? (
                  <div className="space-y-1.5">
                    {job.error ? (
                      <p className="flex items-start gap-1.5 text-[11px] text-rose-700">
                        <AlertCircle
                          className="mt-0.5 h-3.5 w-3.5 shrink-0"
                          aria-hidden="true"
                        />
                        <span>{job.error}</span>
                      </p>
                    ) : null}
                    {isJobRetryable(job) ? (
                      <div className="flex items-center justify-end">
                        <button
                          type="button"
                          disabled={isRetrying}
                          onClick={() =>
                            void jobService.retryJob(job.jobId).catch(() => {})
                          }
                          aria-label={`Retry ${job.title || job.jobId}`}
                          className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase tracking-wider text-ginger-deep transition-colors hover:bg-ginger/10 hover:text-ink disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          <RotateCcw className="h-3 w-3" aria-hidden="true" />
                          <span>{isRetrying ? 'Retrying...' : 'Retry'}</span>
                        </button>
                      </div>
                    ) : null}
                  </div>
                ) : null}

                {isCancelled ? (
                  <p className="flex items-center gap-1.5 text-[11px] text-ink-muted">
                    <XCircle
                      className="h-3.5 w-3.5 shrink-0"
                      aria-hidden="true"
                    />
                    <span>Cancelled before completion.</span>
                  </p>
                ) : null}
              </li>
            )
          })}
        </ul>
      ) : null}
    </aside>
  )
}
