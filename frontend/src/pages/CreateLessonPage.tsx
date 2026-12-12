import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from 'react'
import {
  AlertCircle,
  CheckCircle2,
  FileAudio,
  Loader2,
  Play,
  RotateCcw,
  Upload,
  Video,
  X,
  XCircle,
} from 'lucide-react'
import { Button } from '@/components/common/Button'
import { ButtonLink } from '@/components/common/ButtonLink'
import { Card } from '@/components/common/Card'
import { API_MODES, env } from '@/config/env'
import { useJobProgress } from '@/hooks/useJobProgress'
import { ApiError } from '@/patterns/proxy'
import { ROUTES } from '@/routes/paths'
import { jobService, LessonSubmissionError } from '@/services'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { useJobStore } from '@/store/jobStore'
import {
  isCancellingJobMessage,
  isJobRetryable,
  JOB_STATUS,
  type JobStatus,
} from '@/types/job.types'
import {
  LESSON_LEVELS,
  MEDIA_SOURCE_KINDS,
  type LessonLevel,
  type MediaSourceKind,
} from '@/types/lesson.types'
import { cn } from '@/utils/cn'

type IngestionTab =
  | typeof MEDIA_SOURCE_KINDS.YOUTUBE
  | typeof MEDIA_SOURCE_KINDS.LOCAL_FILE

const ALLOWED_AUDIO_EXTENSIONS = ['.mp3', '.wav', '.mp4', '.m4a'] as const
const ACCEPTED_AUDIO_EXTENSIONS = ALLOWED_AUDIO_EXTENSIONS.join(',')
const MAX_UPLOAD_SIZE_MB = 50 // Matches backend max_upload_size_mb = 50
const MAX_UPLOAD_SIZE_BYTES = MAX_UPLOAD_SIZE_MB * 1024 * 1024
const SOURCE_TABPANEL_ID = 'lesson-source-tabpanel'

const SOURCE_TABS = [
  {
    id: MEDIA_SOURCE_KINDS.YOUTUBE,
    label: 'YouTube',
    Icon: Video,
  },
  {
    id: MEDIA_SOURCE_KINDS.LOCAL_FILE,
    label: 'Audio File',
    Icon: Upload,
  },
] as const

const PIPELINE_STEPS: Array<{ status: JobStatus; label: string }> = [
  { status: JOB_STATUS.PENDING, label: 'Queued' },
  { status: JOB_STATUS.DOWNLOADING, label: 'Extract Audio' },
  { status: JOB_STATUS.TRANSCRIBING, label: 'Transcribe' },
  { status: JOB_STATUS.SEGMENTING, label: 'Segment' },
  { status: JOB_STATUS.DONE, label: 'Ready' },
]

function isValidHttpUrl(raw: string): boolean {
  try {
    const parsed = new URL(raw)
    return parsed.protocol === 'http:' || parsed.protocol === 'https:'
  } catch {
    return false
  }
}

function validateAudioFile(file: File): string | null {
  if (file.size <= 0) {
    return 'Selected file is empty (0 bytes). Please choose a valid audio or video file.'
  }
  if (file.size > MAX_UPLOAD_SIZE_BYTES) {
    return `File exceeds the ${MAX_UPLOAD_SIZE_MB} MB upload limit. Please choose a smaller audio or video file.`
  }
  const lowerName = file.name.toLowerCase()
  const hasAllowedExt = ALLOWED_AUDIO_EXTENSIONS.some((ext) =>
    lowerName.endsWith(ext),
  )
  if (!hasAllowedExt) {
    return 'Unsupported file format. Please choose an MP3, WAV, MP4, or M4A file.'
  }
  return null
}

function formatLessonCreationError(
  error: unknown,
  sourceKind: MediaSourceKind,
): string {
  if (
    sourceKind === MEDIA_SOURCE_KINDS.LOCAL_FILE &&
    error instanceof ApiError
  ) {
    const trimmedMessage = error.message.trim()
    if (error.status === 415 || error.code === 'UNSUPPORTED_MEDIA_FORMAT') {
      return 'Unsupported file format or invalid file content. Please choose a valid MP3, WAV, MP4, or M4A file.'
    }
    if (error.status === 413 || error.code === 'MEDIA_TOO_LARGE') {
      return `File exceeds the ${MAX_UPLOAD_SIZE_MB} MB upload limit. Please choose a smaller audio or video file.`
    }
    if (error.status === 400) {
      if (error.code === 'INVALID_MEDIA') {
        return 'The uploaded file is empty or invalid. Please check the file and try again.'
      }
      if (error.code === 'INVALID_LESSON') {
        return (
          trimmedMessage ||
          'Invalid lesson metadata. Please check the title and selected fields.'
        )
      }
      return (
        trimmedMessage ||
        'Invalid upload request. Please check your file and lesson details.'
      )
    }
    if (error.status === 422 || error.code === 'VALIDATION_ERROR') {
      return (
        trimmedMessage ||
        'Submitted lesson data is invalid. Please check the title, language, level, or selected file.'
      )
    }
  }
  return error instanceof Error
    ? error.message
    : 'Could not start media processing job.'
}

