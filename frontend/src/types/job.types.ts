import type { components } from './api.generated'
import type { LessonLevel, MediaSourceKind } from './lesson.types'

/** Matches Job State Machine defined in docs/api-contract.md section 4.2 (UPPERCASE). */
export const JOB_STATUS = {
  PENDING: 'PENDING',
  DOWNLOADING: 'DOWNLOADING',
  TRANSCRIBING: 'TRANSCRIBING',
  SEGMENTING: 'SEGMENTING',
  DONE: 'DONE',
  FAILED: 'FAILED',
  CANCELLED: 'CANCELLED',
} as const

export type JobStatus = (typeof JOB_STATUS)[keyof typeof JOB_STATUS]

const JOB_STATUS_VALUES = new Set<string>(Object.values(JOB_STATUS))

export function isJobStatus(value: unknown): value is JobStatus {
  return typeof value === 'string' && JOB_STATUS_VALUES.has(value)
}

export function isTerminalJobStatus(status: JobStatus): boolean {
  return (
    status === JOB_STATUS.DONE ||
    status === JOB_STATUS.FAILED ||
    status === JOB_STATUS.CANCELLED
  )
}

export const JOB_ERROR_KINDS = {
  TRANSIENT: 'TRANSIENT',
  PERMANENT: 'PERMANENT',
} as const

export type JobErrorKind =
  (typeof JOB_ERROR_KINDS)[keyof typeof JOB_ERROR_KINDS]

/** Backend SSE/polling reports `message: "Cancelling"` while stopping a running job. */
export function isCancellingJobMessage(message?: string | null): boolean {
  return typeof message === 'string' && message.trim().toLowerCase() === 'cancelling'
}

/**
 * Backend `POST /jobs/{id}/retry` only accepts `FAILED` jobs whose `error_kind`
 * is `TRANSIENT` (and `attempt < max_attempts`). Backend always records
 * `error_kind` (`TRANSIENT` | `PERMANENT`) on `FAILED` jobs; `errorKind: null`
 * means a locally synthesized stream/connection failure in `JobProgressSubject`
 * where the backend job may still be running or already finished.
 */
export function isJobRetryable(
  event: Pick<JobProgressEvent, 'status' | 'errorKind'> | null | undefined,
): boolean {
  return (
    event != null &&
    event.status === JOB_STATUS.FAILED &&
    event.errorKind === JOB_ERROR_KINDS.TRANSIENT
  )
}

/**
 * Body of `POST /lessons` (backend `CreateLessonRequest`, contract section 4.1).
 * `media_path` is the source URL for youtube/podcast lessons.
 */
export interface CreateLessonRequestDto {
  title: string
  source_type: MediaSourceKind
  media_path: string
  language?: string
  level?: LessonLevel
  tags?: string[]
  /** Mock-only debug flag; never sent in REAL mode. */
  simulate_failure?: boolean
}

/**
 * `POST /lessons/{id}/jobs` -> 202 and `GET /jobs/{id}` -> 200
 * (backend `JobResponse`, contract section 4.2).
 */
export type JobResponseDto = components['schemas']['JobResponse']

/** Matches docs/api-contract.md section 4.2 (`lesson_id` is NOT NULL). */
export interface JobProgressEventDto {
  job_id: string
  lesson_id: string
  status: JobStatus
  progress: number
  message?: string | null
  error?: string | null
  error_kind?: string | null
  /**
   * Per-job event sequence number (Redis `INCR job:seq:{id}`). Orders events
   * within the same `version` (contract section 4.2). Optional until the SSE
   * endpoint ships; events without it are applied in arrival order.
   */
  seq?: number | null
  /** Job entity version; bumps on every status change, cancel flag, or new attempt. */
  version?: number | null
  updated_at?: string | null
}

export interface JobProgressEvent {
  jobId: string
  lessonId: string
  title?: string
  status: JobStatus
  progress: number
  message?: string
  error?: string | null
  errorKind?: string | null
  /** See `JobProgressEventDto.seq`. `null`/absent for locally synthesized events. */
  seq?: number | null
  /** See `JobProgressEventDto.version`. `null`/absent for locally synthesized events. */
  version?: number | null
  updatedAt: string
}
