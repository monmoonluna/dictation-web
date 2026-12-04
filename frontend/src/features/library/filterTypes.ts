import type {
  LessonLevel,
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

export const LIBRARY_OWNERSHIP = {
  ALL: 'all',
  MINE: 'mine',
  COMMUNITY: 'community',
} as const

export type LibraryOwnership =
  (typeof LIBRARY_OWNERSHIP)[keyof typeof LIBRARY_OWNERSHIP]

export interface LibraryFilters {
  query: string
  ownership: LibraryOwnership
  visibility: 'all' | LessonVisibility
  levels: LessonLevel[]
  sourceKind: 'all' | MediaSourceKind
  sortBy: LibrarySortOption
}

export const DEFAULT_LIBRARY_FILTERS: LibraryFilters = {
  query: '',
  ownership: LIBRARY_OWNERSHIP.ALL,
  visibility: 'all',
  levels: [],
  sourceKind: 'all',
  sortBy: LIBRARY_SORT_OPTIONS.NEWEST,
}

export function countActiveFilters(filters: LibraryFilters): number {
  let count = 0
  if (filters.query.trim().length > 0) count += 1
  if (filters.ownership !== LIBRARY_OWNERSHIP.ALL) count += 1
  if (filters.visibility !== 'all') count += 1
  if (filters.levels.length > 0) count += filters.levels.length
  if (filters.sourceKind !== 'all') count += 1
  if (filters.sortBy !== LIBRARY_SORT_OPTIONS.NEWEST) count += 1
  return count
}

export interface ParsedLibrarySearchQuery {
  q?: string
  tags: string[]
}

/**
 * Splits a search box string into title terms (`q`) and `#`-prefixed exact tags
 * (`tags`), supporting mixed queries in any order (e.g. `coffee #british`,
 * `#british coffee`, `#daily-life,british`).
 */
export function parseLibrarySearchQuery(
  rawQuery: string,
): ParsedLibrarySearchQuery {
  const trimmed = rawQuery.trim()
  if (trimmed.length === 0) {
    return { q: undefined, tags: [] }
  }

  const titleTerms: string[] = []
  const tagSet = new Set<string>()

  for (const segment of trimmed.split(/\s+/)) {
    if (segment.startsWith('#')) {
      for (const part of segment.split(',')) {
        const cleaned = part.replace(/^#+/, '').trim()
        if (cleaned.length > 0) {
          tagSet.add(cleaned)
        }
      }
    } else if (segment.length > 0) {
      titleTerms.push(segment)
    }
  }

  const q = titleTerms.join(' ').trim()
  return {
    q: q.length > 0 ? q : undefined,
    tags: Array.from(tagSet),
  }
}

export function filterAndSortLessons(
  lessons: LessonSummary[],
  filters: LibraryFilters,
  currentUserId: string | null = null,
): LessonSummary[] {
  const parsedQuery = parseLibrarySearchQuery(filters.query)
  const normalizedTitleQuery = parsedQuery.q?.toLowerCase() ?? ''

  const filtered = lessons.filter((lesson) => {
    if (filters.ownership !== LIBRARY_OWNERSHIP.ALL) {
      const isMine = currentUserId !== null && lesson.ownerId === currentUserId
      if ((filters.ownership === LIBRARY_OWNERSHIP.MINE) !== isMine) {
        return false
      }
    }

    if (
      filters.visibility !== 'all' &&
      lesson.visibility !== filters.visibility
    ) {
      return false
    }

    if (
      filters.levels.length > 0 &&
      (lesson.level === null || !filters.levels.includes(lesson.level))
    ) {
      return false
    }

    if (
      filters.sourceKind !== 'all' &&
      lesson.sourceKind !== filters.sourceKind
    ) {
      return false
    }

    if (
      normalizedTitleQuery.length > 0 &&
      !lesson.title.toLowerCase().includes(normalizedTitleQuery)
    ) {
      return false
    }

    if (
      parsedQuery.tags.length > 0 &&
      !parsedQuery.tags.every((token) => lesson.tags.includes(token))
    ) {
      return false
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
