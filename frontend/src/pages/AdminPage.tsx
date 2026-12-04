import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
} from 'react'
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ClipboardList,
  ExternalLink,
  Lock,
  RefreshCw,
  Shield,
  Unlock,
  Users,
} from 'lucide-react'
import { Badge, type BadgeProps } from '@/components/common/Badge'
import { Button } from '@/components/common/Button'
import { ButtonLink } from '@/components/common/ButtonLink'
import { Card } from '@/components/common/Card'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { EmptyState } from '@/components/common/EmptyState'
import { LoadingState } from '@/components/common/LoadingState'
import { ApiError } from '@/patterns/proxy'
import { ROUTES } from '@/routes/paths'
import { adminService } from '@/services'
import { useAuthStore } from '@/store/authStore'
import { TOAST_VARIANTS, useToastStore } from '@/store/toastStore'
import {
  isTerminalJobStatus,
  JOB_STATUS,
  LESSON_STATUS,
  USER_ROLES,
  type AdminJobsPage,
  type AdminAuditLogEntry,
  type AdminAuditLogsPage,
  type AdminLessonsPage,
  type AdminUsersPage,
  type JobStatus,
  type LessonSummary,
  type User,
} from '@/types'
import { cn } from '@/utils/cn'

type AdminTabId = 'users' | 'review' | 'jobs' | 'audit'

const ADMIN_TABS = [
  { id: 'users', label: 'Users', Icon: Users },
  { id: 'review', label: 'Public Lesson Review', Icon: CheckCircle2 },
  { id: 'jobs', label: 'Jobs Monitor', Icon: Activity },
  { id: 'audit', label: 'Audit Log', Icon: ClipboardList },
] as const

const PAGE_SIZE = 10

/**
 * Last page that still has rows. Rows can disappear between loads (jobs
 * finish, other admins approve lessons), leaving `page` past the end.
 */
function getLastPage(result: { total: number; limit: number }): number {
  return Math.max(1, Math.ceil(result.total / Math.max(1, result.limit)))
}

function resolveAdminErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    switch (error.code) {
      case 'FORBIDDEN':
        return 'Administrator permissions are required to perform this action.'
      case 'INVALID_TOKEN':
      case 'SESSION_EXPIRED':
        return 'Your session is no longer valid. Please sign in again.'
      case 'INVALID_LESSON':
      case 'DOMAIN_ERROR':
        return 'This operation violates a domain rule for the selected item.'
      case 'USER_NOT_FOUND':
        return 'The selected user account could not be found.'
      case 'LESSON_NOT_FOUND':
        return 'The selected lesson could not be found.'
      default:
        return fallback
    }
  }
  return fallback
}

function getJobStatusTone(status: JobStatus): BadgeProps['tone'] {
  if (status === JOB_STATUS.DONE) {
    return 'moss'
  }
  if (status === JOB_STATUS.FAILED) {
    return 'brick'
  }
  if (status === JOB_STATUS.CANCELLED) {
    return 'neutral'
  }
  if (isTerminalJobStatus(status)) {
    return 'neutral'
  }
  return 'ginger'
}

function formatTimestamp(isoString: string): string {
  const parsed = new Date(isoString)
  if (Number.isNaN(parsed.getTime())) {
    return isoString
  }
  return parsed.toISOString().replace('T', ' ').slice(0, 16) + ' UTC'
}

interface PendingUserAction {
  target: User
  kind: 'toggleActive' | 'toggleRole'
}

