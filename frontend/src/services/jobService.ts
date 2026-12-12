import { API_MODES, env } from '@/config/env'
import { jobProgressSubject } from '@/patterns/observer'
import { ApiError, apiClient } from '@/patterns/proxy'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { useJobStore } from '@/store/jobStore'
import {
  isJobRetryable,
  isJobStatus,
  isTerminalJobStatus,
  JOB_STATUS,
  type CreateLessonRequestDto,
  type JobResponseDto,
  type JobStatus,
} from '@/types/job.types'
import {
  MEDIA_SOURCE_KINDS,
  type LessonDetailResponseDto,
  type LessonLevel,
  type MediaSourceKind,
} from '@/types/lesson.types'

const LOCAL_UPLOAD_TIMEOUT_MS = 120_000
const inFlightCancels = new Map<string, Promise<void>>()
const inFlightRetries = new Map<string, Promise<void>>()

interface SessionContextSnapshot {
  apiMode: string
  isAuthenticated: boolean
  userId: string | null
}

function captureSessionContext(): SessionContextSnapshot {
  const auth = useAuthStore.getState()
  return {
    apiMode: useAppConfigStore.getState().apiMode,
    isAuthenticated: auth.isAuthenticated,
    userId: auth.user?.id ?? null,
  }
}

function isSameSessionContext(before: SessionContextSnapshot): boolean {
  const current = captureSessionContext()
  return (
    current.apiMode === before.apiMode &&
    current.isAuthenticated === before.isAuthenticated &&
    current.userId === before.userId
  )
}

function buildCancelKey(
  session: SessionContextSnapshot,
  jobId: string,
): string {
  return `${session.apiMode}:${session.userId ?? 'guest'}:${jobId}`
}

export interface CreateIngestionJobInput {
  title: string
  sourceKind: MediaSourceKind
  sourceUrl?: string
  file?: File
  level?: LessonLevel
  language?: string
  tags?: string[]
  simulateFailure?: boolean
}

export interface CreatedJobResult {
  jobId: string
  lessonId: string
  title: string
  status: JobStatus
  createdAt: string
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0
}

/**
 * Only transient failures (network, timeout, 5xx such as 503
 * `QUEUE_UNAVAILABLE`) are worth resubmitting; 4xx answers would fail the
 * same way again.
 */
function isRetryableSubmissionFailure(cause: unknown): boolean {
  if (cause instanceof ApiError) {
    return !cause.isAborted && (cause.isRetryable || cause.status >= 500)
  }
  return true
}

function isJobAlreadyRunning(cause: unknown): boolean {
  return (
    cause instanceof ApiError &&
    (cause.code === 'JOB_ALREADY_RUNNING' || cause.status === 409)
  )
}

/**
 * Raised when Step 1 (`POST /lessons`, or `POST /lessons/upload` for local
 * files in Real mode) succeeded but `POST /lessons/{id}/jobs` did not. The
 * lesson now exists in the library (a `draft`, or `failed` when the queue was
 * unreachable), so the form must not be resubmitted as a new lesson.
 * `retryable` says whether resubmitting the same lesson can help.
 */
export class LessonSubmissionError extends Error {
  public readonly lessonId: string
  public readonly lessonTitle: string
  public readonly retryable: boolean

  constructor(
    lessonId: string,
    title: string,
    cause: unknown,
    retryable: boolean = isRetryableSubmissionFailure(cause),
  ) {
    const reason =
      cause instanceof Error && cause.message ? cause.message : 'Unknown error.'
    super(
      isJobAlreadyRunning(cause)
        ? `Lesson "${title}" is already being processed. Check the lesson library for its progress.`
        : `Lesson "${title}" was saved, but processing could not start: ${reason}`,
    )
    this.name = 'LessonSubmissionError'
    this.lessonId = lessonId
    this.lessonTitle = title
    this.retryable = retryable && !isJobAlreadyRunning(cause)
    this.cause = cause
  }
}

/**
 * Step 2 of lesson creation: `POST /lessons/{id}/jobs` -> 202 `JobResponse`,
 * then start tracking the job. Any failure leaves the lesson a `draft` and is
 * reported as `LessonSubmissionError` so the caller can offer a resubmit.
 */
