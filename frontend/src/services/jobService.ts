import { jobProgressSubject } from '@/patterns/observer'
import { apiClient } from '@/patterns/proxy'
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
    const trimmedTitle = input.title.trim()
    const language = input.language ?? 'en'

    let body: CreateJobRequestDto | FormData
    if (input.sourceKind === MEDIA_SOURCE_KINDS.LOCAL_FILE) {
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
        simulate_failure: input.simulateFailure,
      }
    }

    const isLocalFile = input.sourceKind === MEDIA_SOURCE_KINDS.LOCAL_FILE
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

    jobProgressSubject.startTracking(result.jobId, {
      title: result.title,
      lessonId: result.lessonId,
    })
    return result
  },

  async cancelJob(jobId: string): Promise<void> {
    const existing = inFlightCancels.get(jobId)
    if (existing) {
      return existing
    }

    useJobStore.getState().setJobCancelling(jobId, true)
    const request = (async () => {
      try {
        await apiClient.post<void>(
          `/jobs/${encodeURIComponent(jobId)}/cancel`,
          undefined,
          { retries: 0 },
        )
        jobProgressSubject.cancelJob(jobId)
      } finally {
        inFlightCancels.delete(jobId)
        useJobStore.getState().setJobCancelling(jobId, false)
      }
    })()

    inFlightCancels.set(jobId, request)
    return request
  },
}