function UsersTabPanel() {
  const currentUserId = useAuthStore((state) => state.user?.id ?? null)
  const pushToast = useToastStore((state) => state.pushToast)

  const [page, setPage] = useState(1)
  const [usersPage, setUsersPage] = useState<AdminUsersPage | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [refreshTick, setRefreshTick] = useState(0)
  const forceRefreshRef = useRef(false)
  const [pendingAction, setPendingAction] = useState<PendingUserAction | null>(
    null,
  )
  const [isMutating, setIsMutating] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    let active = true
    const shouldForceRefresh = forceRefreshRef.current
    forceRefreshRef.current = false

    adminService
      .listUsers({
        page,
        pageSize: PAGE_SIZE,
        signal: controller.signal,
        forceRefresh: shouldForceRefresh,
      })
      .then((result) => {
        if (!active) return
        const lastPage = getLastPage(result)
        if (page > lastPage) {
          // Stay in the loading state; the effect re-runs for the last page.
          setPage(lastPage)
          return
        }
        setUsersPage(result)
        setErrorMessage(null)
        setIsLoading(false)
      })
      .catch((error: unknown) => {
        if (!active || (error instanceof ApiError && error.isAborted)) {
          return
        }
        setErrorMessage(
          resolveAdminErrorMessage(error, 'Could not load registered users.'),
        )
        setIsLoading(false)
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [page, refreshTick])

  const triggerRefresh = () => {
    forceRefreshRef.current = true
    setIsLoading(true)
    setErrorMessage(null)
    setRefreshTick((n) => n + 1)
  }

  const handlePageChange = (nextPage: number) => {
    setIsLoading(true)
    setErrorMessage(null)
    setPage(nextPage)
  }

  const handleConfirmUserAction = async () => {
    if (!pendingAction || isMutating) {
      return
    }
    const { target, kind } = pendingAction
    setPendingAction(null)
    setIsMutating(true)

    try {
      const nextPayload =
        kind === 'toggleActive'
          ? { isActive: !target.isActive }
          : {
              role:
                target.role === USER_ROLES.ADMIN
                  ? USER_ROLES.USER
                  : USER_ROLES.ADMIN,
            }

      const updated = await adminService.updateUser(target.id, nextPayload)
      setUsersPage((prev) =>
        prev
          ? {
              ...prev,
              items: prev.items.map((item) =>
                item.id === updated.id ? updated : item,
              ),
            }
          : prev,
      )
      pushToast({
        title:
          kind === 'toggleActive'
            ? updated.isActive
              ? 'Account unlocked'
              : 'Account locked'
            : updated.role === USER_ROLES.ADMIN
              ? 'Promoted to admin'
              : 'Demoted to learner',
        description: `${updated.email} has been updated.`,
        variant: TOAST_VARIANTS.SUCCESS,
      })
    } catch (error: unknown) {
      pushToast({
        title: 'User update failed',
        description: resolveAdminErrorMessage(
          error,
          'Could not update this account right now.',
        ),
        variant: TOAST_VARIANTS.ERROR,
      })
    } finally {
      setIsMutating(false)
    }
  }

  const totalPages = usersPage
    ? Math.max(1, Math.ceil(usersPage.total / usersPage.limit))
    : 1

  const dialogCopy = pendingAction
    ? pendingAction.kind === 'toggleActive'
      ? pendingAction.target.isActive
        ? {
            title: 'Lock user account?',
            description: `Locking ${pendingAction.target.email} will block future sign-ins until an administrator unlocks the account.`,
            confirmLabel: 'Lock account',
          }
        : {
            title: 'Unlock user account?',
            description: `Restoring access will allow ${pendingAction.target.email} to sign in again.`,
            confirmLabel: 'Unlock account',
          }
      : pendingAction.target.role === USER_ROLES.ADMIN
        ? {
            title: 'Demote administrator?',
            description: `Remove administrator privileges from ${pendingAction.target.email}?`,
            confirmLabel: 'Demote',
          }
        : {
            title: 'Promote to administrator?',
            description: `Grant full Admin Console access to ${pendingAction.target.email}?`,
            confirmLabel: 'Promote',
          }
    : null

  return (
    <Card
      title="Registered Users"
      description="Lock or unlock accounts and manage administrator roles."
      actions={
        <Button
          variant="outline"
          size="sm"
          onClick={triggerRefresh}
          disabled={isLoading || isMutating}
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Refresh</span>
        </Button>
      }
    >
      {isLoading ? (
        <LoadingState label="Loading registered users..." />
      ) : errorMessage ? (
        <EmptyState
          icon={<AlertTriangle className="h-5 w-5" aria-hidden="true" />}
          title="Could not load users"
          description={errorMessage}
          action={
            <Button variant="primary" size="sm" onClick={triggerRefresh}>
              Retry
            </Button>
          }
        />
      ) : !usersPage || usersPage.items.length === 0 ? (
        <EmptyState
          title="No users found"
          description="Registered accounts will appear here once learners sign up."
        />
      ) : (
        <div className="space-y-4">
          <div className="overflow-x-auto">
            <table
              aria-label="Registered users"
              className="w-full border-collapse text-left text-sm"
            >
              <thead>
                <tr className="border-b border-line font-mono text-[11px] uppercase tracking-wider text-ink-muted">
                  <th className="py-2.5 pr-4">Account</th>
                  <th className="px-3 py-2.5">Role</th>
                  <th className="px-3 py-2.5">Status</th>
                  <th className="py-2.5 pl-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line/60">
                {usersPage.items.map((account) => {
                  const isSelf = account.id === currentUserId
                  return (
                    <tr key={account.id} className="align-middle">
                      <td className="py-3 pr-4">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-medium text-ink">
                            {account.fullName || 'Unnamed learner'}
                          </span>
                          {isSelf ? <Badge tone="ink">You</Badge> : null}
                        </div>
                        <p className="font-mono text-xs text-ink-muted">
                          {account.email}
                        </p>
                      </td>
                      <td className="px-3 py-3">
                        <Badge
                          tone={
                            account.role === USER_ROLES.ADMIN
                              ? 'ginger'
                              : 'neutral'
                          }
                        >
                          {account.role}
                        </Badge>
                      </td>
                      <td className="px-3 py-3">
                        <Badge tone={account.isActive ? 'moss' : 'brick'}>
                          {account.isActive ? 'Active' : 'Locked'}
                        </Badge>
                      </td>
                      <td className="py-3 pl-3">
                        <div className="flex flex-wrap items-center justify-end gap-2">
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={isSelf || isMutating}
                            onClick={() =>
                              setPendingAction({
                                target: account,
                                kind: 'toggleActive',
                              })
                            }
                          >
                            {account.isActive ? (
                              <>
                                <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                                <span>Lock</span>
                              </>
                            ) : (
                              <>
                                <Unlock
                                  className="h-3.5 w-3.5"
                                  aria-hidden="true"
                                />
                                <span>Unlock</span>
                              </>
                            )}
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={isSelf || isMutating}
                            onClick={() =>
                              setPendingAction({
                                target: account,
                                kind: 'toggleRole',
                              })
                            }
                          >
                            <Shield className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>
                              {account.role === USER_ROLES.ADMIN
                                ? 'Demote'
                                : 'Promote'}
                            </span>
                          </Button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3 font-mono text-xs text-ink-muted">
            <span>
              Page {page} of {totalPages} ({usersPage.total} total)
            </span>
            <div className="flex items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={page <= 1 || isLoading}
                onClick={() => handlePageChange(Math.max(1, page - 1))}
              >
                Previous
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={page >= totalPages || isLoading}
                onClick={() => handlePageChange(Math.min(totalPages, page + 1))}
              >
                Next
              </Button>
            </div>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={Boolean(pendingAction && dialogCopy)}
        title={dialogCopy?.title ?? ''}
        description={dialogCopy?.description ?? ''}
        confirmLabel={dialogCopy?.confirmLabel ?? 'Confirm'}
        onConfirm={() => {
          void handleConfirmUserAction()
        }}
        onCancel={() => setPendingAction(null)}
      />
    </Card>
  )
}

function ReviewTabPanel() {
  const pushToast = useToastStore((state) => state.pushToast)

  const [page, setPage] = useState(1)
  const [lessonsPage, setLessonsPage] = useState<AdminLessonsPage | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [refreshTick, setRefreshTick] = useState(0)
  const forceRefreshRef = useRef(false)
  const [pendingApproval, setPendingApproval] = useState<LessonSummary | null>(
    null,
  )
  const [isApproving, setIsApproving] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    let active = true
    const shouldForceRefresh = forceRefreshRef.current
    forceRefreshRef.current = false

    adminService
      .listPendingLessons({
        page,
        pageSize: PAGE_SIZE,
        signal: controller.signal,
        forceRefresh: shouldForceRefresh,
      })
      .then((result) => {
        if (!active) return
        const lastPage = getLastPage(result)
        if (page > lastPage) {
          // Stay in the loading state; the effect re-runs for the last page.
          setPage(lastPage)
          return
        }
        setLessonsPage(result)
        setErrorMessage(null)
        setIsLoading(false)
      })
      .catch((error: unknown) => {
        if (!active || (error instanceof ApiError && error.isAborted)) {
          return
        }
        setErrorMessage(
          resolveAdminErrorMessage(
            error,
            'Could not load pending public lessons.',
          ),
        )
        setIsLoading(false)
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [page, refreshTick])

  const triggerRefresh = () => {
    forceRefreshRef.current = true
    setIsLoading(true)
    setErrorMessage(null)
    setRefreshTick((n) => n + 1)
  }

  const handlePageChange = (nextPage: number) => {
    setIsLoading(true)
    setErrorMessage(null)
    setPage(nextPage)
  }

  const handleConfirmApprove = async () => {
    if (!pendingApproval || isApproving) {
      return
    }
    const target = pendingApproval
    setPendingApproval(null)
    setIsApproving(true)

    try {
      await adminService.approveLesson(target.id)
      pushToast({
        title: 'Lesson published',
        description: `"${target.title}" is now visible in the public catalog.`,
        variant: TOAST_VARIANTS.SUCCESS,
      })
      if (page > 1 && lessonsPage && lessonsPage.items.length <= 1) {
        forceRefreshRef.current = true
        handlePageChange(page - 1)
      } else {
        triggerRefresh()
      }
    } catch (error: unknown) {
      pushToast({
        title: 'Approval failed',
        description: resolveAdminErrorMessage(
          error,
          'Could not approve this lesson right now.',
        ),
        variant: TOAST_VARIANTS.ERROR,
      })
    } finally {
      setIsApproving(false)
    }
  }

  const totalPages = lessonsPage
    ? Math.max(1, Math.ceil(lessonsPage.total / lessonsPage.limit))
    : 1

  return (
    <Card
      title="Public Lesson Review"
      description="Inspect learner-submitted lessons before publishing them to the shared catalog."
      actions={
        <Button
          variant="outline"
          size="sm"
          onClick={triggerRefresh}
          disabled={isLoading || isApproving}
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Refresh</span>
        </Button>
      }
    >
      {isLoading ? (
        <LoadingState label="Loading pending review queue..." />
      ) : errorMessage ? (
        <EmptyState
          icon={<AlertTriangle className="h-5 w-5" aria-hidden="true" />}
          title="Could not load review queue"
          description={errorMessage}
          action={
            <Button variant="primary" size="sm" onClick={triggerRefresh}>
              Retry
            </Button>
          }
        />
      ) : !lessonsPage || lessonsPage.items.length === 0 ? (
        <EmptyState
          title="No lessons awaiting review"
          description="Submitted lessons with pending_review visibility will appear here for approval."
        />
      ) : (
        <div className="space-y-4">
          <ul className="divide-y divide-line/70">
            {lessonsPage.items.map((lesson) => (
              <li
                key={lesson.id}
                className="flex flex-wrap items-center justify-between gap-4 py-3.5 first:pt-0 last:pb-0"
              >
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="font-display text-lg font-bold tracking-wide text-ink">
                      {lesson.title}
                    </h3>
                    {lesson.level ? (
                      <Badge tone="ginger">{lesson.level}</Badge>
                    ) : null}
                    <Badge
                      tone={
                        lesson.status === LESSON_STATUS.READY
                          ? 'moss'
                          : 'ochre'
                      }
                    >
                      {lesson.status}
                    </Badge>
                  </div>
                  <p className="font-mono text-xs text-ink-muted">
                    {lesson.language.toUpperCase()} • {lesson.sentenceCount}{' '}
                    sentences • ID: {lesson.id}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <ButtonLink
                    to={ROUTES.practiceById(lesson.id)}
                    variant="outline"
                    size="sm"
                  >
                    <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Preview</span>
                  </ButtonLink>
                  <Button
                    variant="primary"
                    size="sm"
                    // Backend `Lesson.approve()` only needs pending_review.
                    disabled={isApproving}
                    onClick={() => setPendingApproval(lesson)}
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Approve &amp; Publish</span>
                  </Button>
                </div>
              </li>
            ))}
          </ul>

          {totalPages > 1 ? (
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3 font-mono text-xs text-ink-muted">
              <span>
                Page {page} of {totalPages} ({lessonsPage.total} total)
              </span>
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={page <= 1 || isLoading}
                  onClick={() => handlePageChange(Math.max(1, page - 1))}
                >
                  Previous
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={page >= totalPages || isLoading}
                  onClick={() =>
                    handlePageChange(Math.min(totalPages, page + 1))
                  }
                >
                  Next
                </Button>
              </div>
            </div>
          ) : null}
        </div>
      )}

      <ConfirmDialog
        open={Boolean(pendingApproval)}
        title="Approve & publish lesson?"
        description={
          pendingApproval
            ? `Publish "${pendingApproval.title}" so all learners can browse and practice it in the public catalog?`
            : ''
        }
        confirmLabel="Approve & Publish"
        onConfirm={() => {
          void handleConfirmApprove()
        }}
        onCancel={() => setPendingApproval(null)}
      />
    </Card>
  )
}

function JobsTabPanel() {
  const [stalledOnly, setStalledOnly] = useState(false)
  const [page, setPage] = useState(1)
  const [jobsPage, setJobsPage] = useState<AdminJobsPage | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [refreshTick, setRefreshTick] = useState(0)
  const forceRefreshRef = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    let active = true
    const shouldForceRefresh = forceRefreshRef.current
    forceRefreshRef.current = false

    adminService
      .listJobs({
        stalledOnly,
        page,
        pageSize: PAGE_SIZE,
        signal: controller.signal,
        forceRefresh: shouldForceRefresh,
      })
      .then((result) => {
        if (!active) return
        const lastPage = getLastPage(result)
        if (page > lastPage) {
          // Stay in the loading state; the effect re-runs for the last page.
          setPage(lastPage)
          return
        }
        setJobsPage(result)
        setErrorMessage(null)
        setIsLoading(false)
      })
      .catch((error: unknown) => {
        if (!active || (error instanceof ApiError && error.isAborted)) {
          return
        }
        setErrorMessage(
          resolveAdminErrorMessage(error, 'Could not load background jobs.'),
        )
        setIsLoading(false)
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [stalledOnly, page, refreshTick])

  const triggerRefresh = () => {
    forceRefreshRef.current = true
    setIsLoading(true)
    setErrorMessage(null)
    setRefreshTick((n) => n + 1)
  }

  const handleToggleStalledOnly = (nextValue: boolean) => {
    if (nextValue === stalledOnly) {
      return
    }
    setIsLoading(true)
    setErrorMessage(null)
    setStalledOnly(nextValue)
    setPage(1)
  }

  const handlePageChange = (nextPage: number) => {
    setIsLoading(true)
    setErrorMessage(null)
    setPage(nextPage)
  }

  const jobs = jobsPage?.items ?? []
  const totalPages = jobsPage
    ? Math.max(1, Math.ceil(jobsPage.total / jobsPage.limit))
    : 1

  return (
    <Card
      title="Jobs Monitor"
      description="Track active transcription jobs and spot stalled workers."
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-full border border-ink/20 bg-paper p-0.5">
            <button
              type="button"
              aria-pressed={!stalledOnly}
              onClick={() => handleToggleStalledOnly(false)}
              className={cn(
                'rounded-full px-3 py-1 font-mono text-[11px] font-bold uppercase tracking-wider transition-colors',
                !stalledOnly
                  ? 'bg-ink text-paper-soft'
                  : 'text-ink-muted hover:text-ink',
              )}
            >
              All active
            </button>
            <button
              type="button"
              aria-pressed={stalledOnly}
              onClick={() => handleToggleStalledOnly(true)}
              className={cn(
                'rounded-full px-3 py-1 font-mono text-[11px] font-bold uppercase tracking-wider transition-colors',
                stalledOnly
                  ? 'bg-brick text-paper-soft'
                  : 'text-ink-muted hover:text-ink',
              )}
            >
              Stalled only
            </button>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={triggerRefresh}
            disabled={isLoading}
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Refresh</span>
          </Button>
        </div>
      }
    >
      {isLoading ? (
        <LoadingState label="Loading background job monitor..." />
      ) : errorMessage ? (
        <EmptyState
          icon={<AlertTriangle className="h-5 w-5" aria-hidden="true" />}
          title="Could not load jobs"
          description={errorMessage}
          action={
            <Button variant="primary" size="sm" onClick={triggerRefresh}>
              Retry
            </Button>
          }
        />
      ) : jobs.length === 0 ? (
        <EmptyState
          title={stalledOnly ? 'No stalled jobs' : 'No active jobs'}
          description={
            stalledOnly
              ? 'All monitored transcription jobs have reported recent heartbeats.'
              : 'Active and stalled background media jobs will appear here.'
          }
        />
      ) : (
        <div className="overflow-x-auto">
          <table
            aria-label="Background jobs monitor"
            className="w-full border-collapse text-left text-sm"
          >
            <thead>
              <tr className="border-b border-line font-mono text-[11px] uppercase tracking-wider text-ink-muted">
                <th className="py-2.5 pr-4">Job ID</th>
                <th className="px-3 py-2.5">Lesson</th>
                <th className="px-3 py-2.5">Status</th>
                <th className="px-3 py-2.5">Attempts</th>
                <th className="py-2.5 pl-3 text-right">Updated</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line/60">
              {jobs.map((job) => (
                <tr key={job.jobId} className="align-middle">
                  <td className="py-3 pr-4 font-mono text-xs text-ink">
                    {job.jobId}
                  </td>
                  <td className="px-3 py-3">
                    <p className="font-medium text-ink">
                      {job.lessonTitle || job.lessonId}
                    </p>
                    <p className="font-mono text-xs text-ink-muted">
                      {job.lessonId}
                      {job.ownerEmail ? ` • ${job.ownerEmail}` : ''}
                    </p>
                  </td>
                  <td className="px-3 py-3">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge tone={getJobStatusTone(job.status)}>
                        {job.status}
                      </Badge>
                      {job.isStalled ? (
                        <Badge tone="brick">Stalled</Badge>
                      ) : null}
                    </div>
                  </td>
                  <td className="px-3 py-3 font-mono text-xs text-ink">
                    {job.attempt} / {job.maxAttempts}
                  </td>
                  <td className="py-3 pl-3 text-right font-mono text-xs text-ink-muted">
                    <span>{formatTimestamp(job.updatedAt)}</span>
                    {job.error ? (
                      <p className="mt-0.5 text-brick">{job.error}</p>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3 font-mono text-xs text-ink-muted">
            <span>
              Page {page} of {totalPages} ({jobsPage?.total ?? 0} total)
            </span>
            <div className="flex items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={page <= 1 || isLoading}
                onClick={() => handlePageChange(Math.max(1, page - 1))}
              >
                Previous
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={page >= totalPages || isLoading}
                onClick={() => handlePageChange(Math.min(totalPages, page + 1))}
              >
                Next
              </Button>
            </div>
          </div>
        </div>
      )}
    </Card>
  )
}

function AuditLogTabPanel() {
  const [page, setPage] = useState(1)
  const [auditPage, setAuditPage] = useState<AdminAuditLogsPage | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [refreshTick, setRefreshTick] = useState(0)
  const forceRefreshRef = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    let active = true
    const shouldForceRefresh = forceRefreshRef.current
    forceRefreshRef.current = false

    adminService
      .listAuditLogs({
        page,
        pageSize: PAGE_SIZE,
        signal: controller.signal,
        forceRefresh: shouldForceRefresh,
      })
      .then((result) => {
        if (!active) return
        const lastPage = getLastPage(result)
        if (page > lastPage) {
          setPage(lastPage)
          return
        }
        setAuditPage(result)
        setErrorMessage(null)
        setIsLoading(false)
      })
      .catch((error: unknown) => {
        if (!active || (error instanceof ApiError && error.isAborted)) {
          return
        }
        setErrorMessage(
          resolveAdminErrorMessage(error, 'Could not load the audit log.'),
        )
        setIsLoading(false)
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [page, refreshTick])

  const triggerRefresh = () => {
    forceRefreshRef.current = true
    setIsLoading(true)
    setErrorMessage(null)
    setRefreshTick((n) => n + 1)
  }

  const handlePageChange = (nextPage: number) => {
    setIsLoading(true)
    setErrorMessage(null)
    setPage(nextPage)
  }

  const entries = auditPage?.items ?? []
  const totalPages = auditPage
    ? Math.max(1, Math.ceil(auditPage.total / auditPage.limit))
    : 1

  return (
    <Card
      title="Audit Log"
      description="Review administrative and account actions recorded by the backend."
      actions={
        <Button
          variant="outline"
          size="sm"
          onClick={triggerRefresh}
          disabled={isLoading}
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Refresh</span>
        </Button>
      }
    >
      {isLoading ? (
        <LoadingState label="Loading audit log..." />
      ) : errorMessage ? (
        <EmptyState
          icon={<AlertTriangle className="h-5 w-5" aria-hidden="true" />}
          title="Could not load audit log"
          description={errorMessage}
          action={
            <Button variant="primary" size="sm" onClick={triggerRefresh}>
              Retry
            </Button>
          }
        />
      ) : entries.length === 0 ? (
        <EmptyState
          title="No audit events"
          description="Recorded account and lesson actions will appear here."
        />
      ) : (
        <div className="space-y-4">
          <div className="overflow-x-auto">
            <table
              aria-label="Admin audit log"
              className="w-full border-collapse text-left text-sm"
            >
              <thead>
                <tr className="border-b border-line font-mono text-[11px] uppercase tracking-wider text-ink-muted">
                  <th className="py-2.5 pr-4">Action</th>
                  <th className="px-3 py-2.5">Actor</th>
                  <th className="px-3 py-2.5">Target</th>
                  <th className="px-3 py-2.5">Occurred</th>
                  <th className="px-3 py-2.5">Request ID</th>
                  <th className="py-2.5 pl-3">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line/60">
                {entries.map((entry: AdminAuditLogEntry) => (
                  <tr key={entry.id} className="align-top">
                    <td className="py-3 pr-4">
                      <Badge tone="neutral">{entry.action}</Badge>
                    </td>
                    <td className="px-3 py-3">
                      {entry.actorEmail || entry.actorId || 'Unknown'}
                    </td>
                    <td className="px-3 py-3">
                      <p className="font-medium text-ink">
                        {entry.targetLabel || entry.targetType}
                      </p>
                      <p className="font-mono text-xs text-ink-muted">
                        {entry.targetType}
                        {entry.targetId ? ` • ${entry.targetId}` : ''}
                      </p>
                    </td>
                    <td className="whitespace-nowrap px-3 py-3 font-mono text-xs text-ink-muted">
                      {formatTimestamp(entry.occurredAt)}
                    </td>
                    <td className="px-3 py-3 font-mono text-xs text-ink-muted">
                      {entry.requestId || '-'}
                    </td>
                    <td className="py-3 pl-3">
                      <details>
                        <summary className="cursor-pointer text-ink-muted hover:text-ink">
                          View
                        </summary>
                        <pre className="mt-2 max-w-xs whitespace-pre-wrap break-words font-mono text-xs text-ink-muted">
                          {JSON.stringify(entry.details, null, 2)}
                        </pre>
                      </details>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3 font-mono text-xs text-ink-muted">
            <span>
              Page {page} of {totalPages} ({auditPage?.total ?? 0} total)
            </span>
            <div className="flex items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={page <= 1 || isLoading}
                onClick={() => handlePageChange(Math.max(1, page - 1))}
              >
                Previous
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={page >= totalPages || isLoading}
                onClick={() => handlePageChange(Math.min(totalPages, page + 1))}
              >
                Next
              </Button>
            </div>
          </div>
        </div>
      )}
    </Card>
  )
}

export function AdminPage() {
  const [activeTab, setActiveTab] = useState<AdminTabId>('users')
  const tabRefs = useRef<Record<AdminTabId, HTMLButtonElement | null>>({
    users: null,
    review: null,
    jobs: null,
    audit: null,
  })

  const handleTabKeyDown = (
    event: KeyboardEvent<HTMLButtonElement>,
    currentIndex: number,
  ) => {
    let nextIndex: number | null = null
    if (event.key === 'ArrowRight') {
      nextIndex = (currentIndex + 1) % ADMIN_TABS.length
    } else if (event.key === 'ArrowLeft') {
      nextIndex = (currentIndex - 1 + ADMIN_TABS.length) % ADMIN_TABS.length
    } else if (event.key === 'Home') {
      nextIndex = 0
    } else if (event.key === 'End') {
      nextIndex = ADMIN_TABS.length - 1
    }

    if (nextIndex !== null) {
      event.preventDefault()
      const nextTab = ADMIN_TABS[nextIndex]!
      setActiveTab(nextTab.id)
      tabRefs.current[nextTab.id]?.focus()
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex shrink-0 flex-wrap items-end justify-between gap-4 border-b border-line pb-4">
        <div>
          <h1 className="font-display text-4xl font-bold uppercase tracking-wide text-ink sm:text-5xl">
            Admin Console
          </h1>
          <p className="mt-1 text-sm text-ink-muted">
            Manage learner accounts, review public lessons, and monitor
            transcription activity and audit history.
          </p>
        </div>

        <div
          role="tablist"
          aria-label="Admin console sections"
          className="inline-flex flex-wrap rounded-full border border-ink/20 bg-paper-soft p-1"
        >
          {ADMIN_TABS.map(({ id, label, Icon }, index) => {
            const isSelected = activeTab === id
            return (
              <button
                key={id}
                ref={(el) => {
                  tabRefs.current[id] = el
                }}
                id={`admin-tab-${id}`}
                type="button"
                role="tab"
                aria-selected={isSelected}
                aria-controls={`admin-tabpanel-${id}`}
                tabIndex={isSelected ? 0 : -1}
                onClick={() => setActiveTab(id)}
                onKeyDown={(event) => handleTabKeyDown(event, index)}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 font-mono text-xs font-bold uppercase tracking-wider transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ginger',
                  isSelected
                    ? 'bg-ink text-paper-soft'
                    : 'text-ink-muted hover:text-ink',
                )}
              >
                <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{label}</span>
              </button>
            )
          })}
        </div>
      </div>

      <div
        role="tabpanel"
        id={`admin-tabpanel-${activeTab}`}
        aria-labelledby={`admin-tab-${activeTab}`}
      >
        {activeTab === 'users' ? <UsersTabPanel /> : null}
        {activeTab === 'review' ? <ReviewTabPanel /> : null}
        {activeTab === 'jobs' ? <JobsTabPanel /> : null}
        {activeTab === 'audit' ? <AuditLogTabPanel /> : null}
      </div>
    </div>
  )
}
