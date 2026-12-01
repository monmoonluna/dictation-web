import { useRef, useState, type FormEvent } from 'react'
import {
  AlertCircle,
  CheckCircle2,
  FileAudio,
  Loader2,
  Play,
  Upload,
  Video,
  XCircle,
} from 'lucide-react'
import { Button } from '@/components/common/Button'
import { ButtonLink } from '@/components/common/ButtonLink'
import { Card } from '@/components/common/Card'
import { env } from '@/config/env'
import { useJobProgress } from '@/hooks/useJobProgress'
import { ROUTES } from '@/routes/paths'
import { jobService } from '@/services'
import { useJobStore } from '@/store/jobStore'
import { JOB_STATUS, type JobStatus } from '@/types/job.types'
import {
  LESSON_LEVELS,
  MEDIA_SOURCE_KINDS,
  type LessonLevel,
} from '@/types/lesson.types'
import { cn } from '@/utils/cn'

type IngestionTab =
  | typeof MEDIA_SOURCE_KINDS.YOUTUBE
  | typeof MEDIA_SOURCE_KINDS.LOCAL_FILE

const ACCEPTED_AUDIO_EXTENSIONS = '.mp3,.wav,.mp4,.m4a'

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

export function CreateLessonPage() {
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
  const fileInputRef = useRef<HTMLInputElement | null>(null)

  const {
    event: jobEvent,
    isActive,
    isDone,
    isFailed,
    isCancelled,
    cancel,
  } = useJobProgress(activeJobId)
  const isCancelling = useJobStore((state) =>
    activeJobId ? Boolean(state.cancellingJobIds[activeJobId]) : false,
  )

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
    } else if (!selectedFile) {
      setFormError('Please choose an audio or video file to upload.')
      return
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
        simulateFailure: env.enableDebug ? simulateFailure : false,
      })
      setActiveJobId(created.jobId)
      setTitle('')
      setYoutubeUrl('')
      setSelectedFile(null)
      if (fileInputRef.current) {
        fileInputRef.current.value = ''
      }
    } catch (error) {
      setFormError(
        error instanceof Error
          ? error.message
          : 'Could not start media processing job.',
      )
    } finally {
      setIsSubmitting(false)
    }
  }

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
          <Card
            title="Add YouTube URL or Audio File"
            description="Supports MP3, WAV, MP4, M4A uploads and captioned YouTube links with live processing progress."
          >
            <form onSubmit={handleSubmit} className="space-y-5" noValidate>
              <div
                role="tablist"
                aria-label="Media source type"
                className="grid grid-cols-2 gap-2 rounded-lg border border-line bg-paper-warm/70 p-1"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={sourceTab === MEDIA_SOURCE_KINDS.YOUTUBE}
                  onClick={() => {
                    setSourceTab(MEDIA_SOURCE_KINDS.YOUTUBE)
                    setFormError(null)
                  }}
                  className={cn(
                    'flex items-center justify-center gap-2 rounded-md px-3 py-2 font-mono text-xs uppercase tracking-wider transition-colors',
                    sourceTab === MEDIA_SOURCE_KINDS.YOUTUBE
                      ? 'bg-paper-soft font-bold text-ginger-deep shadow-xs'
                      : 'text-ink-muted hover:text-ink',
                  )}
                >
                  <Video className="h-4 w-4" aria-hidden="true" />
                  <span>YouTube Link</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={sourceTab === MEDIA_SOURCE_KINDS.LOCAL_FILE}
                  onClick={() => {
                    setSourceTab(MEDIA_SOURCE_KINDS.LOCAL_FILE)
                    setFormError(null)
                  }}
                  className={cn(
                    'flex items-center justify-center gap-2 rounded-md px-3 py-2 font-mono text-xs uppercase tracking-wider transition-colors',
                    sourceTab === MEDIA_SOURCE_KINDS.LOCAL_FILE
                      ? 'bg-paper-soft font-bold text-ginger-deep shadow-xs'
                      : 'text-ink-muted hover:text-ink',
                  )}
                >
                  <Upload className="h-4 w-4" aria-hidden="true" />
                  <span>Audio File</span>
                </button>
              </div>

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
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="e.g., BBC 6 Minute English — Coffee Culture"
                  className="w-full rounded-lg border border-line bg-paper-soft px-3.5 py-2.5 text-sm text-ink placeholder:text-ink-muted/60 focus:border-ginger-deep focus:outline-none"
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
                    value={youtubeUrl}
                    onChange={(e) => setYoutubeUrl(e.target.value)}
                    placeholder="https://www.youtube.com/watch?v=..."
                    className="w-full rounded-lg border border-line bg-paper-soft px-3.5 py-2.5 text-sm text-ink placeholder:text-ink-muted/60 focus:border-ginger-deep focus:outline-none"
                  />
                </div>
              ) : (
                <div className="space-y-1.5">
                  <span className="block font-mono text-xs font-semibold uppercase tracking-wider text-ink">
                    Audio / Video File
                  </span>
                  <label
                    htmlFor="lesson-audio-file"
                    className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-ink/30 bg-paper-warm/40 px-4 py-6 text-center transition-colors hover:border-ginger-deep hover:bg-paper-warm/70"
                  >
                    <FileAudio
                      className="h-7 w-7 text-ginger-deep"
                      aria-hidden="true"
                    />
                    <span className="text-sm font-medium text-ink">
                      {selectedFile
                        ? selectedFile.name
                        : 'Click to select MP3, WAV, MP4, or M4A'}
                    </span>
                    <span className="font-mono text-[11px] text-ink-muted">
                      Normalized to 16kHz mono on the background worker
                    </span>
                    <input
                      ref={fileInputRef}
                      id="lesson-audio-file"
                      type="file"
                      accept={ACCEPTED_AUDIO_EXTENSIONS}
                      className="sr-only"
                      onChange={(e) => {
                        const file = e.target.files?.[0] ?? null
                        setSelectedFile(file)
                        if (file && !title.trim()) {
                          setTitle(file.name.replace(/\.[^/.]+$/, ''))
                        }
                      }}
                    />
                  </label>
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
                    value={level}
                    onChange={(e) => setLevel(e.target.value as LessonLevel)}
                    className="w-full rounded-lg border border-line bg-paper-soft px-3 py-2.5 text-sm text-ink focus:border-ginger-deep focus:outline-none"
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
                    value={language}
                    onChange={(e) => setLanguage(e.target.value)}
                    className="w-full rounded-lg border border-line bg-paper-soft px-3 py-2.5 text-sm text-ink focus:border-ginger-deep focus:outline-none"
                  >
                    <option value="en">English (Auto)</option>
                    <option value="en-US">English (US)</option>
                    <option value="en-GB">English (UK)</option>
                  </select>
                </div>
              </div>

              {env.enableDebug ? (
                <label className="flex items-center gap-2 text-xs text-ink-muted">
                  <input
                    type="checkbox"
                    checked={simulateFailure}
                    onChange={(e) => setSimulateFailure(e.target.checked)}
                    className="h-3.5 w-3.5 accent-ginger-deep"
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

              <div className="flex flex-wrap items-center justify-between gap-3 pt-1 ">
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
          </Card>
        </div>

        <div className="lg:col-span-5">
          <Card
            title="Live Pipeline Status"
            description="Follow realtime transcription progress here, or keep browsing while the floating tracker runs in the corner."
          >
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
                    {jobEvent.status}
                  </span>
                </div>

                <div className="space-y-1.5">
                  <div className="flex items-center justify-between font-mono text-xs">
                    <span className="text-ink-muted">
                      {jobEvent.message || 'Processing...'}
                    </span>
                    <span className="font-bold text-ink">
                      {jobEvent.progress}%
                    </span>
                  </div>
                  <div className="h-2 overflow-hidden rounded-full bg-ink/10">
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

                <ol className="grid grid-cols-5 gap-1 pt-1">
                  {PIPELINE_STEPS.map((step, index) => {
                    const currentIndex = PIPELINE_STEPS.findIndex(
                      (s) => s.status === jobEvent.status,
                    )
                    const reached =
                      isDone || (currentIndex >= 0 && index <= currentIndex)
                    return (
                      <li
                        key={step.status}
                        className={cn(
                          'rounded border px-1.5 py-1 text-center font-mono text-[10px]',
                          reached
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
