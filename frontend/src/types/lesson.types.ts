import type { components } from './api.generated'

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

export type LessonLevel = components['schemas']['LessonLevel']

/** Matches docs/api-contract.md section 3.2 (`private | pending_review | public`). */
export const LESSON_VISIBILITY = {
  PRIVATE: 'private',
  PENDING_REVIEW: 'pending_review',
  PUBLIC: 'public',
} as const

export type LessonVisibility = components['schemas']['LessonVisibility']

/** Matches docs/api-contract.md section 4.1 (`LessonStatus`, lowercase). */
export const LESSON_STATUS = {
  DRAFT: 'draft',
  PROCESSING: 'processing',
  READY: 'ready',
  FAILED: 'failed',
} as const

export type LessonStatus = components['schemas']['LessonStatus']

/** Matches backend/app/domain/ports/media_source.py */
export interface MediaMetadataDto {
  duration_seconds: number
  size_bytes: number
  format: string
}

/**
 * The segment fields the API exposes, from backend/app/domain/ports/transcriber.py.
 * That port also carries per-word timings (`words`), which no endpoint returns
 * yet -- they are consumed inside the worker -- so they are deliberately not
 * mirrored here. Add them when an endpoint starts serving them.
 */
export interface TranscriptSegmentDto {
  text: string
  start_seconds: number
  end_seconds: number
}

/**
 * Generated from docs/openapi.json (`SentenceResponse`).
 * Sentences have no standalone `id` (primary key is `(lesson_id, index)`),
 * and `cloze_indexes` belongs to Practice responses rather than Lesson responses.
 */
export type SentenceResponseDto = components['schemas']['SentenceResponse']

/**
 * Generated from docs/openapi.json (`LessonSummaryResponse`).
 * List endpoints return `sentence_count` without `sentences`, `description`, or `source_url`.
 */
export type LessonResponseDto = components['schemas']['LessonSummaryResponse']

/**
 * Generated from docs/openapi.json (`LessonDetailResponse`).
 *
 * `audio_url` is now part of the generated schema: the backend serves
 * `GET /lessons/{id}/media` and advertises it here (contract §4.1), so the
 * local widening this alias used to carry is gone.
 */
export type LessonDetailResponseDto = components['schemas']['LessonDetailResponse']

export interface SentenceSegment {
  index: number
  text: string
  startSeconds: number
  endSeconds: number
}

export interface LessonSummary {
  id: string
  title: string
  sourceKind: MediaSourceKind
  language: string
  level: LessonLevel | null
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
  /** Streamable audio URL (`/api/v1/lessons/{id}/media`), or `null` until exposed by backend. */
  audioUrl: string | null
  sentences: SentenceSegment[]
  errorMessage?: string | null
}
