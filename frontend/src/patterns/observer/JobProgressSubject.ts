import { API_MODES, type ApiMode } from '@/config/env'
import {
  isTerminalJobStatus,
  JOB_STATUS,
  type JobProgressEvent,
} from '@/types/job.types'
import {
  WILDCARD_JOB_ID,
  type DisconnectFn,
  type IJobObserver,
  type IJobStreamTransport,
  type IJobSubject,
  type TrackJobMeta,
  type UnsubscribeFn,
} from './IJobObserver'

export interface JobProgressSubjectDependencies {
  realTransport: IJobStreamTransport
  mockTransport: IJobStreamTransport
  getApiMode: () => ApiMode
  onObserverError?: (error: unknown) => void
  maxRetainedSnapshots?: number
}

const DEFAULT_MAX_RETAINED_SNAPSHOTS = 24

/**
 * Concrete Subject in Design Pattern #13 (Observer Pattern).
 *
 * Manages per-job and wildcard ('*') observers, routes events from the active
 * stream transport (authenticated fetch-SSE or Mock), isolates observer errors,
 * guards against stale/duplicate callbacks, and cleans up streams automatically
 * once a job reaches a terminal state.
 */
export class JobProgressSubject implements IJobSubject {
  private readonly realTransport: IJobStreamTransport
  private readonly mockTransport: IJobStreamTransport
  private readonly getApiMode: () => ApiMode
  private readonly onObserverError?: (error: unknown) => void
  private readonly maxRetainedSnapshots: number

  /** Observers grouped by jobId (or WILDCARD_JOB_ID = '*' for global observers) */
  private readonly observersByJob = new Map<string, Set<IJobObserver>>()
  /** Active stream disconnect functions keyed by jobId */
  private readonly activeStreams = new Map<string, DisconnectFn>()
  /** Latest known event snapshot keyed by jobId */
  private readonly snapshots = new Map<string, JobProgressEvent>()
  /** Preserved human-readable job titles keyed by jobId */
  private readonly titlesByJob = new Map<string, string>()
  /** Preserved associated lesson IDs keyed by jobId */
  private readonly lessonIdsByJob = new Map<string, string>()
  /** Monotonic per-job connection epoch preventing stale callbacks after close/reset */
  private readonly connectionEpochs = new Map<string, number>()
  /**
   * `(version, seq)` of the last applied server event per job (contract
   * section 4.2). Cleared whenever a new stream connection opens.
   */
  private readonly orderingByJob = new Map<
    string,
    { version: number; seq: number | null }
  >()

  constructor(deps: JobProgressSubjectDependencies) {
    this.realTransport = deps.realTransport
    this.mockTransport = deps.mockTransport
    this.getApiMode = deps.getApiMode
    this.onObserverError = deps.onObserverError
    this.maxRetainedSnapshots = Math.max(
      1,
      deps.maxRetainedSnapshots ?? DEFAULT_MAX_RETAINED_SNAPSHOTS,
    )
  }

  /**
   * Registers an observer for `jobId` (or `WILDCARD_JOB_ID` = '*') and returns
   * an idempotent unsubscribe closure for clean teardown (e.g., React `useEffect`).
   */
  public subscribe(jobId: string, observer: IJobObserver): UnsubscribeFn {
    let channel = this.observersByJob.get(jobId)
    if (!channel) {
      channel = new Set<IJobObserver>()
      this.observersByJob.set(jobId, channel)
    }
    channel.add(observer)
    return () => this.unsubscribe(jobId, observer)
  }

  /**
   * Removes an observer from `jobId` and prunes empty channel Sets to prevent leaks.
   */
  public unsubscribe(jobId: string, observer: IJobObserver): void {
    const channel = this.observersByJob.get(jobId)
    if (!channel) {
      return
    }
    channel.delete(observer)
    if (channel.size === 0) {
      this.observersByJob.delete(jobId)
    }
  }

