import { jobProgressSubject } from '@/patterns/observer'
import { apiClient } from '@/patterns/proxy'
import type {
  CreateJobRequestDto,
  CreateJobResponseDto,
  JobStatus,
} from '@/types/job.types'
import type { DifficultyLevel, MediaSourceKind } from '@/types/lesson.types'

export interface CreateIngestionJobInput {
  title: string
  sourceKind: MediaSourceKind
  sourceUrl?: string
  fileName?: string
  difficulty?: DifficultyLevel
  language?: string
  simulateFailure?: boolean
}

export interface CreatedJobResult {
  jobId: string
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
    const payload: CreateJobRequestDto = {
      title: input.title.trim(),
      source_type: input.sourceKind,
      source_url: input.sourceUrl?.trim() || undefined,
      file_name: input.fileName?.trim() || undefined,
      difficulty: input.difficulty,
      language: input.language ?? 'en',
      simulate_failure: input.simulateFailure,
    }

    const dto = await apiClient.post<CreateJobResponseDto>(
      '/jobs/ingest',
      payload,
    )

    const result: CreatedJobResult = {
      jobId: dto.job_id,
      title: dto.title || payload.title,
      status: dto.status,
      createdAt: dto.created_at,
    }

    jobProgressSubject.startTracking(result.jobId, { title: result.title })
    return result
  },

  async cancelJob(jobId: string): Promise<void> {
    jobProgressSubject.cancelJob(jobId)
    try {
      await apiClient.post<void>(
        `/jobs/${encodeURIComponent(jobId)}/cancel`,
        undefined,
        { silentError: true, retries: 0 },
      )
    } catch {
      // Local cancellation already closed the stream and notified observers.
    }
  },
}
