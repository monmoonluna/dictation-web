import { Link } from 'react-router-dom'
import {
  ArrowUpRight,
  Clock,
  FileAudio,
  ListChecks,
  Lock,
  Pencil,
  PlayCircle,
  Podcast,
  Send,
  Trash2,
} from 'lucide-react'
import { PawPrintFillIcon } from '@/components/cat/CatDoodles'
import { ROUTES } from '@/routes/paths'
import {
  LESSON_STATUS,
  LESSON_VISIBILITY,
  MEDIA_SOURCE_KINDS,
  type LessonStatus,
  type LessonSummary,
  type MediaSourceKind,
} from '@/types'
import { formatTimestamp } from '@/utils/format'

export interface LessonCardProps {
  lesson: LessonSummary
  /** Owner-only: backend PATCH /lessons/{id} rejects everyone else. */
  canEdit?: boolean
  /** Owner or admin: visibility changes and deletion. */
  canModerate?: boolean
  isBusy?: boolean
  onEdit?: (lesson: LessonSummary) => void
  onToggleVisibility?: (lesson: LessonSummary) => void
  onDelete?: (lesson: LessonSummary) => void
}

interface PawStampPlacement {
  top: string
  left: string
  rotate: number
  size: number
  opacity: number
  toneClass: string
}

/** Deterministic pseudo-random generator seeded by lesson.id so paw prints look organic yet stay stable across renders */
function getRandomPawPlacements(seedText: string): PawStampPlacement[] {
  let hash = 2166136261
  for (let i = 0; i < seedText.length; i += 1) {
    hash ^= seedText.charCodeAt(i)
    hash = Math.imul(hash, 16777619)
  }

  const nextFloat = () => {
    hash ^= hash << 13
    hash ^= hash >>> 17
    hash ^= hash << 5
    return ((hash >>> 0) % 1000) / 1000
  }

  const count = nextFloat() > 0.45 ? 3 : 2
  const zones = [
    { topMin: 12, topMax: 28, leftMin: 60, leftMax: 80 },
    { topMin: 48, topMax: 72, leftMin: 74, leftMax: 88 },
    { topMin: 60, topMax: 78, leftMin: 6, leftMax: 22 },
    { topMin: 28, topMax: 46, leftMin: 78, leftMax: 90 },
  ]

  const placements: PawStampPlacement[] = []
  const startZone = Math.floor(nextFloat() * zones.length)

  for (let i = 0; i < count; i += 1) {
    const zone = zones[(startZone + i) % zones.length]!
    const top = Math.round(
      zone.topMin + nextFloat() * (zone.topMax - zone.topMin),
    )
    const left = Math.round(
      zone.leftMin + nextFloat() * (zone.leftMax - zone.leftMin),
    )
    const rotate = Math.round(-38 + nextFloat() * 76)
    const size = Math.round(24 + nextFloat() * 14)
    const opacity = Number((0.08 + nextFloat() * 0.08).toFixed(2))
    const toneClass = nextFloat() > 0.45 ? 'text-ginger-deep' : 'text-ink'

    placements.push({
      top: `${top}%`,
      left: `${left}%`,
      rotate,
      size,
      opacity,
      toneClass,
    })
  }

  return placements
}