  /**
   * Starts tracking `jobId` via the active transport (`realTransport` or `mockTransport`).
   * Idempotent for already-active or already-DONE jobs, and safe against synchronous
   * terminal emissions, re-entrant evictions, and synchronous transport exceptions.
   */
  public startTracking(jobId: string, meta?: TrackJobMeta): void {
    if (meta?.title) {
      this.titlesByJob.set(jobId, meta.title)
    }
    if (meta?.lessonId) {
      this.lessonIdsByJob.set(jobId, meta.lessonId)
    }
    if (this.activeStreams.has(jobId)) {
      return
    }
    if (this.snapshots.get(jobId)?.status === JOB_STATUS.DONE) {
      return
    }

    const priorSnapshot = this.snapshots.get(jobId)
    const isRetry =
      Boolean(meta?.isRetry) || priorSnapshot?.status === JOB_STATUS.FAILED
    const priorProgress = isRetry ? undefined : priorSnapshot?.progress
    const epoch = (this.connectionEpochs.get(jobId) ?? 0) + 1
    this.connectionEpochs.set(jobId, epoch)
    this.orderingByJob.delete(jobId)

    const initialEvent: JobProgressEvent = {
      jobId,
      lessonId: this.lessonIdsByJob.get(jobId) ?? '',
      progress: 0,
      status: JOB_STATUS.PENDING,
      title: this.titlesByJob.get(jobId),
      message: 'Starting media job...',
      error: null,
      errorKind: null,
      updatedAt: new Date().toISOString(),
    }
    this.handleIncomingEvent(initialEvent, { allowRestart: true })

    if (!this.snapshots.has(jobId) || this.connectionEpochs.get(jobId) !== epoch) {
      return
    }

    const transport =
      this.getApiMode() === API_MODES.REAL
        ? this.realTransport
        : this.mockTransport

    let connectionClosed = false
    const isStaleConnection = () =>
      connectionClosed || this.connectionEpochs.get(jobId) !== epoch

    let rawDisconnect: DisconnectFn
    try {
      rawDisconnect = transport.connect(
        jobId,
        {
          onEvent: (event) => {
            if (isStaleConnection()) {
              return
            }
            return this.handleIncomingEvent(event)
          },
          onConnected: () => {
            if (isStaleConnection()) {
              return
            }
            this.orderingByJob.delete(jobId)
          },
          onStreamError: (errorMessage) => {
            if (isStaleConnection()) {
              return
            }
            const failedEvent: JobProgressEvent = {
              jobId,
              lessonId:
                this.snapshots.get(jobId)?.lessonId ??
                this.lessonIdsByJob.get(jobId) ??
                '',
              progress: this.snapshots.get(jobId)?.progress ?? 0,
              status: JOB_STATUS.FAILED,
              title: this.titlesByJob.get(jobId),
              message: 'Job failed.',
              error: errorMessage,
              errorKind: null,
              updatedAt: new Date().toISOString(),
            }
            this.handleIncomingEvent(failedEvent)
          },
        },
        {
          lessonId: this.lessonIdsByJob.get(jobId),
          ...(priorProgress && priorProgress > 0
            ? { initialProgress: priorProgress }
            : {}),
          ...(isRetry ? { isRetry: true } : {}),
        },
      )
    } catch (error) {
      connectionClosed = true
      const message =
        error instanceof Error
          ? error.message
          : 'Unable to start job progress stream.'
      this.handleIncomingEvent({
        jobId,
        lessonId: this.lessonIdsByJob.get(jobId) ?? '',
        progress: this.snapshots.get(jobId)?.progress ?? 0,
        status: JOB_STATUS.FAILED,
        title: this.titlesByJob.get(jobId),
        message: 'Job failed.',
        error: message,
        errorKind: null,
        updatedAt: new Date().toISOString(),
      })
      return
    }

    const guardedDisconnect: DisconnectFn = () => {
      if (connectionClosed) {
        return
      }
      connectionClosed = true
      rawDisconnect()
    }

    const latest = this.snapshots.get(jobId)
    if (
      !latest ||
      isTerminalJobStatus(latest.status) ||
      this.connectionEpochs.get(jobId) !== epoch
    ) {
      guardedDisconnect()
    } else {
      this.activeStreams.set(jobId, guardedDisconnect)
    }
  }

