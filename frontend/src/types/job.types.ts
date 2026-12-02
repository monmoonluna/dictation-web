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

export interface CreateJobRequestDto {
  title: string
  source_type: MediaSourceKind
  source_url?: string
  file_name?: string
  level?: LessonLevel
  language?: string
  simulate_failure?: boolean
}

export interface CreateJobResponseDto {
  job_id: string
  lesson_id: string
  title?: string
  status?: JobStatus | string
  created_at?: string
}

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
