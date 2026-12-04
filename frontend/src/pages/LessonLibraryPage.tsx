import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { PlusCircle, RefreshCw, SlidersHorizontal } from 'lucide-react'
import { Button } from '@/components/common/Button'
import { ButtonLink } from '@/components/common/ButtonLink'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { EmptyState } from '@/components/common/EmptyState'
import { LoadingState } from '@/components/common/LoadingState'
import { EditLessonDialog } from '@/features/library/EditLessonDialog'
import {
  countActiveFilters,
  DEFAULT_LIBRARY_FILTERS,
  filterAndSortLessons,
  LIBRARY_OWNERSHIP,
  parseLibrarySearchQuery,
  type LibraryFilters,
} from '@/features/library/filterTypes'
import { LessonCard } from '@/features/library/LessonCard'
import { LibraryFilterSidebar } from '@/features/library/LibraryFilterSidebar'
import { jobProgressSubject, WILDCARD_JOB_ID } from '@/patterns/observer'
import { ApiError } from '@/patterns/proxy'
import { ROUTES } from '@/routes/paths'
import {
  lessonService,
  MAX_LIBRARY_PAGES,
  MAX_SEARCH_QUERY_LENGTH,
  type UpdateLessonInput,
} from '@/services'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { TOAST_VARIANTS, useToastStore } from '@/store/toastStore'
import {
  LESSON_VISIBILITY,
  USER_ROLES,
  type LessonDetail,
  type LessonSummary,
} from '@/types'
import { cn } from '@/utils/cn'

interface LibraryFetchState {
  key: string
  lessons: LessonSummary[]
  truncated: boolean
  truncatedOwn: boolean
  truncatedPublic: boolean
  errorMessage: string | null
}

interface ReloadState {
  count: number
  forceKey: string
}

function getActionErrorToast(
  error: unknown,
  fallbackTitle: string,
): { title: string; description: string } {
  if (error instanceof ApiError) {
    switch (error.code) {
      case 'FORBIDDEN':
        return {
          title: 'Permission denied',
          description: 'You do not have permission to modify this lesson.',
        }
      case 'INVALID_TOKEN':
      case 'SESSION_EXPIRED':
        return {
          title: 'Sign in required',
          description: 'Please sign in again to manage your lessons.',
        }
      case 'INVALID_LESSON':
      case 'DOMAIN_ERROR':
        return {
          title: 'Action not allowed',
          description:
            error.message ||
            'Only ready lessons can be submitted for review.',
        }
      case 'LESSON_NOT_FOUND':
        return {
          title: 'Lesson not found',
          description:
            'This lesson no longer exists. Refreshing your library.',
        }
      default:
        return {
          title: fallbackTitle,
          description: error.message || 'Please try again in a moment.',
        }
    }
  }
  return {
    title: fallbackTitle,
    description: 'Please try again in a moment.',
  }
}

function mergeUpdatedLesson(
  existing: LessonSummary,
  updated: LessonDetail,
): LessonSummary {
  return {
    ...existing,
    title: updated.title,
    level: updated.level,
    visibility: updated.visibility,
    status: updated.status,
    tags: updated.tags,
    durationSeconds: updated.durationSeconds,
    sentenceCount: updated.sentenceCount,
    updatedAt: updated.updatedAt,
  }
}

function toServerQueryKey(rawQuery: string): string {
  if (!rawQuery) {
    return ''
  }
  const parsed = parseLibrarySearchQuery(rawQuery)
  if (!parsed.q && parsed.tags.length === 0) {
    return ''
  }
  return JSON.stringify([parsed.q ?? '', parsed.tags])
}

