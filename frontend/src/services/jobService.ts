import { jobProgressSubject } from '@/patterns/observer'
import { apiClient } from '@/patterns/proxy'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { useJobStore } from '@/store/jobStore'
import type {
  CreateJobRequestDto,
  CreateJobResponseDto,
  JobStatus,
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
      if (input.simulateFailure) {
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
        ...(input.simulateFailure ? { simulate_failure: true } : {}),
      }
    }

    const dto = await apiClient.post<CreateJobResponseDto>('/lessons', body, {
      silentError: true,
      ...(isLocalFile ? { timeoutMs: LOCAL_UPLOAD_TIMEOUT_MS } : {}),
    })

    const result: CreatedJobResult = {
      jobId: dto.job_id,
      lessonId: dto.lesson_id,
      title: dto.title || trimmedTitle,
      status: dto.status,
      createdAt: dto.created_at,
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
    const existing = inFlightCancels.get(jobId)
    if (existing) {
      return existing
    }

    const sessionAtStart = captureSessionContext()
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
        if (inFlightCancels.get(jobId) === request) {
          inFlightCancels.delete(jobId)
        }
        useJobStore.getState().setJobCancelling(jobId, false)
      }
    })()

    inFlightCancels.set(jobId, request)
    return request
  },
}