function getPipelineStepIndex(status: JobStatus, progress: number): number {
  const exactIndex = PIPELINE_STEPS.findIndex((step) => step.status === status)
  if (exactIndex >= 0) {
    return exactIndex
  }
  if (progress >= 80) return 3
  if (progress >= 45) return 2
  if (progress >= 15) return 1
  return 0
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export function CreateLessonPage() {
  const apiMode = useAppConfigStore((state) => state.apiMode)
  const userId = useAuthStore((state) => state.user?.id ?? null)
  const sessionKey = `${apiMode}:${userId ?? 'guest'}`
  const showDebugFailureToggle = env.enableDebug && apiMode === API_MODES.MOCK

  const [sourceTab, setSourceTab] = useState<IngestionTab>(
    MEDIA_SOURCE_KINDS.YOUTUBE,
  )
  const [title, setTitle] = useState('')
  const [youtubeUrl, setYoutubeUrl] = useState('')
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [level, setLevel] = useState<LessonLevel>(LESSON_LEVELS.B1)
  const [language, setLanguage] = useState('en')
  const [simulateFailure, setSimulateFailure] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [activeJobId, setActiveJobId] = useState<string | null>(null)
  /**
   * Lesson saved by `POST /lessons` whose `POST /lessons/{id}/jobs` failed.
   * Retrying resubmits this draft instead of creating a duplicate lesson.
   */
  const [pendingDraft, setPendingDraft] = useState<{
    lessonId: string
    title: string
    message: string
    /** API mode + user the lesson was created under; retry only there. */
    sessionKey: string
  } | null>(null)
  const activeDraft =
    pendingDraft && pendingDraft.sessionKey === sessionKey ? pendingDraft : null
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const audioPreviewRef = useRef<HTMLAudioElement | null>(null)
  const tabRefs = useRef<Record<IngestionTab, HTMLButtonElement | null>>({
    [MEDIA_SOURCE_KINDS.YOUTUBE]: null,
    [MEDIA_SOURCE_KINDS.LOCAL_FILE]: null,
  })

  const clearSelectedFile = () => {
    setSelectedFile(null)
    if (fileInputRef.current) {
      fileInputRef.current.value = ''
    }
  }

  useEffect(() => {
    const audioEl = audioPreviewRef.current
    if (
      sourceTab !== MEDIA_SOURCE_KINDS.LOCAL_FILE ||
      !selectedFile ||
      typeof URL.createObjectURL !== 'function'
    ) {
      if (audioEl) {
        audioEl.removeAttribute('src')
      }
      return
    }

    const objectUrl = URL.createObjectURL(selectedFile)
    if (audioEl) {
      audioEl.setAttribute('src', objectUrl)
    }

    return () => {
      if (audioEl) {
        audioEl.removeAttribute('src')
      }
      if (typeof URL.revokeObjectURL === 'function') {
        URL.revokeObjectURL(objectUrl)
      }
    }
  }, [selectedFile, sourceTab])

  const handleTabKeyDown = (
    event: KeyboardEvent<HTMLButtonElement>,
    currentIndex: number,
  ) => {
    if (isSubmitting) {
      return
    }
    let nextIndex: number | null = null
    if (event.key === 'ArrowDown' || event.key === 'ArrowRight') {
      nextIndex = (currentIndex + 1) % SOURCE_TABS.length
    } else if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') {
      nextIndex = (currentIndex - 1 + SOURCE_TABS.length) % SOURCE_TABS.length
    } else if (event.key === 'Home') {
      nextIndex = 0
    } else if (event.key === 'End') {
      nextIndex = SOURCE_TABS.length - 1
    }

    if (nextIndex === null) {
      return
    }

    event.preventDefault()
    const nextTab = SOURCE_TABS[nextIndex]!
    setSourceTab(nextTab.id)
    setFormError(null)
    tabRefs.current[nextTab.id]?.focus()
  }

  const {
    event: jobEvent,
    isActive,
    isDone,
    isFailed,
    isCancelled,
    cancel,
    retry,
  } = useJobProgress(activeJobId)
  const isStoreCancelling = useJobStore((state) =>
    activeJobId ? Boolean(state.cancellingJobIds[activeJobId]) : false,
  )
  const isRetrying = useJobStore((state) =>
    activeJobId ? Boolean(state.retryingJobIds[activeJobId]) : false,
  )
  const isCancelling =
    isActive &&
    (isStoreCancelling || isCancellingJobMessage(jobEvent?.message))

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (isSubmitting) {
      return
    }
    setFormError(null)

    const trimmedTitle = title.trim()
    if (!trimmedTitle) {
      setFormError('Please enter a lesson title.')
      return
    }

    if (sourceTab === MEDIA_SOURCE_KINDS.YOUTUBE) {
      const trimmedUrl = youtubeUrl.trim()
      if (!trimmedUrl || !isValidHttpUrl(trimmedUrl)) {
        setFormError('Please enter a valid YouTube or media URL (http/https).')
        return
      }
    } else {
      if (!selectedFile) {
        setFormError('Please choose an audio or video file to upload.')
        return
      }
      const fileError = validateAudioFile(selectedFile)
      if (fileError) {
        setFormError(fileError)
        return
      }
    }

    setIsSubmitting(true)
    try {
      const created = await jobService.createIngestionJob({
        title: trimmedTitle,
        sourceKind: sourceTab,
        sourceUrl:
          sourceTab === MEDIA_SOURCE_KINDS.YOUTUBE
            ? youtubeUrl.trim()
            : undefined,
        file:
          sourceTab === MEDIA_SOURCE_KINDS.LOCAL_FILE
            ? (selectedFile ?? undefined)
            : undefined,
        level,
        language,
        simulateFailure: showDebugFailureToggle ? simulateFailure : false,
      })
      setActiveJobId(created.jobId)
      setPendingDraft(null)
      setTitle('')
      setYoutubeUrl('')
      clearSelectedFile()
    } catch (error) {
      if (error instanceof LessonSubmissionError) {
        // The lesson exists now; clear the form so "Start Processing" does not
        // create a duplicate, and offer a resubmit when it can help.
        setTitle('')
        setYoutubeUrl('')
        clearSelectedFile()
        if (error.retryable) {
          setPendingDraft({
            lessonId: error.lessonId,
            title: error.lessonTitle,
            message: error.message,
            sessionKey,
          })
          return
        }
      }
      setFormError(formatLessonCreationError(error, sourceTab))
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleRetryDraft = async () => {
    if (!activeDraft || isSubmitting) {
      return
    }
    setIsSubmitting(true)
    setFormError(null)
    try {
      const created = await jobService.submitLessonForProcessing(
        activeDraft.lessonId,
        activeDraft.title,
      )
      setActiveJobId(created.jobId)
      setPendingDraft(null)
    } catch (error) {
      if (error instanceof LessonSubmissionError && error.retryable) {
        setPendingDraft({ ...activeDraft, message: error.message })
      } else {
        setPendingDraft(null)
        setFormError(
          error instanceof Error
            ? error.message
            : 'Could not start media processing job.',
        )
      }
    } finally {
      setIsSubmitting(false)
    }
  }

  const activeStepIndex = jobEvent
    ? getPipelineStepIndex(jobEvent.status, jobEvent.progress)
    : -1

  return (
    <div className="space-y-5">
      <div className="flex shrink-0 flex-wrap items-end justify-between gap-4 border-b border-line pb-4">
        <div>
          <h1 className="font-display text-4xl font-bold uppercase tracking-wide text-ink sm:text-5xl">
            Create Dictation Lesson
          </h1>
          <p className="mt-1 text-sm text-ink-muted">
            Paste a YouTube link or upload an audio file to automatically
            transcribe and split sentences.
          </p>
        </div>
        <ButtonLink to={ROUTES.LESSONS} variant="outline">
          Back to Library
        </ButtonLink>
      </div>

      <div className="grid gap-6 lg:grid-cols-12">
        <div className="lg:col-span-7">
          {/* Card flush to right edge; swallowtail bookmark ribbons sit above on mobile and overlap top-left on sm+ */}
          <div className="relative">
            <div
              role="tablist"
              aria-label="Media source type"
              className="mb-2 flex items-center gap-2 sm:pointer-events-none sm:absolute sm:-left-1.5 sm:top-4 sm:z-20 sm:mb-0 sm:block sm:h-20 sm:w-44"
            >
              {SOURCE_TABS.map(({ id, label, Icon }, index) => {
                const isSelected = sourceTab === id
                return (
                  <button
                    key={id}
                    ref={(node) => {
                      tabRefs.current[id] = node
                    }}
                    id={`source-tab-${id}`}
                    type="button"
                    role="tab"
                    disabled={isSubmitting}
                    aria-selected={isSelected}
                    aria-controls={SOURCE_TABPANEL_ID}
                    aria-label={label}
                    title={label}
                    tabIndex={isSelected ? 0 : -1}
                    onClick={() => {
                      setSourceTab(id)
                      setFormError(null)
                    }}
                    onKeyDown={(event) => handleTabKeyDown(event, index)}
                    className={cn(
                      'pointer-events-auto relative h-8 rounded-l-xs transition-all duration-300 ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ginger focus-visible:ring-offset-2 focus-visible:ring-offset-paper disabled:cursor-not-allowed disabled:opacity-60 sm:absolute sm:left-0',
                      isSelected ? 'z-20 sm:top-0' : 'z-10 sm:top-9',
                    )}
                  >
                    <span
                      style={{
                        clipPath:
                          'polygon(0 0, 100% 0, calc(100% - 10px) 50%, 100% 100%, 0 100%)',
                      }}
                      className={cn(
                        'flex h-full items-center whitespace-nowrap rounded-l-xs pl-3 font-mono text-[11px] uppercase tracking-wider shadow-[2px_2px_8px_rgba(36,28,21,0.18)] transition-all duration-300 ease-out',
                        isSelected
                          ? 'bg-ginger-deep pr-6 font-bold text-paper-soft'
                          : 'bg-ink/80 pr-4 text-paper-soft/85 hover:bg-ink hover:text-paper-soft',
                      )}
                    >
                      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      <span
                        className={cn(
                          'inline-block overflow-hidden whitespace-nowrap transition-all duration-300 ease-out',
                          isSelected
                            ? 'ml-2 max-w-[110px] opacity-100'
                            : 'ml-0 max-w-0 opacity-0',
                        )}
                      >
                        {label}
                      </span>
                    </span>
                  </button>
                )
              })}
            </div>

            <Card
              title={
                sourceTab === MEDIA_SOURCE_KINDS.YOUTUBE
                  ? 'Import YouTube Lesson'
                  : 'Upload Audio Lesson'
              }
              titleAlign="right"
            >
              <div
                id={SOURCE_TABPANEL_ID}
                role="tabpanel"
                aria-labelledby={`source-tab-${sourceTab}`}
              >
                <form
                  onSubmit={handleSubmit}
                  className="space-y-5 sm:pt-4"
                  noValidate
                >
                  <div className="space-y-1.5">
                    <label
                      htmlFor="lesson-title"
                      className="block font-mono text-xs font-semibold uppercase tracking-wider text-ink"
                    >
                      Lesson Title
                    </label>
                    <input
                      id="lesson-title"
                      type="text"
                      disabled={isSubmitting}
                      value={title}
                      onChange={(e) => setTitle(e.target.value)}
                      placeholder="e.g., BBC 6 Minute English — Coffee Culture"
                      className="w-full rounded-lg border border-line bg-paper-soft px-3.5 py-2.5 text-sm text-ink placeholder:text-ink-muted/60 focus:border-ginger-deep focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
                    />
                  </div>

                  {sourceTab === MEDIA_SOURCE_KINDS.YOUTUBE ? (
                    <div className="space-y-1.5">
                      <label
                        htmlFor="lesson-youtube-url"
                        className="block font-mono text-xs font-semibold uppercase tracking-wider text-ink"
                      >
                        YouTube URL
                      </label>
                      <input
                        id="lesson-youtube-url"
                        type="url"
                        disabled={isSubmitting}
                        value={youtubeUrl}
                        onChange={(e) => setYoutubeUrl(e.target.value)}
                        placeholder="https://www.youtube.com/watch?v=..."
                        className="w-full rounded-lg border border-line bg-paper-soft px-3.5 py-2.5 text-sm text-ink placeholder:text-ink-muted/60 focus:border-ginger-deep focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
                      />
                    </div>
                  ) : (
                    <div className="space-y-2.5">
                      <span className="block font-mono text-xs font-semibold uppercase tracking-wider text-ink">
                        Audio / Video File
                      </span>
                      <label
                        htmlFor="lesson-audio-file"
                        className={cn(
                          'flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-ink/30 bg-paper-warm/40 px-4 py-6 text-center transition-colors hover:border-ginger-deep hover:bg-paper-warm/70 focus-within:border-ginger-deep focus-within:ring-2 focus-within:ring-ginger/40',
                          isSubmitting && 'pointer-events-none opacity-60',
                        )}
                      >
                        <FileAudio
                          className="h-7 w-7 text-ginger-deep"
                          aria-hidden="true"
                        />
                        <span className="text-sm font-medium text-ink">
                          {selectedFile
                            ? 'Click to replace audio file'
                            : 'Click to select MP3, WAV, MP4, or M4A'}
                        </span>
                        <span className="font-mono text-[11px] text-ink-muted">
                          Max {MAX_UPLOAD_SIZE_MB} MB — normalized to 16kHz mono
                          on the background worker
                        </span>
                        <input
                          ref={fileInputRef}
                          id="lesson-audio-file"
                          type="file"
                          disabled={isSubmitting}
                          accept={ACCEPTED_AUDIO_EXTENSIONS}
                          className="sr-only"
                          onChange={(e) => {
                            const file = e.target.files?.[0] ?? null
                            if (!file) {
                              clearSelectedFile()
                              return
                            }
                            const validationError = validateAudioFile(file)
                            if (validationError) {
                              setFormError(validationError)
                              clearSelectedFile()
                              return
                            }
                            setFormError(null)
                            setSelectedFile(file)
                            if (!title.trim()) {
                              setTitle(file.name.replace(/\.[^/.]+$/, ''))
                            }
                          }}
                        />
                      </label>

                      {selectedFile ? (
                        <div className="space-y-2 rounded-lg border border-ink/20 bg-paper-warm/60 p-3">
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex min-w-0 items-center gap-2">
                              <FileAudio
                                className="h-4 w-4 shrink-0 text-ginger-deep"
                                aria-hidden="true"
                              />
                              <span className="truncate text-xs font-semibold text-ink">
                                {selectedFile.name}
                              </span>
                              <span className="shrink-0 font-mono text-[10px] text-ink-muted">
                                ({formatFileSize(selectedFile.size)})
                              </span>
                            </div>
                            <button
                              type="button"
                              disabled={isSubmitting}
                              onClick={clearSelectedFile}
                              aria-label="Remove selected audio file"
                              className="rounded p-1 text-ink-muted transition-colors hover:bg-ink/5 hover:text-ink disabled:cursor-not-allowed disabled:opacity-50"
                            >
                              <X className="h-3.5 w-3.5" aria-hidden="true" />
                            </button>
                          </div>

                          {typeof URL.createObjectURL === 'function' ? (
                            <audio
                              ref={audioPreviewRef}
                              controls
                              aria-label="Selected audio preview"
                              className="h-9 w-full"
                            />
                          ) : null}
                        </div>
                      ) : null}
                    </div>
                  )}

                  <div className="grid gap-4 sm:grid-cols-2">
                    <div className="space-y-1.5">
                      <label
                        htmlFor="lesson-level"
                        className="block font-mono text-xs font-semibold uppercase tracking-wider text-ink"
                      >
                        Level
                      </label>
                      <select
                        id="lesson-level"
                        disabled={isSubmitting}
                        value={level}
                        onChange={(e) =>
                          setLevel(e.target.value as LessonLevel)
                        }
                        className="w-full rounded-lg border border-line bg-paper-soft px-3 py-2.5 text-sm text-ink focus:border-ginger-deep focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
                      >
                        {Object.values(LESSON_LEVELS).map((item) => (
                          <option key={item} value={item}>
                            {item}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="space-y-1.5">
                      <label
                        htmlFor="lesson-language"
                        className="block font-mono text-xs font-semibold uppercase tracking-wider text-ink"
                      >
                        Language
                      </label>
                      <select
                        id="lesson-language"
                        disabled={isSubmitting}
                        value={language}
                        onChange={(e) => setLanguage(e.target.value)}
                        className="w-full rounded-lg border border-line bg-paper-soft px-3 py-2.5 text-sm text-ink focus:border-ginger-deep focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
                      >
                        <option value="en">English (Auto)</option>
                        <option value="en-US">English (US)</option>
                        <option value="en-GB">English (UK)</option>
                      </select>
                    </div>
                  </div>

                  {showDebugFailureToggle ? (
                    <label className="flex items-center gap-2 text-xs text-ink-muted">
                      <input
                        type="checkbox"
                        disabled={isSubmitting}
                        checked={simulateFailure}
                        onChange={(e) => setSimulateFailure(e.target.checked)}
                        className="h-3.5 w-3.5 accent-ginger-deep disabled:cursor-not-allowed disabled:opacity-60"
                      />
                      <span className="font-mono">
                        Debug: Simulate pipeline failure (Mock Mode)
                      </span>
                    </label>
                  ) : null}

                  {formError ? (
                    <div
                      role="alert"
                      className="flex items-start gap-2 rounded-lg border border-rose-300 bg-rose-50/90 px-3.5 py-2.5 text-xs text-rose-800"
                    >
                      <AlertCircle
                        className="mt-0.5 h-4 w-4 shrink-0"
                        aria-hidden="true"
                      />
                      <span>{formError}</span>
                    </div>
                  ) : null}

                  {activeDraft ? (
                    <div
                      role="status"
                      className="space-y-2 rounded-lg border border-amber-300 bg-amber-50/90 px-3.5 py-2.5 text-xs text-amber-900"
                    >
                      <p>{activeDraft.message}</p>
                      <div className="flex flex-wrap gap-2">
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          disabled={isSubmitting}
                          onClick={() => void handleRetryDraft()}
                        >
                          Retry processing this draft
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          disabled={isSubmitting}
                          onClick={() => setPendingDraft(null)}
                        >
                          Dismiss
                        </Button>
                      </div>
                    </div>
                  ) : null}

                  <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                    <span className="font-mono text-[11px] text-ink-muted">
                      Runs asynchronously — safe to leave this page
                    </span>
                    <Button type="submit" disabled={isSubmitting} withPaw>
                      {isSubmitting ? (
                        <>
                          <Loader2
                            className="h-4 w-4 animate-spin"
                            aria-hidden="true"
                          />
                          <span>Submitting...</span>
                        </>
                      ) : (
                        <span>Start Processing</span>
                      )}
                    </Button>
                  </div>
                </form>
              </div>
            </Card>
          </div>
        </div>

        <div className="lg:col-span-5">
          <Card title="Live Pipeline Status">
            {!jobEvent ? (
              <div className="space-y-3 rounded-lg border border-dashed border-line bg-paper-warm/40 p-5 text-center">
                <p className="font-mono text-xs uppercase tracking-wider text-ink-muted">
                  No active job selected
                </p>
                <p className="text-xs text-ink-muted">
                  Submit a YouTube link or audio file on the left to observe
                  realtime pipeline updates from{' '}
                  <code className="rounded bg-ink/5 px-1 py-0.5 font-mono text-[11px]">
                    PENDING
                  </code>{' '}
                  to{' '}
                  <code className="rounded bg-ink/5 px-1 py-0.5 font-mono text-[11px]">
                    DONE
                  </code>
                  .
                </p>
              </div>
            ) : (
              <div className="space-y-4">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-semibold text-ink">
                      {jobEvent.title || jobEvent.jobId}
                    </p>
                    <p className="mt-0.5 font-mono text-[11px] text-ink-muted">
                      ID: {jobEvent.jobId}
                    </p>
                  </div>
                  <span
                    className={cn(
                      'shrink-0 rounded-full px-2.5 py-0.5 font-mono text-[10px] font-bold uppercase tracking-wider',
                      isDone && 'bg-emerald-100 text-emerald-800',
                      isFailed && 'bg-rose-100 text-rose-800',
                      isCancelled && 'bg-ink/10 text-ink-muted',
                      isActive && 'bg-amber-100 text-amber-900',
                    )}
                  >
                    {isCancelling ? 'CANCELLING' : jobEvent.status}
                  </span>
                </div>

                <div className="space-y-1.5">
                  <div className="flex items-center justify-between font-mono text-xs">
                    <span className="text-ink-muted">
                      {isCancelling
                        ? 'Cancelling...'
                        : jobEvent.message || 'Processing...'}
                    </span>
                    <span className="font-bold text-ink">
                      {jobEvent.progress}%
                    </span>
                  </div>
                  <div
                    role="progressbar"
                    aria-label="Lesson processing progress"
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={jobEvent.progress}
                    className="h-2 overflow-hidden rounded-full bg-ink/10"
                  >
                    <div
                      className={cn(
                        'h-full rounded-full transition-all duration-300',
                        isDone && 'bg-emerald-600',
                        isFailed && 'bg-rose-600',
                        isCancelled && 'bg-ink-muted',
                        isActive && 'bg-ginger-deep',
                      )}
                      style={{ width: `${jobEvent.progress}%` }}
                    />
                  </div>
                </div>

                <ol className="grid grid-cols-2 gap-1.5 pt-1 sm:grid-cols-5 sm:gap-1">
                  {PIPELINE_STEPS.map((step, index) => {
                    const isHaltedHere =
                      (isFailed || isCancelled) && index === activeStepIndex
                    const reached =
                      isDone ||
                      (activeStepIndex >= 0 && index <= activeStepIndex)
                    return (
                      <li
                        key={step.status}
                        data-step-state={
                          isHaltedHere
                            ? isFailed
                              ? 'failed'
                              : 'cancelled'
                            : reached
                              ? 'reached'
                              : 'pending'
                        }
                        className={cn(
                          'rounded border px-1.5 py-1 text-center font-mono text-[10px]',
                          isHaltedHere && isFailed
                            ? 'border-rose-400 bg-rose-50 font-semibold text-rose-800'
                            : isHaltedHere && isCancelled
                              ? 'border-ink/30 bg-ink/10 font-semibold text-ink-muted'
                              : reached
                                ? 'border-ginger/40 bg-paper-warm font-semibold text-ink'
                                : 'border-line/70 bg-paper-soft/60 text-ink-muted/70',
                        )}
                      >
                        {step.label}
                      </li>
                    )
                  })}
                </ol>

                {isFailed && jobEvent.error ? (
                  <div className="flex items-start gap-2 rounded-lg border border-rose-300 bg-rose-50/90 p-3 text-xs text-rose-800">
                    <AlertCircle
                      className="mt-0.5 h-4 w-4 shrink-0"
                      aria-hidden="true"
                    />
                    <span>{jobEvent.error}</span>
                  </div>
                ) : null}

                {isCancelled ? (
                  <div className="flex items-center gap-2 rounded-lg border border-line bg-paper-warm/70 p-3 text-xs text-ink-muted">
                    <XCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>Processing was cancelled.</span>
                  </div>
                ) : null}

                {isDone ? (
                  <div className="flex items-center gap-2 rounded-lg border border-emerald-300 bg-emerald-50/90 p-3 text-xs text-emerald-900">
                    <CheckCircle2
                      className="h-4 w-4 shrink-0"
                      aria-hidden="true"
                    />
                    <span>
                      Lesson ready! Library cache has been refreshed
                      automatically.
                    </span>
                  </div>
                ) : null}

                <div className="flex flex-wrap items-center gap-2 pt-1">
                  {isActive ? (
                    <>
                      <ButtonLink
                        to={ROUTES.LESSONS}
                        variant="outline"
                        size="sm"
                      >
                        Browse Library While Waiting
                      </ButtonLink>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={isCancelling}
                        onClick={() => void cancel().catch(() => {})}
                      >
                        {isCancelling ? 'Cancelling...' : 'Cancel Job'}
                      </Button>
                    </>
                  ) : null}

                  {isJobRetryable(jobEvent) ? (
                    <Button
                      type="button"
                      variant="primary"
                      size="sm"
                      disabled={isRetrying}
                      onClick={() => void retry().catch(() => {})}
                    >
                      <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{isRetrying ? 'Retrying...' : 'Retry Job'}</span>
                    </Button>
                  ) : null}

                  {isDone ? (
                    <ButtonLink
                      to={
                        jobEvent.lessonId
                          ? ROUTES.practiceById(jobEvent.lessonId)
                          : ROUTES.LESSONS
                      }
                      variant="primary"
                      size="sm"
                      withPaw
                    >
                      <Play className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>
                        {jobEvent.lessonId ? 'Practice Now' : 'Open Library'}
                      </span>
                    </ButtonLink>
                  ) : null}
                </div>
              </div>
            )}
          </Card>
        </div>
      </div>
    </div>
  )
}
