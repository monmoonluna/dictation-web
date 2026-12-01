export const MEDIA_SOURCE_KINDS = {
  YOUTUBE: 'youtube',
  LOCAL_FILE: 'local_file',
  PODCAST: 'podcast',
} as const

export type MediaSourceKind =
  (typeof MEDIA_SOURCE_KINDS)[keyof typeof MEDIA_SOURCE_KINDS]

/** Lesson CEFR language level (distinct from user settings `PracticeDifficulty`). */
export const LESSON_LEVELS = {
  A1: 'A1',
  A2: 'A2',
  B1: 'B1',
  B2: 'B2',
  C1: 'C1',
} as const

export type LessonLevel = (typeof LESSON_LEVELS)[keyof typeof LESSON_LEVELS]

/** Matches docs/api-contract.md section 3.2 (`private | pending_review | public`). */
export const LESSON_VISIBILITY = {
  PRIVATE: 'private',
  PENDING_REVIEW: 'pending_review',
  PUBLIC: 'public',
} as const

export type LessonVisibility =
  (typeof LESSON_VISIBILITY)[keyof typeof LESSON_VISIBILITY]

/** Matches docs/api-contract.md section 4.1 (`LessonStatus`, lowercase). */
export const LESSON_STATUS = {
  DRAFT: 'draft',
  PROCESSING: 'processing',
  READY: 'ready',
  FAILED: 'failed',
} as const

export type LessonStatus = (typeof LESSON_STATUS)[keyof typeof LESSON_STATUS]

/** Matches backend/app/domain/ports/media_source.py */
export interface MediaMetadataDto {
  duration_seconds: number
  size_bytes: number
  format: string
}

/** Matches backend/app/domain/ports/transcriber.py */
export interface TranscriptSegmentDto {
  text: string
  start_seconds: number
  end_seconds: number
}

/**
 * Matches docs/api-contract.md section 3.6:
 * Sentences have no standalone `id` (primary key is `(lesson_id, index)`),
 * and `cloze_indexes` belongs to Practice responses rather than Lesson responses.
 */
export interface SentenceResponseDto {
  index: number
  text: string
  start_seconds: number
  end_seconds: number
}

/**
 * Matches docs/api-contract.md section 4.1 (`LessonSummary` in list endpoints).
 * List endpoints return `sentence_count` without `sentences` or legacy `content`.
 */
export interface LessonResponseDto {
  id: string
  owner_id?: string | null
  title: string
  description?: string | null
  source_type?: string | null
  source_url?: string | null
  media_path?: string | null
  language?: string | null
  level?: string | null
  visibility?: string | null
  tags?: string[] | null
  status?: string | null
  duration_seconds?: number | null
  sentence_count?: number | null
  created_at?: string | null
  updated_at?: string | null
}

/** Matches docs/api-contract.md section 4.1 (`GET /lessons/{id}`). */
export interface LessonDetailResponseDto extends LessonResponseDto {
  audio_url?: string | null
  sentences?: SentenceResponseDto[] | null
  error_message?: string | null
}

export interface SentenceSegment {
  index: number
  text: string
  startSeconds: number
  endSeconds: number
}

export interface LessonSummary {
  id: string
  title: string
  description: string
  sourceKind: MediaSourceKind
  sourceUrl?: string
  language: string
  level: LessonLevel
  visibility: LessonVisibility
  status: LessonStatus
  tags: string[]
  durationSeconds: number
  sentenceCount: number
  ownerId: string
  createdAt?: string
  updatedAt?: string
}

export interface LessonDetail extends LessonSummary {
  audioUrl: string
  sentences: SentenceSegment[]
  errorMessage?: string | null
}