async function submitLessonJob(
  lessonId: string,
  lessonTitle: string,
  sessionAtStart: SessionContextSnapshot,
): Promise<CreatedJobResult> {
  // apiClient routes by the *current* mode/session, so a switch since the
  // flow started would submit a job for this lesson to a different backend.
  // Not retryable: the lesson id belongs to the previous session's backend,
  // so it must never be resubmitted from this one.
  if (!isSameSessionContext(sessionAtStart)) {
    throw new LessonSubmissionError(
      lessonId,
      lessonTitle,
      new Error(
        'Your session or API mode changed before processing started; the lesson stays in the previous session.',
      ),
      false,
    )
  }

  let job: JobResponseDto
  try {
    job = await apiClient.post<JobResponseDto>(
      `/lessons/${encodeURIComponent(lessonId)}/jobs`,
      undefined,
      { silentError: true, retries: 0 },
    )
  } catch (error) {
    apiClient.invalidateCache('/lessons')
    throw new LessonSubmissionError(lessonId, lessonTitle, error)
  }
  if (!job || !isNonEmptyString(job.job_id)) {
    apiClient.invalidateCache('/lessons')
    // The server may have started a job we cannot see; a resubmit would 409.
    throw new LessonSubmissionError(
      lessonId,
      lessonTitle,
      new Error('Job submission response is missing a valid job_id.'),
      false,
    )
  }

  const result: CreatedJobResult = {
    jobId: job.job_id,
    lessonId: isNonEmptyString(job.lesson_id) ? job.lesson_id : lessonId,
    title: lessonTitle,
    status: isJobStatus(job.status) ? job.status : JOB_STATUS.PENDING,
    createdAt: isNonEmptyString(job.created_at)
      ? job.created_at
      : new Date().toISOString(),
  }

  if (isSameSessionContext(sessionAtStart)) {
    jobProgressSubject.startTracking(result.jobId, {
      title: result.title,
      lessonId: result.lessonId,
    })
  }

  return result
}

/**
 * Domain service bridging API submission (Proxy Pattern #15) with realtime
 * background tracking (Observer Pattern #13).
 *
 * Creating a lesson is two calls (contract sections 4.1 and 4.2):
 * `POST /lessons` (or `POST /lessons/upload` for `local_file` in Real mode)
 * -> 201 `LessonDetail` (a `draft`), then `POST /lessons/{id}/jobs` -> 202
 * `JobResponse` with the `job_id` to track.
 */
