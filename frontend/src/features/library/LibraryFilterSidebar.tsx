import { useEffect } from 'react'
import { RotateCcw, Search, X } from 'lucide-react'
import { PawPrintFillIcon } from '@/components/cat/CatDoodles'
import { Button } from '@/components/common/Button'
import {
  LESSON_LEVELS,
  LESSON_VISIBILITY,
  MEDIA_SOURCE_KINDS,
  type LessonLevel,
  type LessonVisibility,
  type MediaSourceKind,
} from '@/types'
import { cn } from '@/utils/cn'
import {
  DEFAULT_LIBRARY_FILTERS,
  LIBRARY_OWNERSHIP,
  LIBRARY_SORT_OPTIONS,
  type LibraryFilters,
  type LibraryOwnership,
  type LibrarySortOption,
} from './filterTypes'

export interface LibraryFilterSidebarProps {
  isOpen: boolean
  filters: LibraryFilters
  resultCount: number
  totalCount: number
  onChange: (next: LibraryFilters) => void
  onClose: () => void
}

const ALL_LEVELS: LessonLevel[] = [
  LESSON_LEVELS.A1,
  LESSON_LEVELS.A2,
  LESSON_LEVELS.B1,
  LESSON_LEVELS.B2,
  LESSON_LEVELS.C1,
]

const SOURCE_OPTIONS: Array<{ value: 'all' | MediaSourceKind; label: string }> =
  [
    { value: 'all', label: 'All' },
    { value: MEDIA_SOURCE_KINDS.YOUTUBE, label: 'YouTube' },
    { value: MEDIA_SOURCE_KINDS.LOCAL_FILE, label: 'Audio' },
    { value: MEDIA_SOURCE_KINDS.PODCAST, label: 'Podcast' },
  ]

const OWNERSHIP_OPTIONS: Array<{ value: LibraryOwnership; label: string }> = [
  { value: LIBRARY_OWNERSHIP.ALL, label: 'All' },
  { value: LIBRARY_OWNERSHIP.MINE, label: 'My Lessons' },
  { value: LIBRARY_OWNERSHIP.COMMUNITY, label: 'Community' },
]

const VISIBILITY_OPTIONS: Array<{
  value: 'all' | LessonVisibility
  label: string
}> = [
    { value: 'all', label: 'All' },
    { value: LESSON_VISIBILITY.PRIVATE, label: 'Private' },
    { value: LESSON_VISIBILITY.PENDING_REVIEW, label: 'Pending Review' },
    { value: LESSON_VISIBILITY.PUBLIC, label: 'Public' },
  ]

