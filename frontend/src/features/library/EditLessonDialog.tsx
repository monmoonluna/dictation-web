import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import { Pencil, X } from 'lucide-react'
import { Button } from '@/components/common/Button'
import type { UpdateLessonInput } from '@/services'
import {
  LESSON_LEVELS,
  type LessonLevel,
  type LessonSummary,
} from '@/types'
import { LESSON_MAX_TAGS, LESSON_TITLE_MAX_LENGTH } from './lessonLimits'

export interface EditLessonDialogProps {
  open: boolean
  lesson: LessonSummary | null
  isSaving?: boolean
  onSave: (input: UpdateLessonInput) => Promise<void> | void
  onCancel: () => void
}

const CEFR_LEVEL_OPTIONS: readonly LessonLevel[] = Object.values(LESSON_LEVELS)

function parseTagsInput(raw: string): string[] {
  const seen = new Set<string>()
  const tags: string[] = []
  for (const segment of raw.split(',')) {
    const cleaned = segment.trim().replace(/^#+/, '').trim()
    if (!cleaned) {
      continue
    }
    const key = cleaned.toLowerCase()
    if (seen.has(key)) {
      continue
    }
    seen.add(key)
    tags.push(cleaned)
  }
  return tags
}

interface EditLessonFormProps {
  lesson: LessonSummary
  isSaving: boolean
  onSave: (input: UpdateLessonInput) => Promise<void> | void
  onCancel: () => void
}

function EditLessonForm({
  lesson,
  isSaving,
  onSave,
  onCancel,
}: EditLessonFormProps) {
  const headingId = useId()
  const titleInputId = useId()
  const levelSelectId = useId()
  const tagsInputId = useId()
  const titleInputRef = useRef<HTMLInputElement | null>(null)
  const onCancelRef = useRef(onCancel)
  const isSavingRef = useRef(isSaving)

  const [title, setTitle] = useState(lesson.title)
  const [level, setLevel] = useState<LessonLevel | ''>(lesson.level ?? '')
  const [tagsText, setTagsText] = useState(lesson.tags.join(', '))
  const [validationError, setValidationError] = useState<string | null>(null)

  useEffect(() => {
    onCancelRef.current = onCancel
  }, [onCancel])

  useEffect(() => {
    isSavingRef.current = isSaving
  }, [isSaving])

  useEffect(() => {
    const previousFocus =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null
    titleInputRef.current?.focus()

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !isSavingRef.current) {
        event.preventDefault()
        onCancelRef.current()
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      if (previousFocus && previousFocus.isConnected) {
        previousFocus.focus()
      }
    }
  }, [])

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const trimmedTitle = title.trim()
    if (!trimmedTitle) {
      setValidationError('Lesson title is required.')
      titleInputRef.current?.focus()
      return
    }
    if (trimmedTitle.length > LESSON_TITLE_MAX_LENGTH) {
      setValidationError(
        `Lesson title must be at most ${LESSON_TITLE_MAX_LENGTH} characters.`,
      )
      titleInputRef.current?.focus()
      return
    }
    const tags = parseTagsInput(tagsText)
    if (tags.length > LESSON_MAX_TAGS) {
      setValidationError(
        `A lesson can have at most ${LESSON_MAX_TAGS} tags (you entered ${tags.length}).`,
      )
      return
    }
    setValidationError(null)
    void onSave({
      title: trimmedTitle,
      level: level === '' ? null : level,
      tags,
    })
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/35 px-4 backdrop-blur-[1px]"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !isSaving) {
          onCancel()
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={headingId}
        className="w-full max-w-md rounded-sm border border-ink/25 bg-paper-soft p-5 text-left shadow-[0_18px_36px_-12px_rgba(36,28,21,0.38)]"
      >
        <div className="flex items-start justify-between gap-3 border-b border-line pb-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-ginger-deep/35 bg-paper-warm text-ginger-deep">
              <Pencil className="h-4 w-4" aria-hidden="true" />
            </div>
            <div>
              <h2
                id={headingId}
                className="font-display text-xl font-bold uppercase tracking-wide text-ink"
              >
                Edit Lesson
              </h2>
              <p className="font-mono text-[11px] text-ink-muted">
                Update title, CEFR level, and discovery tags.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onCancel}
            disabled={isSaving}
            aria-label="Close edit dialog"
            className="rounded-xs p-1 text-ink-muted transition-colors hover:bg-paper-warm hover:text-ink disabled:cursor-not-allowed disabled:opacity-50"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4" noValidate>
          <div className="space-y-1.5">
            <label
              htmlFor={titleInputId}
              className="block font-mono text-xs font-bold uppercase tracking-wider text-ink"
            >
              Lesson Title
            </label>
            <input
              ref={titleInputRef}
              id={titleInputId}
              type="text"
              required
              maxLength={LESSON_TITLE_MAX_LENGTH}
              disabled={isSaving}
              value={title}
              onChange={(event) => {
                setTitle(event.target.value)
                if (validationError) {
                  setValidationError(null)
                }
              }}
              placeholder="e.g., Daily Standup Phrases"
              className="w-full rounded-sm border border-ink/25 bg-paper px-3 py-2 text-sm text-ink placeholder:text-ink-muted/60 focus:border-ginger-deep focus:outline-none disabled:opacity-60"
            />
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor={levelSelectId}
              className="block font-mono text-xs font-bold uppercase tracking-wider text-ink"
            >
              CEFR Level
            </label>
            <select
              id={levelSelectId}
              disabled={isSaving}
              value={level}
              onChange={(event) =>
                setLevel(event.target.value as LessonLevel | '')
              }
              className="w-full rounded-sm border border-ink/25 bg-paper px-3 py-2 font-mono text-xs text-ink focus:border-ginger-deep focus:outline-none disabled:opacity-60"
            >
              <option value="">None</option>
              {CEFR_LEVEL_OPTIONS.map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor={tagsInputId}
              className="block font-mono text-xs font-bold uppercase tracking-wider text-ink"
            >
              Tags
            </label>
            <input
              id={tagsInputId}
              type="text"
              disabled={isSaving}
              value={tagsText}
              onChange={(event) => {
                setTagsText(event.target.value)
                if (validationError) {
                  setValidationError(null)
                }
              }}
              placeholder="workplace, tech, speaking"
              className="w-full rounded-sm border border-ink/25 bg-paper px-3 py-2 text-sm text-ink placeholder:text-ink-muted/60 focus:border-ginger-deep focus:outline-none disabled:opacity-60"
            />
            <p className="font-mono text-[10px] text-ink-muted">
              Separate tags with commas (up to {LESSON_MAX_TAGS}). Duplicates are removed automatically.
            </p>
          </div>

          {validationError ? (
            <p
              role="alert"
              className="rounded-xs border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-800"
            >
              {validationError}
            </p>
          ) : null}

          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line pt-4">
            <Button
              variant="outline"
              size="sm"
              disabled={isSaving}
              onClick={onCancel}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              size="sm"
              isLoading={isSaving}
            >
              Save Changes
            </Button>
          </div>
        </form>
      </div>
    </div>
  )
}

/**
 * Stationery modal dialog for editing lesson metadata (`PATCH /lessons/{id}`).
 */
export function EditLessonDialog({
  open,
  lesson,
  isSaving = false,
  onSave,
  onCancel,
}: EditLessonDialogProps) {
  if (!open || !lesson) {
    return null
  }

  return (
    <EditLessonForm
      key={`${lesson.id}:${lesson.updatedAt ?? ''}`}
      lesson={lesson}
      isSaving={isSaving}
      onSave={onSave}
      onCancel={onCancel}
    />
  )
}