  /**
   * Detaches and closes the active stream for `jobId` (delete-before-invoke for re-entrancy safety).
   */
  public stopTracking(jobId: string): void {
    this.connectionEpochs.set(jobId, (this.connectionEpochs.get(jobId) ?? 0) + 1)
    const disconnect = this.activeStreams.get(jobId)
    if (!disconnect) {
      return
    }
    this.activeStreams.delete(jobId)
    disconnect()
  }

  /**
   * Cancels an in-progress job. No-ops if the job is unknown or already terminal.
   */
  public cancelJob(jobId: string): void {
    const current = this.snapshots.get(jobId)
    if (!current && !this.activeStreams.has(jobId)) {
      return
    }
    if (current && isTerminalJobStatus(current.status)) {
      return
    }

    this.stopTracking(jobId)
    const cancelledEvent: JobProgressEvent = {
      jobId,
      lessonId: current?.lessonId ?? this.lessonIdsByJob.get(jobId) ?? '',
      progress: current?.progress ?? 0,
      status: JOB_STATUS.CANCELLED,
      title: this.titlesByJob.get(jobId) ?? current?.title,
      message: 'Job was cancelled by user.',
      error: 'Job was cancelled by user.',
      errorKind: null,
      updatedAt: new Date().toISOString(),
    }
    this.handleIncomingEvent(cancelledEvent)
  }

  public getSnapshot(jobId: string): JobProgressEvent | undefined {
    return this.snapshots.get(jobId)
  }

  public getAllSnapshots(): JobProgressEvent[] {
    return Array.from(this.snapshots.values())
  }

  /**
   * Removes cached metadata for a dismissed terminal job when no per-job observer
   * is actively displaying it (prevents unbounded Map growth in long sessions).
   */
  public dismissTerminalJob(jobId: string): void {
    const current = this.snapshots.get(jobId)
    if (!current || !isTerminalJobStatus(current.status)) {
      return
    }
    const perJobObservers = this.observersByJob.get(jobId)
    if (perJobObservers && perJobObservers.size > 0) {
      return
    }
    this.forgetJobMetadata(jobId)
  }

  /**
   * Disconnects any active stream and removes cached metadata for a single job,
   * notifying per-job observers via `onEvicted` so hooks re-read `null`.
   */
  public evictJob(jobId: string): void {
    this.stopTracking(jobId)
    this.forgetJobMetadata(jobId)

    const perJobObservers = this.observersByJob.get(jobId)
    if (!perJobObservers || perJobObservers.size === 0) {
      return
    }
    new Set(perJobObservers).forEach((observer) => {
      try {
        observer.onEvicted?.(jobId)
      } catch (error) {
        this.onObserverError?.(error)
      }
    })
  }

  /**
   * Stops every active stream and clears all job snapshots/metadata (used on
   * logout, account switch, or API mode toggle to prevent cross-session leaks).
   */
  public reset(): void {
    const activeIds = Array.from(this.activeStreams.keys())
    activeIds.forEach((jobId) => {
      try {
        this.stopTracking(jobId)
      } catch (error) {
        this.onObserverError?.(error)
      }
    })

    const clearedJobIds = Array.from(this.snapshots.keys())
    this.snapshots.clear()
    this.titlesByJob.clear()
    this.lessonIdsByJob.clear()
    this.connectionEpochs.clear()
    this.orderingByJob.clear()
    this.realTransport.reset?.()
    this.mockTransport.reset?.()

    clearedJobIds.forEach((jobId) => {
      const perJobObservers = this.observersByJob.get(jobId)
      if (!perJobObservers || perJobObservers.size === 0) {
        return
      }
      new Set(perJobObservers).forEach((observer) => {
        try {
          observer.onEvicted?.(jobId)
        } catch (error) {
          this.onObserverError?.(error)
        }
      })
    })
  }