export const jobService = {
  async createIngestionJob(
    input: CreateIngestionJobInput,
  ): Promise<CreatedJobResult> {
    const sessionAtStart = captureSessionContext()
    const trimmedTitle = input.title.trim()
    const language = input.language ?? 'en'
    const isLocalFile = input.sourceKind === MEDIA_SOURCE_KINDS.LOCAL_FILE
    const shouldSimulateFailure =
      env.enableDebug &&
      sessionAtStart.apiMode === API_MODES.MOCK &&
      Boolean(input.simulateFailure)

    const isRealLocalUpload =
      isLocalFile && sessionAtStart.apiMode === API_MODES.REAL
    const lessonPath = isRealLocalUpload ? '/lessons/upload' : '/lessons'

    let body: CreateLessonRequestDto | FormData
    if (isLocalFile) {
      if (!input.file) {
        throw new Error('Please choose an audio or video file to upload.')
      }
      const formData = new FormData()
      formData.append('file', input.file)
      formData.append('title', trimmedTitle)
      if (!isRealLocalUpload) {
        formData.append('source_type', input.sourceKind)
      }
      if (input.level) {
        formData.append('level', input.level)
      }
      formData.append('language', language)
      if (input.tags) {
        for (const rawTag of input.tags) {
          const trimmedTag = rawTag.trim()
          if (trimmedTag) {
            formData.append('tags', trimmedTag)
          }
        }
      }
      if (!isRealLocalUpload && shouldSimulateFailure) {
        formData.append('simulate_failure', 'true')
      }
      body = formData
    } else {
      const mediaPath = input.sourceUrl?.trim()
      if (!mediaPath) {
        throw new Error('Please enter a valid YouTube or media URL (http/https).')
      }
      body = {
        title: trimmedTitle,
        source_type: input.sourceKind,
        media_path: mediaPath,
        level: input.level,
        language,
        ...(shouldSimulateFailure ? { simulate_failure: true } : {}),
      }
    }

    // Step 1: register the lesson (201, status `draft`).
    const lesson = await apiClient.post<LessonDetailResponseDto>(
      lessonPath,
      body,
      {
        silentError: true,
        ...(isLocalFile ? { timeoutMs: LOCAL_UPLOAD_TIMEOUT_MS } : {}),
      },
    )
    if (!lesson || !isNonEmptyString(lesson.id)) {
      throw new Error('Lesson creation response is missing a valid lesson id.')
    }
    const lessonTitle = isNonEmptyString(lesson.title)
      ? lesson.title.trim()
      : trimmedTitle

    // Step 2: submit it for processing (202).
    return submitLessonJob(lesson.id, lessonTitle, sessionAtStart)
  },

  /**
   * Resubmits an existing (`draft` or retryable `failed`) lesson for
   * processing without creating a new lesson. Same endpoint as a retry
   * (contract section 4.1, note 1).
   */
  async submitLessonForProcessing(
    lessonId: string,
    lessonTitle: string,
  ): Promise<CreatedJobResult> {
    return submitLessonJob(lessonId, lessonTitle, captureSessionContext())
  },

  /**
   * `POST /jobs/{id}/cancel` -> 202 means "request accepted", not "stopped":
   * a running job only halts after its current step, and meanwhile the SSE
   * stream reports `message: "Cancelling"`. In REAL mode the "cancelling" flag
   * therefore stays on until a terminal event (`CANCELLED`, `FAILED` or
   * `DONE`) reaches the store. Mock mode has no server stream, so it still
   * synthesizes the terminal `CANCELLED` event locally.
   */
  async cancelJob(jobId: string): Promise<void> {
    const snapshot = jobProgressSubject.getSnapshot(jobId)
    if (snapshot && isTerminalJobStatus(snapshot.status)) {
      return
    }

    const sessionAtStart = captureSessionContext()
    const cancelKey = buildCancelKey(sessionAtStart, jobId)
    const existing = inFlightCancels.get(cancelKey)
    if (existing) {
      return existing
    }
    if (useJobStore.getState().cancellingJobIds[jobId]) {
      return
    }

    useJobStore.getState().setJobCancelling(jobId, true)
    let request: Promise<void> | null = null
    request = (async () => {
      let keepCancelling = false
      try {
        const response = await apiClient.post<JobResponseDto | undefined>(
          `/jobs/${encodeURIComponent(jobId)}/cancel`,
          undefined,
          { retries: 0 },
        )
        if (isSameSessionContext(sessionAtStart)) {
          if (
            sessionAtStart.apiMode === API_MODES.MOCK ||
            response?.status === JOB_STATUS.CANCELLED
          ) {
            jobProgressSubject.cancelJob(jobId)
          } else {
            const latest = jobProgressSubject.getSnapshot(jobId)
            keepCancelling =
              latest !== undefined && !isTerminalJobStatus(latest.status)
          }
        }
      } finally {
        if (inFlightCancels.get(cancelKey) === request) {
          inFlightCancels.delete(cancelKey)
        }
        if (!keepCancelling && isSameSessionContext(sessionAtStart)) {
          useJobStore.getState().setJobCancelling(jobId, false)
        }
      }
    })()

    inFlightCancels.set(cancelKey, request)
    return request
  },

  /**
   * `POST /jobs/{id}/retry` -> 202 re-runs the **same** job as a new attempt
   * (unlike `POST /lessons/{id}/jobs`, which creates a new job). Only a
   * `FAILED` job can be retried; a cancelled one answers 409 because the
   * user asked for the stop. Errors surface through the API proxy's toast.
   */
  async retryJob(jobId: string): Promise<void> {
    const snapshot = jobProgressSubject.getSnapshot(jobId)
    if (snapshot && !isJobRetryable(snapshot)) {
      return
    }

    const sessionAtStart = captureSessionContext()
    const retryKey = buildCancelKey(sessionAtStart, jobId)
    const existing = inFlightRetries.get(retryKey)
    if (existing) {
      return existing
    }

    useJobStore.getState().setJobRetrying(jobId, true)
    let request: Promise<void> | null = null
    request = (async () => {
      try {
        const job = await apiClient.post<JobResponseDto | undefined>(
          `/jobs/${encodeURIComponent(jobId)}/retry`,
          undefined,
          { retries: 0 },
        )
        // The lesson went failed -> processing; drop cached lists either way.
        apiClient.invalidateCache('/lessons')
        if (isSameSessionContext(sessionAtStart)) {
          const lessonId =
            snapshot?.lessonId ||
            (job && isNonEmptyString(job.lesson_id) ? job.lesson_id : undefined)
          jobProgressSubject.startTracking(jobId, {
            title: snapshot?.title,
            lessonId,
            isRetry: true,
          })
        }
      } finally {
        if (inFlightRetries.get(retryKey) === request) {
          inFlightRetries.delete(retryKey)
        }
        if (isSameSessionContext(sessionAtStart)) {
          useJobStore.getState().setJobRetrying(jobId, false)
        }
      }
    })()

    inFlightRetries.set(retryKey, request)
    return request
  },
}