function SourceBadge({ sourceKind }: { sourceKind: MediaSourceKind }) {
  if (sourceKind === MEDIA_SOURCE_KINDS.YOUTUBE) {
    return (
      <span className="inline-flex items-center gap-1 font-mono text-[10px] uppercase tracking-wider text-ink-muted">
        <PlayCircle className="h-3.5 w-3.5 text-brick" aria-hidden="true" />
        YouTube
      </span>
    )
  }
  if (sourceKind === MEDIA_SOURCE_KINDS.PODCAST) {
    return (
      <span className="inline-flex items-center gap-1 font-mono text-[10px] uppercase tracking-wider text-ink-muted">
        <Podcast className="h-3.5 w-3.5 text-ginger" aria-hidden="true" />
        Podcast
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-1 font-mono text-[10px] uppercase tracking-wider text-ink-muted">
      <FileAudio className="h-3.5 w-3.5 text-moss" aria-hidden="true" />
      Audio
    </span>
  )
}

function StatusBadge({ status }: { status: LessonStatus }) {
  if (status === LESSON_STATUS.READY) {
    return null
  }
  if (status === LESSON_STATUS.FAILED) {
    return (
      <span className="inline-flex items-center rounded-xs border border-rose-300 bg-rose-50 px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase tracking-wider text-rose-700">
        Failed
      </span>
    )
  }
  if (status === LESSON_STATUS.PROCESSING) {
    return (
      <span className="inline-flex items-center rounded-xs border border-amber-300 bg-amber-50 px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase tracking-wider text-amber-800">
        Processing
      </span>
    )
  }
  return (
    <span className="inline-flex items-center rounded-xs border border-line bg-paper-warm px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase tracking-wider text-ink-muted">
      Draft
    </span>
  )
}

export function LessonCard({
  lesson,
  canEdit = false,
  canModerate = false,
  isBusy = false,
  onEdit,
  onToggleVisibility,
  onDelete,
}: LessonCardProps) {
  const pawPrints = getRandomPawPlacements(lesson.id)
  const isAdminModeration = canModerate && !canEdit
  const isPrivate = lesson.visibility === LESSON_VISIBILITY.PRIVATE
  const isReady = lesson.status === LESSON_STATUS.READY
  const visibilityActionLabel = isPrivate ? 'Submit for review' : 'Make private'
  // Domain rule: `publish()` needs a ready lesson, `unpublish()` has no
  // precondition, so only the submit direction is blocked.
  const isVisibilityBlocked = isPrivate && !isReady
  const visibilityActionTitle = isVisibilityBlocked
    ? 'Lesson must be ready before submitting for review'
    : visibilityActionLabel

  return (
    <article className="group relative flex h-full snap-start overflow-hidden rounded-sm border border-ink/25 bg-paper-soft p-1.5 shadow-[0_2px_10px_rgba(36,28,21,0.10)] transition-colors duration-200 hover:border-ink/55 hover:bg-[#faf3e6]">
      {/* Inner Greeting-Card Double Border Frame */}
      <div className="relative flex h-full w-full flex-col justify-between overflow-hidden rounded-[2px] border border-ink/18 px-3.5 py-2.5">
        {/* Deterministic Random Cat Paw Prints Stamped Across the Card */}
        {pawPrints.map((paw, index) => (
          <PawPrintFillIcon
            key={`${lesson.id}-paw-${index}`}
            className={`pointer-events-none absolute select-none transition-transform duration-300 group-hover:scale-110 ${paw.toneClass}`}
            style={{
              top: paw.top,
              left: paw.left,
              width: `${paw.size}px`,
              height: `${paw.size}px`,
              opacity: paw.opacity,
              transform: `rotate(${paw.rotate}deg)`,
            }}
          />
        ))}

        {/* Card Header: Level positioned cleanly on TOP-LEFT so floating Filters never overlaps it */}
        <div className="relative z-10 min-h-0">
          <div className="mb-2 flex flex-wrap items-center gap-2">
            {lesson.level ? (
              <span className="inline-flex items-center rounded-xs border border-ginger-deep/45 bg-paper-warm/90 px-2 py-0.5 font-mono text-[10px] font-bold uppercase tracking-widest text-ginger-deep">
                {lesson.level}
              </span>
            ) : null}
            <StatusBadge status={lesson.status} />
            <SourceBadge sourceKind={lesson.sourceKind} />
            <span className="text-line">·</span>
            <span className="font-mono text-[10px] uppercase tracking-wider text-ink-muted">
              {lesson.visibility === LESSON_VISIBILITY.PRIVATE
                ? 'Personal'
                : lesson.visibility === LESSON_VISIBILITY.PENDING_REVIEW
                  ? 'Pending Review'
                  : 'Public'}
            </span>
          </div>

          <Link
            to={ROUTES.practiceById(lesson.id)}
            className="block focus:outline-none focus-visible:underline"
          >
            <h2 className="line-clamp-2 font-display text-xl font-bold uppercase leading-tight tracking-wide text-ink transition-colors group-hover:text-ginger-deep">
              {lesson.title}
            </h2>
          </Link>

          {lesson.tags.length > 0 ? (
            <div className="mt-2 flex flex-wrap gap-1">
              {lesson.tags.slice(0, 3).map((tag) => (
                <span
                  key={tag}
                  className="rounded-full border border-line/80 bg-paper/80 px-2 py-0.5 font-mono text-[10px] text-ink-muted"
                >
                  #{tag}
                </span>
              ))}
            </div>
          ) : null}
        </div>

        {/* Card Footer */}
        <div className="relative z-10 mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-line/70 pt-2 font-mono text-[11px] text-ink-muted">
          <div className="flex items-center gap-3">
            <span className="inline-flex items-center gap-1">
              <Clock className="h-3.5 w-3.5" aria-hidden="true" />
              {formatTimestamp(lesson.durationSeconds)}
            </span>
            <span className="inline-flex items-center gap-1">
              <ListChecks className="h-3.5 w-3.5" aria-hidden="true" />
              {lesson.sentenceCount}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {canEdit || canModerate ? (
              <div className="flex items-center gap-1">
                {canEdit ? (
                  <button
                    type="button"
                    aria-label="Edit lesson"
                    title="Edit lesson"
                    disabled={isBusy}
                    onClick={() => onEdit?.(lesson)}
                    className="inline-flex h-6 w-6 items-center justify-center rounded-xs border border-line bg-paper/85 text-ink-muted transition-colors hover:border-ink/45 hover:bg-paper-warm hover:text-ink disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    <Pencil className="h-3 w-3" aria-hidden="true" />
                  </button>
                ) : null}
                {canModerate ? (
                  <>
                    <button
                      type="button"
                      aria-label={visibilityActionLabel}
                      title={visibilityActionTitle}
                      disabled={isBusy || isVisibilityBlocked}
                      onClick={() => onToggleVisibility?.(lesson)}
                      className="inline-flex h-6 items-center gap-1 rounded-xs border border-line bg-paper/85 px-1.5 font-mono text-[10px] font-bold uppercase tracking-wider text-ink-muted transition-colors hover:border-ginger-deep/60 hover:bg-paper-warm hover:text-ginger-deep disabled:cursor-not-allowed disabled:opacity-45"
                    >
                      {isPrivate ? (
                        <Send className="h-3 w-3" aria-hidden="true" />
                      ) : (
                        <Lock className="h-3 w-3" aria-hidden="true" />
                      )}
                      <span className="hidden sm:inline">
                        {isPrivate ? 'Submit' : 'Private'}
                      </span>
                    </button>
                    <button
                      type="button"
                      aria-label={
                        isAdminModeration
                          ? 'Delete user lesson (admin)'
                          : 'Delete lesson'
                      }
                      title={
                        isAdminModeration
                          ? "Permanently delete this user's lesson (admin)"
                          : 'Delete lesson'
                      }
                      disabled={isBusy}
                      onClick={() => onDelete?.(lesson)}
                      className={
                        isAdminModeration
                          ? 'inline-flex h-6 items-center gap-1 rounded-xs border border-rose-300/85 bg-rose-50/80 px-1.5 font-mono text-[10px] font-bold uppercase tracking-wider text-rose-700 transition-colors hover:border-rose-400 hover:bg-rose-100 disabled:cursor-not-allowed disabled:opacity-45'
                          : 'inline-flex h-6 w-6 items-center justify-center rounded-xs border border-line bg-paper/85 text-ink-muted transition-colors hover:border-rose-300 hover:bg-rose-50 hover:text-rose-700 disabled:cursor-not-allowed disabled:opacity-45'
                      }
                    >
                      <Trash2 className="h-3 w-3" aria-hidden="true" />
                      {isAdminModeration ? (
                        <span className="hidden sm:inline">Admin delete</span>
                      ) : null}
                    </button>
                  </>
                ) : null}
              </div>
            ) : null}

            <Link
              to={ROUTES.practiceById(lesson.id)}
              className="inline-flex items-center gap-1 font-bold uppercase tracking-wider text-ink transition-colors hover:text-ginger-deep group-hover:text-ginger-deep"
            >
              Open Card
              <ArrowUpRight
                className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5"
                aria-hidden="true"
              />
            </Link>
          </div>
        </div>
      </div>
    </article>
  )
}
