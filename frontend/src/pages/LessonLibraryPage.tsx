import { useEffect, useMemo, useRef, useState } from 'react'
import { PlusCircle, RefreshCw, SlidersHorizontal } from 'lucide-react'
import { Button } from '@/components/common/Button'
import { ButtonLink } from '@/components/common/ButtonLink'
import { EmptyState } from '@/components/common/EmptyState'
import { LoadingState } from '@/components/common/LoadingState'
import {
  countActiveFilters,
  DEFAULT_LIBRARY_FILTERS,
  filterAndSortLessons,
  type LibraryFilters,
} from '@/features/library/filterTypes'
import { LessonCard } from '@/features/library/LessonCard'
import { LibraryFilterSidebar } from '@/features/library/LibraryFilterSidebar'
import { jobProgressSubject, WILDCARD_JOB_ID } from '@/patterns/observer'
import { ApiError } from '@/patterns/proxy'
import { ROUTES } from '@/routes/paths'
import { lessonService } from '@/services'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import type { LessonSummary } from '@/types'
import { cn } from '@/utils/cn'

interface LibraryFetchState {
  key: string
  lessons: LessonSummary[]
  errorMessage: string | null
}

export function LessonLibraryPage() {
  const apiMode = useAppConfigStore((state) => state.apiMode)
  const authScope = useAuthStore((state) =>
    state.isAuthenticated ? (state.user?.id ?? 'authed') : 'guest',
  )
  const [isFilterOpen, setIsFilterOpen] = useState(false)
  const [filters, setFilters] = useState<LibraryFilters>(
    DEFAULT_LIBRARY_FILTERS,
  )
  const [reloadCount, setReloadCount] = useState(0)
  const pendingForceKeyRef = useRef<string | null>(null)
  const [fetchState, setFetchState] = useState<LibraryFetchState>({
    key: '',
    lessons: [],
    errorMessage: null,
  })

  const scopeKey = `${apiMode}:${authScope}`
  const requestKey = `${scopeKey}:${reloadCount}`
  const hasLoadedScope = fetchState.key.startsWith(`${scopeKey}:`)
  const isLoading = !hasLoadedScope

  useEffect(() => {
    return jobProgressSubject.subscribe(WILDCARD_JOB_ID, {
      onProgress: () => {},
      onCompleted: () => {
        setReloadCount((count) => {
          const nextCount = count + 1
          pendingForceKeyRef.current = `${scopeKey}:${nextCount}`
          return nextCount
        })
      },
    })
  }, [scopeKey])

  useEffect(() => {
    let cancelled = false
    const controller = new AbortController()
    const forceRefresh = pendingForceKeyRef.current === requestKey

    lessonService
      .listLessons({
        signal: controller.signal,
        forceRefresh,
      })
      .then((data) => {
        if (!cancelled) {
          if (pendingForceKeyRef.current === requestKey) {
            pendingForceKeyRef.current = null
          }
          setFetchState({
            key: requestKey,
            lessons: data,
            errorMessage: null,
          })
        }
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          if (pendingForceKeyRef.current === requestKey) {
            pendingForceKeyRef.current = null
          }
          setFetchState({
            key: requestKey,
            lessons: [],
            errorMessage:
              error instanceof ApiError
                ? error.message
                : 'Unable to load lessons right now.',
          })
        }
      })

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [requestKey])

  const filteredLessons = useMemo(
    () => filterAndSortLessons(fetchState.lessons, filters),
    [fetchState.lessons, filters],
  )
  const activeFilterCount = useMemo(
    () => countActiveFilters(filters),
    [filters],
  )

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-hidden">
      {/* Fixed Library Header */}
      <div className="flex shrink-0 flex-wrap items-end justify-between gap-4 border-b border-line pb-4">
        <div>
          <h1 className="font-display text-4xl font-bold uppercase tracking-wide text-ink sm:text-5xl">
            Lesson Library
          </h1>
          <p className="mt-1 text-sm text-ink-muted">
            Choose a lesson to start practicing or import your own audio and YouTube links.
          </p>
        </div>

        <ButtonLink to={ROUTES.CREATE_LESSON} variant="primary">
          <PlusCircle className="h-4 w-4" aria-hidden="true" />
          Create Lesson
        </ButtonLink>
      </div>

      {/* Borderless Viewport-locked Workspace:
          container-type:size guarantees 100cqh === exact visible height of scroll box,
          so 2 rows + 1rem gap always equal 100cqh with Row top flush at y = 0 */}
      <div className="relative flex min-h-0 flex-1 items-stretch overflow-hidden">
        <div className="relative min-h-0 min-w-0 flex-1 [container-type:size]">
          {/* Floating Advanced Search Toggle at the top-right corner of the card container */}
          <button
            type="button"
            onClick={() => setIsFilterOpen(true)}
            aria-label="Toggle advanced search"
            aria-expanded={isFilterOpen}
            aria-hidden={isFilterOpen}
            tabIndex={isFilterOpen ? -1 : 0}
            className={cn(
              'absolute right-3 top-3 z-20 inline-flex items-center gap-2 rounded-full border border-ink/30 bg-paper-warm/95 px-3.5 py-2 font-mono text-xs font-bold uppercase tracking-wider text-ink backdrop-blur-xs transition-all duration-200 motion-reduce:transition-none hover:border-ink hover:bg-ink hover:text-paper-soft',
              isFilterOpen
                ? 'pointer-events-none scale-95 opacity-0'
                : 'pointer-events-auto scale-100 opacity-100',
            )}
          >
            <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="hidden sm:inline">Filters</span>
            {activeFilterCount > 0 ? (
              <span className="flex h-4.5 min-w-4.5 items-center justify-center rounded-full bg-ginger px-1 font-mono text-[10px] font-bold text-paper-soft">
                {activeFilterCount}
              </span>
            ) : null}
          </button>

          {isLoading ? (
            <div className="flex h-full w-full items-center justify-center">
              <LoadingState label="Loading dictation lessons..." />
            </div>
          ) : fetchState.errorMessage ? (
            <div className="flex h-full w-full items-center justify-center overflow-y-auto">
              <EmptyState
                title="Could not load lessons"
                description={fetchState.errorMessage}
                action={
                  <Button
                    variant="outline"
                    onClick={() => {
                      pendingForceKeyRef.current = `${apiMode}:${authScope}:${reloadCount + 1}`
                      setReloadCount((count) => count + 1)
                    }}
                  >
                    <RefreshCw className="h-4 w-4" aria-hidden="true" />
                    Retry
                  </Button>
                }
              />
            </div>
          ) : filteredLessons.length > 0 ? (
            <div
              data-testid="library-scroll-container"
              className="h-full w-full snap-y snap-mandatory overflow-y-auto overscroll-y-contain scroll-smooth"
            >
              <div
                data-testid="library-card-grid"
                className={cn(
                  'grid auto-rows-[calc((100cqh-1rem)/2)] gap-4',
                  isFilterOpen ? 'grid-cols-1' : 'grid-cols-1 sm:grid-cols-2',
                )}
              >
                {filteredLessons.map((lesson) => (
                  <LessonCard key={lesson.id} lesson={lesson} />
                ))}
              </div>
            </div>
          ) : (
            <div className="flex h-full w-full items-center justify-center overflow-y-auto">
              <EmptyState
                title="No matching lessons found"
                description="Try clearing a filter or searching with a different keyword."
                action={
                  <Button
                    variant="outline"
                    onClick={() => setFilters(DEFAULT_LIBRARY_FILTERS)}
                  >
                    Reset Filters
                  </Button>
                }
              />
            </div>
          )}
        </div>

        {/* Right Advanced Search Sidebar (top-aligned with Row 1 cards on lg+) */}
        <LibraryFilterSidebar
          isOpen={isFilterOpen}
          filters={filters}
          resultCount={filteredLessons.length}
          totalCount={fetchState.lessons.length}
          onChange={setFilters}
          onClose={() => setIsFilterOpen(false)}
        />
      </div>
    </div>
  )
}
