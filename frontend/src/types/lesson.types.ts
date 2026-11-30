export const MEDIA_SOURCE_KINDS = {
  YOUTUBE: 'youtube',
  LOCAL_FILE: 'local_file',
  PODCAST: 'podcast',
} as const

export type MediaSourceKind =
  (typeof MEDIA_SOURCE_KINDS)[keyof typeof MEDIA_SOURCE_KINDS]

export const DIFFICULTY_LEVELS = {
  A1: 'A1',
  A2: 'A2',
  B1: 'B1',
  B2: 'B2',
  C1: 'C1',
} as const

export type DifficultyLevel =
  (typeof DIFFICULTY_LEVELS)[keyof typeof DIFFICULTY_LEVELS]

export const LESSON_VISIBILITY = {
  PRIVATE: 'private',
  PUBLIC: 'public',
} as const

export type LessonVisibility =
  (typeof LESSON_VISIBILITY)[keyof typeof LESSON_VISIBILITY]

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

export interface SentenceSegment {
  id: string
  index: number
  text: string
  startSeconds: number
  endSeconds: number
  clozeIndexes?: number[]
}

export interface LessonSummary {
  id: string
  title: string
  description: string
  sourceKind: MediaSourceKind
  sourceUrl?: string
  language: string
  difficulty: DifficultyLevel
  visibility: LessonVisibility
  tags: string[]
  durationSeconds: number
  sentenceCount: number
  ownerId: string
  createdAt: string
}

export interface LessonDetail extends LessonSummary {
  audioUrl: string
  sentences: SentenceSegment[]
}