  private pruneExcessTerminalSnapshots(): void {
    if (this.snapshots.size <= this.maxRetainedSnapshots) {
      return
    }
    for (const [id, snapshot] of this.snapshots) {
      if (this.snapshots.size <= this.maxRetainedSnapshots) {
        break
      }
      if (!isTerminalJobStatus(snapshot.status)) {
        continue
      }
      const perJobObservers = this.observersByJob.get(id)
      if (perJobObservers && perJobObservers.size > 0) {
        continue
      }
      this.forgetJobMetadata(id)
    }
  }

  private forgetJobMetadata(jobId: string): void {
    this.snapshots.delete(jobId)
    this.titlesByJob.delete(jobId)
    this.lessonIdsByJob.delete(jobId)
    this.connectionEpochs.delete(jobId)
    this.orderingByJob.delete(jobId)
  }

  /**
   * Contract section 4.2: compare `version` first, then `seq`; apply only an
   * event whose pair is strictly greater than the one currently shown.
   * Events without a `version` (locally synthesized, or a backend that does
   * not send it yet) are applied in arrival order; when `seq` is missing on
   * either side, events of the same `version` are applied in arrival order.
   */
  private isNewerThanApplied(event: JobProgressEvent): boolean {
    if (event.version == null) {
      return true
    }
    const applied = this.orderingByJob.get(event.jobId)
    if (!applied) {
      return true
    }
    if (event.version !== applied.version) {
      return event.version > applied.version
    }
    if (event.seq == null || applied.seq == null) {
      return true
    }
    return event.seq > applied.seq
  }

  /**
   * Central notification pipeline: ignores late updates to already-terminal jobs,
   * normalizes title & lessonId, closes streams on terminal status, and notifies
   * per-job + wildcard observers with error isolation. Returns `false` when
   * the event was dropped (late update to a terminal job, or stale ordering).
   */
  protected handleIncomingEvent(
    event: JobProgressEvent,
    options?: { allowRestart?: boolean },
  ): boolean {
    const existing = this.snapshots.get(event.jobId)
    if (
      !options?.allowRestart &&
      existing &&
      isTerminalJobStatus(existing.status)
    ) {
      return false
    }
    if (!options?.allowRestart && !this.isNewerThanApplied(event)) {
      return false
    }
    if (event.version != null) {
      this.orderingByJob.set(event.jobId, {
        version: event.version,
        seq: event.seq ?? null,
      })
    }

    const resolvedTitle = event.title ?? this.titlesByJob.get(event.jobId)
    if (resolvedTitle) {
      this.titlesByJob.set(event.jobId, resolvedTitle)
    }
    const resolvedLessonId =
      event.lessonId || this.lessonIdsByJob.get(event.jobId) || ''
    if (resolvedLessonId) {
      this.lessonIdsByJob.set(event.jobId, resolvedLessonId)
    }

    const normalized: JobProgressEvent = {
      ...event,
      title: resolvedTitle,
      lessonId: resolvedLessonId,
    }
    this.snapshots.set(event.jobId, normalized)

    if (isTerminalJobStatus(normalized.status)) {
      this.stopTracking(normalized.jobId)
      this.pruneExcessTerminalSnapshots()
    }

    const targetObservers = new Set<IJobObserver>([
      ...(this.observersByJob.get(normalized.jobId) ?? []),
      ...(this.observersByJob.get(WILDCARD_JOB_ID) ?? []),
    ])

    targetObservers.forEach((observer) => {
      try {
        observer.onProgress(normalized)
      } catch (error) {
        this.onObserverError?.(error)
      }

      if (normalized.status === JOB_STATUS.DONE) {
        try {
          observer.onCompleted?.(normalized)
        } catch (error) {
          this.onObserverError?.(error)
        }
      } else if (
        normalized.status === JOB_STATUS.FAILED ||
        normalized.status === JOB_STATUS.CANCELLED
      ) {
        try {
          observer.onError?.(
            normalized.jobId,
            normalized.error ?? 'Job failed.',
            normalized,
          )
        } catch (error) {
          this.onObserverError?.(error)
        }
      }
    })
    return true
  }
}
