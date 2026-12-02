import { API_MODES, env } from '@/config/env'
import { jobProgressSubject } from '@/patterns/observer'
import { apiClient } from '@/patterns/proxy'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { useJobStore } from '@/store/jobStore'
import {
  isJobStatus,
  isTerminalJobStatus,
  JOB_STATUS,
  type CreateJobRequestDto,
  type CreateJobResponseDto,
  type JobStatus,
} from '@/types/job.types'
import {
  MEDIA_SOURCE_KINDS,
  type LessonLevel,
  type MediaSourceKind,
} from '@/types/lesson.types'

const LOCAL_UPLOAD_TIMEOUT_MS = 120_000
const inFlightCancels = new Map<string, Promise<void>>()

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
  simulateFailure?: boolean
}

export interface CreatedJobResult {
  jobId: string
  lessonId: string
  title: string
  status: JobStatus
  createdAt: string
}

/**
 * Domain service bridging API submission (Proxy Pattern #15) with realtime
 * background tracking (Observer Pattern #13).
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

    let body: CreateJobRequestDto | FormData
    if (isLocalFile) {
      if (!input.file) {
        throw new Error('Please choose an audio or video file to upload.')
      }
      const formData = new FormData()
      formData.append('file', input.file)
      formData.append('title', trimmedTitle)
      formData.append('source_type', input.sourceKind)
      if (input.level) {
        formData.append('level', input.level)
      }
      formData.append('language', language)
      if (shouldSimulateFailure) {
        formData.append('simulate_failure', 'true')
      }
      body = formData
    } else {
      body = {
        title: trimmedTitle,
        source_type: input.sourceKind,
        source_url: input.sourceUrl?.trim() || undefined,
        level: input.level,
        language,
        ...(shouldSimulateFailure ? { simulate_failure: true } : {}),
      }
    }

    const dto = await apiClient.post<CreateJobResponseDto>('/lessons', body, {
      silentError: true,
      ...(isLocalFile ? { timeoutMs: LOCAL_UPLOAD_TIMEOUT_MS } : {}),
    })

    if (!dto || typeof dto.job_id !== 'string' || dto.job_id.trim().length === 0) {
      throw new Error(
        'Lesson creation response is missing a valid job_id for progress tracking.',
      )
    }

    const result: CreatedJobResult = {
      jobId: dto.job_id,
      lessonId: typeof dto.lesson_id === 'string' ? dto.lesson_id : '',
      title:
        typeof dto.title === 'string' && dto.title.trim().length > 0
          ? dto.title.trim()
          : trimmedTitle,
      status: isJobStatus(dto.status) ? dto.status : JOB_STATUS.PENDING,
      createdAt:
        typeof dto.created_at === 'string' && dto.created_at.length > 0
          ? dto.created_at
          : new Date().toISOString(),
    }

    if (isSameSessionContext(sessionAtStart)) {
      jobProgressSubject.startTracking(result.jobId, {
        title: result.title,
        lessonId: result.lessonId,
      })
    }

    return result
  },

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

    useJobStore.getState().setJobCancelling(jobId, true)
    let request: Promise<void> | null = null
    request = (async () => {
      try {
        await apiClient.post<void>(
          `/jobs/${encodeURIComponent(jobId)}/cancel`,
          undefined,
          { retries: 0 },
        )
        if (isSameSessionContext(sessionAtStart)) {
          jobProgressSubject.cancelJob(jobId)
        }
      } finally {
        if (inFlightCancels.get(cancelKey) === request) {
          inFlightCancels.delete(cancelKey)
        }
        if (isSameSessionContext(sessionAtStart)) {
          useJobStore.getState().setJobCancelling(jobId, false)
        }
      }
    })()

    inFlightCancels.set(cancelKey, request)
    return request
  },
}