export function LibraryFilterSidebar({
  isOpen,
  filters,
  resultCount,
  totalCount,
  onChange,
  onClose,
}: LibraryFilterSidebarProps) {
  useEffect(() => {
    if (!isOpen) {
      return
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose()
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [isOpen, onClose])

  const toggleLevel = (level: LessonLevel) => {
    const exists = filters.levels.includes(level)
    const nextLevels = exists
      ? filters.levels.filter((item) => item !== level)
      : [...filters.levels, level]
    onChange({ ...filters, levels: nextLevels })
  }

  return (
    <>
      {/* Backdrop for Tablet Drawer & Mobile Bottom Sheet (< lg) */}
      <div
        aria-hidden="true"
        onClick={onClose}
        className={cn(
          'absolute inset-0 z-30 bg-ink/25 backdrop-blur-[1px] transition-opacity duration-300 motion-reduce:transition-none lg:hidden',
          isOpen
            ? 'pointer-events-auto opacity-100'
            : 'pointer-events-none opacity-0',
        )}
      />

      {/* Animated Filter Sidebar Shell:
          - Mobile (< sm): Slides up smoothly from bottom
          - Tablet (sm..md): Slides in smoothly from right edge
          - Desktop (lg+): Expands width & margin smoothly from right, pushing card container narrower */}
      <aside
        aria-label="Advanced lesson search"
        aria-hidden={!isOpen}
        inert={!isOpen}
        className={cn(
          'z-40 flex flex-col overflow-hidden bg-paper-soft shadow-[0_2px_10px_rgba(36,28,21,0.10)] motion-reduce:transition-none',
          'absolute inset-x-0 bottom-0 max-h-[78%] rounded-t-sm border-t border-ink/25 transition-[transform,opacity] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]',
          'sm:inset-y-0 sm:left-auto sm:right-0 sm:max-h-none sm:w-96 sm:rounded-sm sm:border sm:border-ink/25',
          'lg:static lg:h-full lg:shrink-0 lg:translate-x-0 lg:translate-y-0 lg:rounded-sm lg:border lg:bg-paper-soft lg:transition-[width,margin,opacity,border-color] lg:duration-300 lg:ease-[cubic-bezier(0.22,1,0.36,1)]',
          isOpen
            ? 'pointer-events-auto translate-x-0 translate-y-0 opacity-100 lg:ml-4 lg:w-96 lg:border-ink/25 xl:w-[26rem]'
            : 'pointer-events-none opacity-0 max-sm:translate-y-full max-lg:sm:translate-x-full lg:ml-0 lg:w-0 lg:border-transparent lg:shadow-none',
        )}
      >
        {/* Fixed-width inner track prevents text wrapping/squishing during desktop width animation */}
        <div
          className={cn(
            'flex h-full min-h-0 w-full flex-col p-1.5 transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none lg:w-96 xl:w-[26rem]',
            isOpen ? 'lg:translate-x-0' : 'lg:translate-x-6',
          )}
        >
          {/* Inner Greeting-Card Double Border Frame */}
          <div className="relative flex h-full min-h-0 w-full flex-col overflow-hidden rounded-[2px] border border-ink/18">

            {/* Subtle Stamped Cat Paw Accents */}
            <PawPrintFillIcon
              className="pointer-events-none absolute right-6 top-16 h-8 w-8 -rotate-18 select-none text-ginger-deep opacity-[0.09]"
            />
            <PawPrintFillIcon
              className="pointer-events-none absolute bottom-14 right-4 h-9 w-9 rotate-20 select-none text-ink opacity-[0.08]"
            />

            {/* Mobile grab handle */}
            <div className="relative z-10 flex justify-center pt-2 sm:hidden">
              <span
                className="h-1 w-10 rounded-full bg-line"
                aria-hidden="true"
              />
            </div>

            {/* Sidebar Header */}
            <div className="relative z-10 flex items-center justify-between border-b border-line/70 px-4 py-3">
              <div>
                <h2 className="font-display text-xl font-bold uppercase tracking-wide text-ink">
                  Advanced Search
                </h2>
                <p className="font-mono text-[10px] uppercase tracking-wider text-ink-muted">
                  Showing {resultCount} of {totalCount} lessons
                </p>
              </div>
              <button
                type="button"
                onClick={onClose}
                aria-label="Close advanced search"
                className="inline-flex h-8 w-8 items-center justify-center rounded-full text-ink-muted transition-colors hover:bg-paper-warm hover:text-ink"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            {/* Scrollable Filter Controls */}
            <div className="relative z-10 min-h-0 flex-1 space-y-5 overflow-y-auto overscroll-y-contain p-4">
              {/* Keyword Search */}
              <div>
                <label
                  htmlFor="library-search-input"
                  className="mb-1.5 block font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted"
                >
                  Title or #Tag
                </label>
                <div className="relative">
                  <Search
                    className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-muted"
                    aria-hidden="true"
                  />
                  <input
                    id="library-search-input"
                    type="search"
                    value={filters.query}
                    onChange={(event) =>
                      onChange({ ...filters, query: event.target.value })
                    }
                    aria-describedby="library-search-hint"
                    placeholder="Search title, or #tag (e.g. #british)..."
                    className="w-full rounded-full border border-ink/25 bg-paper py-2 pl-9 pr-3 text-xs text-ink placeholder:text-ink-muted/70 focus:border-ginger focus:outline-none"
                  />
                </div>
                <p
                  id="library-search-hint"
                  className="mt-1.5 text-[11px] text-ink-muted"
                >
                  Plain text searches titles, <code>#tag</code> matches exact
                  tags, and both can be combined (e.g.{' '}
                  <code>coffee #british</code>).
                </p>
              </div>

              {/* Lesson Source: own lessons vs the public catalog */}
              <div>
                <p className="mb-2 font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted">
                  Source
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {OWNERSHIP_OPTIONS.map((option) => {
                    const selected = filters.ownership === option.value
                    return (
                      <button
                        key={option.value}
                        type="button"
                        aria-pressed={selected}
                        onClick={() =>
                          onChange({ ...filters, ownership: option.value })
                        }
                        className={cn(
                          'rounded-full border px-3 py-1 font-mono text-[11px] uppercase tracking-wider transition-colors',
                          selected
                            ? 'border-ink bg-ink text-paper-soft'
                            : 'border-line bg-paper text-ink-muted hover:border-ink/40 hover:text-ink',
                        )}
                      >
                        {option.label}
                      </button>
                    )
                  })}
                </div>
              </div>

              {/* Collection Scope */}
              <div>
                <p className="mb-2 font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted">
                  Collection
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {VISIBILITY_OPTIONS.map((option) => {
                    const selected = filters.visibility === option.value
                    return (
                      <button
                        key={option.value}
                        type="button"
                        onClick={() =>
                          onChange({ ...filters, visibility: option.value })
                        }
                        className={cn(
                          'rounded-full border px-3 py-1 font-mono text-[11px] uppercase tracking-wider transition-colors',
                          selected
                            ? 'border-ink bg-ink text-paper-soft'
                            : 'border-line bg-paper text-ink-muted hover:border-ink/40 hover:text-ink',
                        )}
                      >
                        {option.label}
                      </button>
                    )
                  })}
                </div>
              </div>

              {/* CEFR Level */}
              <div>
                <p className="mb-2 font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted">
                  Level
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {ALL_LEVELS.map((level) => {
                    const selected = filters.levels.includes(level)
                    return (
                      <button
                        key={level}
                        type="button"
                        aria-pressed={selected}
                        onClick={() => toggleLevel(level)}
                        className={cn(
                          'rounded-full border px-3 py-1 font-mono text-[11px] font-bold uppercase tracking-wider transition-colors',
                          selected
                            ? 'border-ginger-deep bg-ginger text-paper-soft'
                            : 'border-line bg-paper text-ink-muted hover:border-ink/40 hover:text-ink',
                        )}
                      >
                        {level}
                      </button>
                    )
                  })}
                </div>
              </div>

              {/* Source Kind */}
              <div>
                <p className="mb-2 font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted">
                  Media Source
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {SOURCE_OPTIONS.map((option) => {
                    const selected = filters.sourceKind === option.value
                    return (
                      <button
                        key={option.value}
                        type="button"
                        onClick={() =>
                          onChange({ ...filters, sourceKind: option.value })
                        }
                        className={cn(
                          'rounded-full border px-3 py-1 font-mono text-[11px] uppercase tracking-wider transition-colors',
                          selected
                            ? 'border-ink bg-ink text-paper-soft'
                            : 'border-line bg-paper text-ink-muted hover:border-ink/40 hover:text-ink',
                        )}
                      >
                        {option.label}
                      </button>
                    )
                  })}
                </div>
              </div>

              {/* Sort Order */}
              <div>
                <label
                  htmlFor="library-sort-select"
                  className="mb-1.5 block font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted"
                >
                  Sort By
                </label>
                <select
                  id="library-sort-select"
                  value={filters.sortBy}
                  onChange={(event) =>
                    onChange({
                      ...filters,
                      sortBy: event.target.value as LibrarySortOption,
                    })
                  }
                  className="w-full rounded-full border border-ink/25 bg-paper px-3.5 py-2 font-mono text-xs text-ink focus:border-ginger focus:outline-none"
                >
                  <option value={LIBRARY_SORT_OPTIONS.NEWEST}>
                    Newest first
                  </option>
                  <option value={LIBRARY_SORT_OPTIONS.SHORTEST}>
                    Shortest duration
                  </option>
                  <option value={LIBRARY_SORT_OPTIONS.LONGEST}>
                    Longest duration
                  </option>
                </select>
              </div>
            </div>

            {/* Footer Actions */}
            <div className="relative z-10 flex items-center justify-between gap-2 border-t border-line/70 px-4 py-3">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => onChange(DEFAULT_LIBRARY_FILTERS)}
              >
                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                Reset
              </Button>
              <Button
                variant="primary"
                size="sm"
                onClick={onClose}
                className="lg:hidden"
              >
                Apply ({resultCount})
              </Button>
            </div>
          </div>
        </div>
      </aside>
    </>
  )
}
