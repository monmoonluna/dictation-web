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
}

/**
 * Concrete Subject in Design Pattern #13 (Observer Pattern).
 *
 * Manages per-job and wildcard ('*') observers, routes events from the active
 * stream transport (SSE or Mock), isolates observer errors, and cleans up
 * streams automatically once a job reaches a terminal state.
 *
 * Run `npx vitest run src/patterns/observer/__tests__/JobProgressSubject.test.ts`
 * to verify your implementation step by step!
 */
export class JobProgressSubject implements IJobSubject {
  private readonly realTransport: IJobStreamTransport
  private readonly mockTransport: IJobStreamTransport
  private readonly getApiMode: () => ApiMode

  /** Observers grouped by jobId (or WILDCARD_JOB_ID = '*' for global observers) */
  private readonly observersByJob = new Map<string, Set<IJobObserver>>()
  /** Active stream disconnect functions keyed by jobId */
  private readonly activeStreams = new Map<string, DisconnectFn>()
  /** Latest known event snapshot keyed by jobId */
  private readonly snapshots = new Map<string, JobProgressEvent>()
  /** Preserved human-readable job titles keyed by jobId */
  private readonly titlesByJob = new Map<string, string>()

  constructor(deps: JobProgressSubjectDependencies) {
    this.realTransport = deps.realTransport
    this.mockTransport = deps.mockTransport
    this.getApiMode = deps.getApiMode
  }

  /**
   * TODO 1: Register `observer` for `jobId` (or `WILDCARD_JOB_ID` = '*').
   * - Create a Set in `this.observersByJob` if `jobId` does not exist yet.
   * - Add `observer` to that Set.
   * - Return an `UnsubscribeFn` closure that calls `this.unsubscribe(jobId, observer)`.
   */
  public subscribe(jobId: string, observer: IJobObserver): UnsubscribeFn {
    void jobId
    void observer
    throw new Error('TODO 1: implement subscribe()')
  }

  /**
   * TODO 2: Remove `observer` from `this.observersByJob.get(jobId)`.
   * - If the Set becomes empty after deletion, delete the `jobId` key from `this.observersByJob`
   *   so unused channels do not leak memory.
   */
  public unsubscribe(jobId: string, observer: IJobObserver): void {
    void jobId
    void observer
    throw new Error('TODO 2: implement unsubscribe()')
  }

  /**
   * TODO 3: Start tracking `jobId` using the active transport (`realTransport` or `mockTransport`).
   * - If `meta?.title` is provided, store it in `this.titlesByJob`.
   * - Guard against duplicate streams: if `this.activeStreams.has(jobId)` is already true, return early!
   * - Seed an initial `PENDING` snapshot (`progress: 0`, `title: this.titlesByJob.get(jobId)`,
   *   `message: 'Starting media job...'`, `lessonId: null`, `error: null`, `updatedAt: new Date().toISOString()`)
   *   and publish it via `this.handleIncomingEvent(initialEvent)`.
   * - Choose transport: `this.getApiMode() === API_MODES.REAL ? this.realTransport : this.mockTransport`.
   * - Call `transport.connect(jobId, { onEvent, onStreamError })` and store the returned `disconnect` fn
   *   in `this.activeStreams` (ONLY if the job did not already reach a terminal state synchronously).
   * - On `onStreamError(errorMessage)`: synthesize a `FAILED` event (preserving `title` & previous `progress`)
   *   and pass it to `this.handleIncomingEvent(...)`.
   */
  public startTracking(jobId: string, meta?: TrackJobMeta): void {
    void jobId
    void meta
    void API_MODES
    void JOB_STATUS
    void this.realTransport
    void this.mockTransport
    void this.getApiMode
    void this.activeStreams
    void this.titlesByJob
    throw new Error('TODO 3: implement startTracking()')
  }

  /**
   * TODO 4: Close and remove the active stream for `jobId` (if any).
   * - Look up `disconnect` in `this.activeStreams`, remove the entry first, then invoke `disconnect()`.
   */
  public stopTracking(jobId: string): void {
    void jobId
    throw new Error('TODO 4: implement stopTracking()')
  }

  /**
   * TODO 5: Cancel an in-progress job.
   * - Call `this.stopTracking(jobId)` to close any open transport stream.
   * - Build a `CANCELLED` event (preserving `title` & previous `progress`, `error: 'Job was cancelled by user.'`)
   *   and pass it to `this.handleIncomingEvent(...)`.
   */
  public cancelJob(jobId: string): void {
    void jobId
    throw new Error('TODO 5: implement cancelJob()')
  }

  public getSnapshot(jobId: string): JobProgressEvent | undefined {
    return this.snapshots.get(jobId)
  }

  public getAllSnapshots(): JobProgressEvent[] {
    return Array.from(this.snapshots.values())
  }

  /**
   * TODO 6: Central notification pipeline (the heart of Observer Pattern!).
   * 1. Merge `title`: use `event.title ?? this.titlesByJob.get(event.jobId)` and save
   *    the normalized event into `this.snapshots.set(event.jobId, normalized)`.
   * 2. If `isTerminalJobStatus(normalized.status)` is true, call `this.stopTracking(normalized.jobId)`.
   * 3. Collect all target observers into a fresh array snapshot (so self-unsubscribing during
   *    notification cannot break iteration, and duplicates are avoided with a Set):
   *    combine `this.observersByJob.get(normalized.jobId)` and `this.observersByJob.get(WILDCARD_JOB_ID)`.
   * 4. For each observer:
   *    - Always call `observer.onProgress(normalized)` inside a `try / catch` (isolate observer errors).
   *    - If `normalized.status === JOB_STATUS.DONE`: call `observer.onCompleted?.(normalized)` in `try/catch`.
   *    - If `normalized.status === JOB_STATUS.FAILED || normalized.status === JOB_STATUS.CANCELLED`:
   *      call `observer.onError?.(normalized.jobId, normalized.error ?? 'Job failed.', normalized)` in `try/catch`.
   */
  protected handleIncomingEvent(event: JobProgressEvent): void {
    void event
    void isTerminalJobStatus
    void WILDCARD_JOB_ID
    void this.observersByJob
    throw new Error('TODO 6: implement handleIncomingEvent()')
  }
}
