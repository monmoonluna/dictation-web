/** Matches Job State Machine defined in PLAN_Dictation_App.md */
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

export interface JobProgressEventDto {
  job_id: string
  status: JobStatus
  progress: number
  message?: string
  lesson_id?: string | null
  error?: string | null
  updated_at: string
}

export interface JobProgressEvent {
  jobId: string
  title?: string
  status: JobStatus
  progress: number
  message?: string
  lessonId?: string | null
  error?: string | null
  updatedAt: string
}
