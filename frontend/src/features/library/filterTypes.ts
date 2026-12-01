import type {
  DifficultyLevel,
  LessonSummary,
  LessonVisibility,
  MediaSourceKind,
} from '@/types'

export const LIBRARY_SORT_OPTIONS = {
  NEWEST: 'newest',
  SHORTEST: 'shortest',
  LONGEST: 'longest',
} as const

export type LibrarySortOption =
  (typeof LIBRARY_SORT_OPTIONS)[keyof typeof LIBRARY_SORT_OPTIONS]

export interface LibraryFilters {
  query: string
  visibility: 'all' | LessonVisibility
  difficulties: DifficultyLevel[]
  sourceKind: 'all' | MediaSourceKind
  sortBy: LibrarySortOption
}

export const DEFAULT_LIBRARY_FILTERS: LibraryFilters = {
  query: '',
  visibility: 'all',
  difficulties: [],
  sourceKind: 'all',
  sortBy: LIBRARY_SORT_OPTIONS.NEWEST,
}

export function countActiveFilters(filters: LibraryFilters): number {
  let count = 0
  if (filters.query.trim().length > 0) count += 1
  if (filters.visibility !== 'all') count += 1
  if (filters.difficulties.length > 0) count += filters.difficulties.length
  if (filters.sourceKind !== 'all') count += 1
  if (filters.sortBy !== LIBRARY_SORT_OPTIONS.NEWEST) count += 1
  return count
}

export function filterAndSortLessons(
  lessons: LessonSummary[],
  filters: LibraryFilters,
): LessonSummary[] {
  const normalizedQuery = filters.query.trim().toLowerCase()

  const filtered = lessons.filter((lesson) => {
    if (
      filters.visibility !== 'all' &&
      lesson.visibility !== filters.visibility
    ) {
      return false
    }

    if (
      filters.difficulties.length > 0 &&
      !filters.difficulties.includes(lesson.difficulty)
    ) {
      return false
    }

    if (
      filters.sourceKind !== 'all' &&
      lesson.sourceKind !== filters.sourceKind
    ) {
      return false
    }

    if (normalizedQuery.length > 0) {
      const matchesTitle = lesson.title.toLowerCase().includes(normalizedQuery)
      const matchesDesc = lesson.description
        .toLowerCase()
        .includes(normalizedQuery)
      const matchesTag = lesson.tags.some((tag) =>
        tag.toLowerCase().includes(normalizedQuery),
      )
      if (!matchesTitle && !matchesDesc && !matchesTag) {
        return false
      }
    }

    return true
  })

  return [...filtered].sort((a, b) => {
    if (filters.sortBy === LIBRARY_SORT_OPTIONS.SHORTEST) {
      return a.durationSeconds - b.durationSeconds
    }
    if (filters.sortBy === LIBRARY_SORT_OPTIONS.LONGEST) {
      return b.durationSeconds - a.durationSeconds
    }
    const timeA = a.createdAt
      ? new Date(a.createdAt).getTime()
      : Number.NEGATIVE_INFINITY
    const timeB = b.createdAt
      ? new Date(b.createdAt).getTime()
      : Number.NEGATIVE_INFINITY
    const safeA = Number.isNaN(timeA) ? Number.NEGATIVE_INFINITY : timeA
    const safeB = Number.isNaN(timeB) ? Number.NEGATIVE_INFINITY : timeB
    if (safeA === safeB) {
      return 0
    }
    return safeB - safeA
  })
}