export function LessonLibraryPage() {
  const apiMode = useAppConfigStore((state) => state.apiMode)
  const user = useAuthStore((state) => state.user)
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated)
  const authScope = useAuthStore((state) =>
    state.isAuthenticated ? (state.user?.id ?? 'authed') : 'guest',
  )
  const [isFilterOpen, setIsFilterOpen] = useState(false)
  const [filters, setFilters] = useState<LibraryFilters>(
    DEFAULT_LIBRARY_FILTERS,
  )
  const [reloadState, setReloadState] = useState<ReloadState>({
    count: 0,
    forceKey: '',
  })
  const loadedQueryRef = useRef<string | null>(null)
  const [fetchState, setFetchState] = useState<LibraryFetchState>({
    key: '',
    lessons: [],
    truncated: false,
    truncatedOwn: false,
    truncatedPublic: false,
    errorMessage: null,
  })
  const [editingLesson, setEditingLesson] = useState<LessonSummary | null>(null)
  const [isSavingEdit, setIsSavingEdit] = useState(false)
  const [deletingLesson, setDeletingLesson] = useState<LessonSummary | null>(
    null,
  )
  const [busyLessonIds, setBusyLessonIds] = useState<Record<string, boolean>>(
    {},
  )

  const includePublic = filters.ownership !== LIBRARY_OWNERSHIP.MINE
  const normalizedSearch = filters.query
    .trim()
    .slice(0, MAX_SEARCH_QUERY_LENGTH)
    .trim()
  const [debouncedSearch, setDebouncedSearch] = useState(normalizedSearch)

  useEffect(() => {
    if (normalizedSearch === debouncedSearch) {
      return
    }
    const delayMs = normalizedSearch.length === 0 ? 0 : 250
    const timer = window.setTimeout(() => {
      setDebouncedSearch(normalizedSearch)
    }, delayMs)
    return () => {
      window.clearTimeout(timer)
    }
  }, [normalizedSearch, debouncedSearch])

  const effectiveDebouncedSearch =
    normalizedSearch.length === 0 ? '' : debouncedSearch
  const currentServerQueryKey = useMemo(
    () => toServerQueryKey(normalizedSearch),
    [normalizedSearch],
  )
  const serverQueryKey = useMemo(
    () => toServerQueryKey(effectiveDebouncedSearch),
    [effectiveDebouncedSearch],
  )
  const serverSearchParams = useMemo(() => {
    if (!serverQueryKey) {
      return { q: undefined, tags: undefined }
    }
    const [q, tags] = JSON.parse(serverQueryKey) as [string, string[]]
    return {
      q: q.length > 0 ? q : undefined,
      tags: tags.length > 0 ? tags : undefined,
    }
  }, [serverQueryKey])

  const scopeKey = `${apiMode}:${authScope}`
  const catalogKey = `${scopeKey}:${includePublic ? 'all' : 'mine'}`
  const queryKey = `${catalogKey}:${serverQueryKey}`
  const requestKey = `${queryKey}:${reloadState.count}`
  const forceRefresh = reloadState.forceKey === requestKey
  const isPending = fetchState.key !== requestKey
  const hasLoadedLessonsForCatalog =
    fetchState.key.startsWith(`${catalogKey}:`) &&
    fetchState.errorMessage === null
  const isLoading = isPending && !hasLoadedLessonsForCatalog

  const handleFiltersChange = useCallback(
    (next: LibraryFilters) => {
      const nextIncludePublic = next.ownership !== LIBRARY_OWNERSHIP.MINE
      if (nextIncludePublic !== includePublic) {
        setReloadState((prev) =>
          prev.forceKey ? { ...prev, forceKey: '' } : prev,
        )
      }
      setFilters(next)
    },
    [includePublic],
  )

  const setLessonBusy = useCallback((lessonId: string, busy: boolean) => {
    setBusyLessonIds((prev) => {
      if (busy) {
        return { ...prev, [lessonId]: true }
      }
      if (!prev[lessonId]) {
        return prev
      }
      const next = { ...prev }
      delete next[lessonId]
      return next
    })
  }, [])

  const triggerForcedReload = useCallback(() => {
    setReloadState((prev) => {
      const nextCount = prev.count + 1
      return {
        count: nextCount,
        forceKey: `${queryKey}:${nextCount}`,
      }
    })
  }, [queryKey])

  useEffect(() => {
    return jobProgressSubject.subscribe(WILDCARD_JOB_ID, {
      onProgress: () => {},
      onCompleted: () => {
        triggerForcedReload()
      },
      onError: () => {
        triggerForcedReload()
      },
    })
  }, [triggerForcedReload])

  useEffect(() => {
    // Both /lessons and /lessons/public require a bearer token.
    if (!isAuthenticated) {
      return
    }

    let cancelled = false
    const controller = new AbortController()

    lessonService
      .listLibraryLessons({
        signal: controller.signal,
        forceRefresh,
        includePublic,
        q: serverSearchParams.q,
        tags: serverSearchParams.tags,
      })
      .then((result) => {
        if (!cancelled) {
          loadedQueryRef.current = queryKey
          setFetchState({
            key: requestKey,
            lessons: result.lessons,
            truncated: result.truncated,
            truncatedOwn: result.truncatedOwn,
            truncatedPublic: result.truncatedPublic,
            errorMessage: null,
          })
        }
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          const message =
            error instanceof ApiError
              ? error.message
              : 'Unable to load lessons right now.'

          if (loadedQueryRef.current === queryKey) {
            setFetchState((prev) => ({
              ...prev,
              key: requestKey,
              errorMessage: null,
            }))
            useToastStore.getState().pushToast({
              title: 'Could not refresh lessons',
              description: message,
              variant: TOAST_VARIANTS.WARNING,
            })
            return
          }

          loadedQueryRef.current = null
          setFetchState({
            key: requestKey,
            lessons: [],
            truncated: false,
            truncatedOwn: false,
            truncatedPublic: false,
            errorMessage: message,
          })
        }
      })

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [
    requestKey,
    forceRefresh,
    includePublic,
    serverSearchParams,
    queryKey,
    isAuthenticated,
  ])

  const handleSaveEdit = useCallback(
    async (input: UpdateLessonInput) => {
      if (!editingLesson || isSavingEdit) {
        return
      }
      const targetId = editingLesson.id
      setIsSavingEdit(true)
      setLessonBusy(targetId, true)
      try {
        const updated = await lessonService.updateLesson(targetId, input)
        setFetchState((prev) => ({
          ...prev,
          lessons: prev.lessons.map((item) =>
            item.id === targetId ? mergeUpdatedLesson(item, updated) : item,
          ),
        }))
        setEditingLesson(null)
        // A reload that started before this edit must not overwrite it:
        // re-keying the request cancels the in-flight one.
        triggerForcedReload()
        useToastStore.getState().pushToast({
          title: 'Lesson updated',
          description: `"${updated.title}" has been saved.`,
          variant: TOAST_VARIANTS.SUCCESS,
        })
      } catch (error: unknown) {
        const toast = getActionErrorToast(error, 'Could not update lesson')
        useToastStore.getState().pushToast({
          ...toast,
          variant: TOAST_VARIANTS.ERROR,
        })
        if (error instanceof ApiError && error.code === 'LESSON_NOT_FOUND') {
          setEditingLesson(null)
          triggerForcedReload()
        }
      } finally {
        setIsSavingEdit(false)
        setLessonBusy(targetId, false)
      }
    },
    [editingLesson, isSavingEdit, setLessonBusy, triggerForcedReload],
  )

  const handleToggleVisibility = useCallback(
    async (lesson: LessonSummary) => {
      const targetVisibility =
        lesson.visibility === LESSON_VISIBILITY.PRIVATE
          ? LESSON_VISIBILITY.PENDING_REVIEW
          : LESSON_VISIBILITY.PRIVATE
      setLessonBusy(lesson.id, true)
      try {
        const updated = await lessonService.setLessonVisibility(
          lesson.id,
          targetVisibility,
        )
        // The library lists own lessons + public ones, so a non-public lesson
        // owned by someone else (admin moderation) leaves the caller's view.
        const isOwner = Boolean(user && lesson.ownerId === user.id)
        const leavesView =
          !isOwner && updated.visibility !== LESSON_VISIBILITY.PUBLIC
        setFetchState((prev) => ({
          ...prev,
          lessons: leavesView
            ? prev.lessons.filter((item) => item.id !== lesson.id)
            : prev.lessons.map((item) =>
                item.id === lesson.id ? mergeUpdatedLesson(item, updated) : item,
              ),
        }))
        triggerForcedReload()
        useToastStore.getState().pushToast({
          title:
            targetVisibility === LESSON_VISIBILITY.PENDING_REVIEW
              ? 'Submitted for review'
              : 'Lesson set to private',
          description:
            targetVisibility === LESSON_VISIBILITY.PENDING_REVIEW
              ? `"${updated.title}" is now pending admin review.`
              : isOwner
                ? `"${updated.title}" is now visible only to you.`
                : `"${updated.title}" was removed from the public catalog.`,
          variant: TOAST_VARIANTS.SUCCESS,
        })
      } catch (error: unknown) {
        const toast = getActionErrorToast(
          error,
          'Could not update lesson visibility',
        )
        useToastStore.getState().pushToast({
          ...toast,
          variant: TOAST_VARIANTS.ERROR,
        })
        if (error instanceof ApiError && error.code === 'LESSON_NOT_FOUND') {
          triggerForcedReload()
        }
      } finally {
        setLessonBusy(lesson.id, false)
      }
    },
    [setLessonBusy, triggerForcedReload, user],
  )

  // Mirrors backend lesson use cases: PATCH is owner-only, while
  // visibility changes and deletion also accept admins.
  const isLessonOwner = useCallback(
    (lesson: LessonSummary) => Boolean(user && lesson.ownerId === user.id),
    [user],
  )
  const canModerateLesson = useCallback(
    (lesson: LessonSummary) =>
      isLessonOwner(lesson) || user?.role === USER_ROLES.ADMIN,
    [isLessonOwner, user],
  )

  const handleConfirmDelete = useCallback(async () => {
    if (!deletingLesson) {
      return
    }
    const target = deletingLesson
    if (busyLessonIds[target.id]) {
      return
    }
    const isOwner = isLessonOwner(target)
    setLessonBusy(target.id, true)
    try {
      await lessonService.deleteLesson(target.id)
      setFetchState((prev) => ({
        ...prev,
        lessons: prev.lessons.filter((item) => item.id !== target.id),
      }))
      setDeletingLesson(null)
      triggerForcedReload()
      useToastStore.getState().pushToast({
        title: isOwner ? 'Lesson deleted' : 'User lesson deleted',
        description: isOwner
          ? `"${target.title}" was removed from your library.`
          : `"${target.title}" was permanently deleted from the platform.`,
        variant: TOAST_VARIANTS.SUCCESS,
      })
    } catch (error: unknown) {
      const toast = getActionErrorToast(error, 'Could not delete lesson')
      useToastStore.getState().pushToast({
        ...toast,
        variant: TOAST_VARIANTS.ERROR,
      })
      if (error instanceof ApiError && error.code === 'LESSON_NOT_FOUND') {
        setDeletingLesson(null)
        triggerForcedReload()
      }
    } finally {
      setLessonBusy(target.id, false)
    }
  }, [
    busyLessonIds,
    deletingLesson,
    isLessonOwner,
    setLessonBusy,
    triggerForcedReload,
  ])

  const isServerSearchSynced =
    fetchState.key === requestKey &&
    currentServerQueryKey === serverQueryKey
  const isSearchQueryPending =
    currentServerQueryKey.length > 0 &&
    (!fetchState.key.startsWith(`${queryKey}:`) ||
      currentServerQueryKey !== serverQueryKey)

  const filteredLessons = useMemo(
    () =>
      filterAndSortLessons(
        fetchState.lessons,
        filters.query === normalizedSearch
          ? filters
          : { ...filters, query: normalizedSearch },
        user?.id ?? null,
        {
          serverSynced: isServerSearchSynced,
        },
      ),
    [fetchState.lessons, filters, normalizedSearch, isServerSearchSynced, user],
  )
  const activeFilterCount = useMemo(
    () => countActiveFilters(filters),
    [filters],
  )

  const showOwnTruncation =
    filters.ownership !== LIBRARY_OWNERSHIP.COMMUNITY && fetchState.truncatedOwn
  const showPublicTruncation = fetchState.truncatedPublic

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

      {isAuthenticated &&
      hasLoadedLessonsForCatalog &&
      (showOwnTruncation || showPublicTruncation) ? (
        <div
          role="status"
          data-testid="library-truncated-notice"
          className="shrink-0 rounded-sm border border-ochre/45 bg-ochre/12 px-3.5 py-2 font-mono text-xs text-ink"
        >
          {showOwnTruncation && showPublicTruncation ? (
            <>
              Showing the first {fetchState.lessons.length} loaded lessons
              (capped at {MAX_LIBRARY_PAGES} pages per list). Both your lessons
              and the public catalog have older items beyond this limit — use
              Search to locate older lessons.
            </>
          ) : showPublicTruncation ? (
            <>
              Showing the first {fetchState.lessons.length} loaded lessons
              (capped at {MAX_LIBRARY_PAGES} pages per list). Older public
              catalog items beyond this limit are not loaded; use Search or
              switch to <strong>My Lessons</strong> to browse only your own
              lessons.
            </>
          ) : (
            <>
              Showing the first {fetchState.lessons.length} loaded lessons
              (capped at {MAX_LIBRARY_PAGES} pages). Older items from your own
              lessons beyond this limit are not loaded; use Search to locate
              them.
            </>
          )}
        </div>
      ) : null}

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

          {!isAuthenticated ? (
            <div className="flex h-full w-full items-center justify-center overflow-y-auto">
              <EmptyState
                title="Sign in to browse lessons"
                description="Your lessons and the public catalog are available after you sign in."
                action={
                  <ButtonLink to={ROUTES.LOGIN} variant="primary">
                    Sign in
                  </ButtonLink>
                }
              />
            </div>
          ) : isLoading ? (
            <div className="flex h-full w-full items-center justify-center">
              <LoadingState label="Loading dictation lessons..." />
            </div>
          ) : fetchState.errorMessage ? (
            <div className="flex h-full w-full items-center justify-center overflow-y-auto">
              <EmptyState
                title="Could not load lessons"
                description={fetchState.errorMessage}
                action={
                  <Button variant="outline" onClick={triggerForcedReload}>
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
                  <LessonCard
                    key={lesson.id}
                    lesson={lesson}
                    canEdit={isLessonOwner(lesson)}
                    canModerate={canModerateLesson(lesson)}
                    isBusy={Boolean(busyLessonIds[lesson.id])}
                    onEdit={setEditingLesson}
                    onToggleVisibility={handleToggleVisibility}
                    onDelete={setDeletingLesson}
                  />
                ))}
              </div>
            </div>
          ) : !isServerSearchSynced ? (
            <div className="flex h-full w-full items-center justify-center">
              <LoadingState
                label={
                  isSearchQueryPending
                    ? 'Searching lessons...'
                    : 'Updating lessons...'
                }
              />
            </div>
          ) : (
            <div className="flex h-full w-full items-center justify-center overflow-y-auto">
              <EmptyState
                title="No matching lessons found"
                description="Try clearing a filter or searching with a different keyword."
                action={
                  <Button
                    variant="outline"
                    onClick={() => handleFiltersChange(DEFAULT_LIBRARY_FILTERS)}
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
          onChange={handleFiltersChange}
          onClose={() => setIsFilterOpen(false)}
        />
      </div>

      <EditLessonDialog
        open={editingLesson !== null}
        lesson={editingLesson}
        isSaving={isSavingEdit}
        onSave={handleSaveEdit}
        onCancel={() => {
          if (!isSavingEdit) {
            setEditingLesson(null)
          }
        }}
      />

      <ConfirmDialog
        open={deletingLesson !== null}
        title={
          deletingLesson && !isLessonOwner(deletingLesson)
            ? 'Permanently Delete User Lesson?'
            : 'Delete Lesson?'
        }
        description={
          deletingLesson
            ? isLessonOwner(deletingLesson)
              ? `Are you sure you want to delete "${deletingLesson.title}"? This action cannot be undone.`
              : `You are about to permanently delete another user's lesson "${deletingLesson.title}" for its owner and all learners. This action cannot be undone.`
            : ''
        }
        confirmLabel={
          deletingLesson && !isLessonOwner(deletingLesson)
            ? 'Delete Permanently'
            : 'Delete'
        }
        cancelLabel="Cancel"
        onConfirm={() => {
          void handleConfirmDelete()
        }}
        onCancel={() => {
          if (deletingLesson && !busyLessonIds[deletingLesson.id]) {
            setDeletingLesson(null)
          }
        }}
      />
    </div>
  )
}
