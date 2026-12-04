import {
  JOB_ERROR_KINDS,
  JOB_STATUS,
  type JobErrorKind,
  type JobProgressEvent,
  type JobStatus,
} from '@/types/job.types'
import type {
  DisconnectFn,
  IJobStreamTransport,
  JobStreamCallbacks,
  JobStreamConnectOptions,
} from './IJobObserver'

export interface MockJobTransportOptions {
  stepIntervalMs?: number
  defaultLessonId?: string
  /** Optional observer hook invoked on every emitted mock step (e.g. MockHttpClient sync). */
  onJobUpdated?: (event: JobProgressEvent) => void
}

interface MockStep {
  status: JobStatus
  progress: number
  message: string
  lessonId?: string
  error?: string | null
  errorKind?: JobErrorKind | null
}

const DEFAULT_STEP_INTERVAL_MS = 1200
const DEFAULT_MOCK_LESSON_ID = 'lesson-01'

function buildSuccessSteps(lessonId: string): MockStep[] {
  return [
    {
      status: JOB_STATUS.PENDING,
      progress: 10,
      message: 'Queued in media processing pipeline...',
    },
    {
      status: JOB_STATUS.DOWNLOADING,
      progress: 30,
      message: 'Fetching audio stream and normalizing to 16kHz mono...',
    },
    {
      status: JOB_STATUS.TRANSCRIBING,
      progress: 65,
      message: 'Transcribing speech with word-level timestamps...',
    },
    {
      status: JOB_STATUS.SEGMENTING,
      progress: 90,
      message: 'Splitting sentences and syncing dictation timestamps...',
    },
    {
      status: JOB_STATUS.DONE,
      progress: 100,
      message: 'Lesson is ready for dictation practice!',
      lessonId,
    },
  ]
}

function buildFailureSteps(errorKind: JobErrorKind): MockStep[] {
  return [
    {
      status: JOB_STATUS.PENDING,
      progress: 10,
      message: 'Queued in media processing pipeline...',
    },
    {
      status: JOB_STATUS.DOWNLOADING,
      progress: 30,
      message: 'Fetching audio stream...',
    },
    {
      status: JOB_STATUS.FAILED,
      progress: 30,
      message: 'Transcription failed.',
      error: 'Simulated failure: unable to transcribe audio source.',
      errorKind,
    },
  ]
}

/**
 * Deterministic mock stream transport for offline development and defense demos.
 * Emits a realistic pipeline sequence and clears all timers upon disconnect.
 */
export class MockJobTransport implements IJobStreamTransport {
  private readonly stepIntervalMs: number
  private readonly defaultLessonId: string
  private readonly onJobUpdated?: (event: JobProgressEvent) => void

  constructor(options?: MockJobTransportOptions) {
    this.stepIntervalMs = options?.stepIntervalMs ?? DEFAULT_STEP_INTERVAL_MS
    this.defaultLessonId = options?.defaultLessonId ?? DEFAULT_MOCK_LESSON_ID
    this.onJobUpdated = options?.onJobUpdated
  }

  public connect(
    jobId: string,
    callbacks: JobStreamCallbacks,
    options?: JobStreamConnectOptions,
  ): DisconnectFn {
    const resolvedLessonId = options?.lessonId || this.defaultLessonId
    const lowerJobId = jobId.toLowerCase()
    const shouldFail = !options?.isRetry && lowerJobId.includes('fail')
    const failureKind = lowerJobId.includes('permanent')
      ? JOB_ERROR_KINDS.PERMANENT
      : JOB_ERROR_KINDS.TRANSIENT
    const steps = shouldFail
      ? buildFailureSteps(failureKind)
      : buildSuccessSteps(resolvedLessonId)

    let disconnected = false
    let stepIndex = 0
    let timerId: ReturnType<typeof setTimeout> | null = null

    const emitNextStep = () => {
      if (disconnected || stepIndex >= steps.length) {
        return
      }

      const step = steps[stepIndex]
      stepIndex += 1

      const event: JobProgressEvent = {
        jobId,
        lessonId: step.lessonId ?? resolvedLessonId,
        status: step.status,
        progress: step.progress,
        message: step.message,
        error: step.error ?? null,
        errorKind: step.errorKind ?? null,
        // Every mock step changes status, so it bumps both counters (section 4.2).
        seq: stepIndex,
        version: stepIndex,
        updatedAt: new Date().toISOString(),
      }

      this.onJobUpdated?.(event)
      callbacks.onEvent(event)

      if (!disconnected && stepIndex < steps.length) {
        timerId = setTimeout(emitNextStep, this.stepIntervalMs)
      } else {
        timerId = null
      }
    }

    callbacks.onConnected?.()
    timerId = setTimeout(emitNextStep, Math.min(100, this.stepIntervalMs))

    return () => {
      disconnected = true
      if (timerId !== null) {
        clearTimeout(timerId)
        timerId = null
      }
    }
  }
}
