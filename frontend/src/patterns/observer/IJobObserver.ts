import type {
  JobProgressEvent,
  JobProgressEventDto,
} from '@/types/job.types'

/**
 * Wildcard channel identifier used by global observers (such as GlobalJobTracker
 * and Toast/Cache observers) to receive progress updates for every tracked job.
 */
export const WILDCARD_JOB_ID = '*'

export type UnsubscribeFn = () => void
export type DisconnectFn = () => void

export interface TrackJobMeta {
  title?: string
  lessonId?: string
  isRetry?: boolean
}

/**
 * Observer contract in Design Pattern #13 (Observer Pattern).
 * Concrete observers implement this interface to react to realtime job updates
 * without coupling to SSE or mock timer transports.
 */
export interface IJobObserver {
  onProgress: (event: JobProgressEvent) => void
  onCompleted?: (event: JobProgressEvent) => void
  onError?: (jobId: string, error: string, event?: JobProgressEvent) => void
  onEvicted?: (jobId: string) => void
}

/**
 * Subject contract in Design Pattern #13 (Observer Pattern).
 */
export interface IJobSubject {
  subscribe(jobId: string, observer: IJobObserver): UnsubscribeFn
  unsubscribe(jobId: string, observer: IJobObserver): void
  startTracking(jobId: string, meta?: TrackJobMeta): void
  stopTracking(jobId: string): void
  cancelJob(jobId: string): void
  evictJob(jobId: string): void
  dismissTerminalJob(jobId: string): void
  reset(): void
  getSnapshot(jobId: string): JobProgressEvent | undefined
  getAllSnapshots(): JobProgressEvent[]
}

export interface JobStreamCallbacks {
  /**
   * Delivers one event. Return `false` when the subscriber dropped it as
   * stale (older `(version, seq)`, contract section 4.2); the transport then
   * keeps the stream open even if that stale event carried a terminal status.
   */
  onEvent: (event: JobProgressEvent) => boolean | void
  onStreamError: (errorMessage: string) => void
  /**
   * Fired each time the transport opens a new stream connection (including
   * reconnects). Per contract section 4.2 the client must then forget the
   * `(version, seq)` pair it holds, because the server starts every
   * connection with a fresh snapshot instead of replaying history.
   */
  onConnected?: () => void
}

export interface JobStreamConnectOptions {
  lessonId?: string
  /** Last known progress (0..100) carried across reconnects / cold restarts. */
  initialProgress?: number
  /** True when re-tracking a previously FAILED job after `POST /jobs/{id}/retry`. */
  isRetry?: boolean
}

/**
 * Transport port isolating event delivery (authenticated fetch-SSE vs Mock simulator)
 * from the Observer Pattern's Subject logic.
 */
export interface IJobStreamTransport {
  connect(
    jobId: string,
    callbacks: JobStreamCallbacks,
    options?: JobStreamConnectOptions,
  ): DisconnectFn
  /** Optional cleanup hook invoked when switching accounts or API modes. */
  reset?(): void
}

function toOrderingNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function clampProgress(value: number): number {
  if (!Number.isFinite(value)) {
    return 0
  }
  return Math.max(0, Math.min(100, Math.round(value)))
}

/**
 * Maps backend `snake_case` SSE payloads (`JobProgressEventDto`) into frontend
 * `camelCase` domain events (`JobProgressEvent`).
 */
export function mapJobProgressDtoToEvent(
  dto: JobProgressEventDto,
): JobProgressEvent {
  return {
    jobId: dto.job_id,
    lessonId: dto.lesson_id,
    status: dto.status,
    progress: clampProgress(dto.progress),
    message: typeof dto.message === 'string' ? dto.message : undefined,
    error: typeof dto.error === 'string' ? dto.error : null,
    errorKind: typeof dto.error_kind === 'string' ? dto.error_kind : null,
    seq: toOrderingNumber(dto.seq),
    version: toOrderingNumber(dto.version),
    updatedAt:
      typeof dto.updated_at === 'string' && dto.updated_at.length > 0
        ? dto.updated_at
        : new Date().toISOString(),
  }
}
