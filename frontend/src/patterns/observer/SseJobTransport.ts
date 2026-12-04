import { trimTrailingSlash } from '@/config/env'
import {
  isTerminalJobStatus,
  JOB_STATUS,
  type JobProgressEvent,
  type JobProgressEventDto,
  type JobResponseDto,
  type JobStatus,
} from '@/types/job.types'
import {
  mapJobProgressDtoToEvent,
  type DisconnectFn,
  type IJobStreamTransport,
  type JobStreamCallbacks,
  type JobStreamConnectOptions,
} from './IJobObserver'

export interface SseJobTransportOptions {
  baseUrl: string
  getAccessToken?: () => string | null
  refreshAccessToken?: (staleToken?: string | null) => Promise<string | null>
  maxReconnectAttempts?: number
  maxTotalReconnectAttempts?: number
  reconnectWindowMs?: number
  reconnectDelayMs?: number
  /**
   * When `GET /jobs/{id}/events` answers 404 (the SSE route is not deployed
   * yet, contract section 4.2), poll `GET /jobs/{id}` at this interval
   * instead of reporting a false failure. Set to 0 to disable.
   */
  pollIntervalMs?: number
  fetchImpl?: typeof fetch
}

const DEFAULT_MAX_RECONNECT_ATTEMPTS = 3
const DEFAULT_MAX_TOTAL_RECONNECT_ATTEMPTS = 10
const DEFAULT_RECONNECT_WINDOW_MS = 60_000
const DEFAULT_RECONNECT_DELAY_MS = 1000
const DEFAULT_POLL_INTERVAL_MS = 3000
const MAX_REMEMBERED_JOB_PROGRESS = 64
const VALID_JOB_STATUSES = new Set<string>(Object.values(JOB_STATUS))

/**
 * `GET /jobs/{id}` carries `status` and `version` but not `progress` (that
 * lives in Redis and only reaches clients over SSE), so polling derives a
 * coarse percentage from the stage, as the server's own snapshot does.
 */
const POLLED_PROGRESS_BY_STATUS: Partial<Record<JobStatus, number>> = {
  [JOB_STATUS.PENDING]: 5,
  [JOB_STATUS.DOWNLOADING]: 20,
  [JOB_STATUS.TRANSCRIBING]: 50,
  [JOB_STATUS.SEGMENTING]: 85,
  [JOB_STATUS.DONE]: 100,
}

/**
 * Best-effort frontend fallback when a cold connection's very first poll sees a
 * terminal `FAILED` or `CANCELLED` job with no cached progress and no explicit
 * `progress` field on `JobResponse`.
 *
 * Mirrors `backend/app/domain/entities/job_states.py` on `attempt === 1`
 * (version starts at 1 in PENDING and bumps once per stage transition; cancel
 * requests add one extra bump before CANCELLED). Retried jobs (`attempt > 1`)
 * intentionally return `0` rather than guessing across retry bumps until
 * `JobResponse` exposes `progress` or stage directly.
 */
function deriveTerminalFallbackProgress(dto: JobResponseDto): number {
  if (
    dto.attempt !== 1 ||
    typeof dto.version !== 'number' ||
    !Number.isFinite(dto.version)
  ) {
    return 0
  }
  const stageVersion = dto.version - (dto.cancel_requested ? 2 : 1)
  if (stageVersion >= 4) {
    return POLLED_PROGRESS_BY_STATUS[JOB_STATUS.SEGMENTING] ?? 85
  }
  if (stageVersion === 3) {
    return POLLED_PROGRESS_BY_STATUS[JOB_STATUS.TRANSCRIBING] ?? 50
  }
  if (stageVersion === 2) {
    return POLLED_PROGRESS_BY_STATUS[JOB_STATUS.DOWNLOADING] ?? 20
  }
  if (stageVersion >= 1) {
    return POLLED_PROGRESS_BY_STATUS[JOB_STATUS.PENDING] ?? 5
  }
  return 0
}

function isValidJobResponse(value: unknown): value is JobResponseDto {
  if (typeof value !== 'object' || value === null) {
    return false
  }
  const candidate = value as Record<string, unknown>
  return (
    typeof candidate.job_id === 'string' &&
    typeof candidate.lesson_id === 'string' &&
    typeof candidate.status === 'string' &&
    VALID_JOB_STATUSES.has(candidate.status)
  )
}

function isNonRetryableHttpStatus(status: number): boolean {
  return status >= 400 && status < 500 && status !== 408 && status !== 429
}

function isValidJobProgressDto(value: unknown): value is JobProgressEventDto {
  if (typeof value !== 'object' || value === null) {
    return false
  }
  const candidate = value as Record<string, unknown>
  return (
    typeof candidate.job_id === 'string' &&
    typeof candidate.lesson_id === 'string' &&
    typeof candidate.status === 'string' &&
    VALID_JOB_STATUSES.has(candidate.status) &&
    typeof candidate.progress === 'number'
  )
}

function extractDataFromSseFrame(frame: string): string | null {
  const dataLines: string[] = []
  for (const line of frame.split(/\r?\n/)) {
    if (line.startsWith('data:')) {
      dataLines.push(line.startsWith('data: ') ? line.slice(6) : line.slice(5))
    }
  }
  return dataLines.length > 0 ? dataLines.join('\n') : null
}

/**
 * Real Server-Sent Events (SSE) transport backed by authenticated `fetch()` streaming.
 * Supports `Authorization: Bearer <token>` headers per `docs/api-contract.md`,
 * retries once after a single-flight token refresh on `401`, handles split/malformed
 * SSE frames safely, and bounds flapping streams via a sliding time window without
 * prematurely failing healthy long-running jobs.
 */
export class SseJobTransport implements IJobStreamTransport {
  private readonly baseUrl: string
  private readonly getAccessToken?: () => string | null
  private readonly refreshAccessToken?: (
    staleToken?: string | null,
  ) => Promise<string | null>
  private readonly maxReconnectAttempts: number
  private readonly maxTotalReconnectAttempts: number
  private readonly reconnectWindowMs: number
  private readonly reconnectDelayMs: number
  private readonly pollIntervalMs: number
  private readonly fetchImpl: typeof fetch
  private readonly lastProgressByJob = new Map<string, number>()

  constructor(options: SseJobTransportOptions) {
    this.baseUrl = trimTrailingSlash(options.baseUrl)
    this.getAccessToken = options.getAccessToken
    this.refreshAccessToken = options.refreshAccessToken
    this.maxReconnectAttempts =
      options.maxReconnectAttempts ?? DEFAULT_MAX_RECONNECT_ATTEMPTS
    this.maxTotalReconnectAttempts =
      options.maxTotalReconnectAttempts ??
      Math.max(
        this.maxReconnectAttempts * 3,
        DEFAULT_MAX_TOTAL_RECONNECT_ATTEMPTS,
      )
    this.reconnectWindowMs = Math.max(
      1,
      options.reconnectWindowMs ?? DEFAULT_RECONNECT_WINDOW_MS,
    )
    this.reconnectDelayMs =
      options.reconnectDelayMs ?? DEFAULT_RECONNECT_DELAY_MS
    this.pollIntervalMs = Math.max(
      0,
      options.pollIntervalMs ?? DEFAULT_POLL_INTERVAL_MS,
    )
    this.fetchImpl = options.fetchImpl ?? ((...args) => fetch(...args))
  }

  public reset(): void {
    this.lastProgressByJob.clear()
  }

  private rememberProgress(jobId: string, progress: number): void {
    if (!Number.isFinite(progress) || progress <= 0) {
      return
    }
    const clamped = Math.min(100, Math.round(progress))
    this.lastProgressByJob.delete(jobId)
    this.lastProgressByJob.set(jobId, clamped)
    if (this.lastProgressByJob.size > MAX_REMEMBERED_JOB_PROGRESS) {
      const oldestKey = this.lastProgressByJob.keys().next().value
      if (oldestKey !== undefined) {
        this.lastProgressByJob.delete(oldestKey)
      }
    }
  }

  public connect(
    jobId: string,
    callbacks: JobStreamCallbacks,
    options?: JobStreamConnectOptions,
  ): DisconnectFn {
    const jobUrl = `${this.baseUrl}/jobs/${encodeURIComponent(jobId)}`
    const url = `${jobUrl}/events`

    let disconnected = false
    let reconnectAttempts = 0
    let reconnectTimestamps: number[] = []
    let authRetried = false
    let activeController: AbortController | null = null
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null
    if (options?.isRetry) {
      this.lastProgressByJob.delete(jobId)
    }
    let lastPolledProgress = options?.isRetry
      ? 0
      : typeof options?.initialProgress === 'number' &&
          Number.isFinite(options.initialProgress) &&
          options.initialProgress > 0
        ? Math.min(100, Math.round(options.initialProgress))
        : (this.lastProgressByJob.get(jobId) ?? 0)
    if (lastPolledProgress > 0) {
      this.rememberProgress(jobId, lastPolledProgress)
    }

    const clearReconnectTimer = () => {
      if (reconnectTimer !== null) {
        clearTimeout(reconnectTimer)
        reconnectTimer = null
      }
    }

    const abortActiveRequest = () => {
      if (activeController) {
        activeController.abort()
        activeController = null
      }
    }

    const scheduleReconnect = () => {
      if (disconnected) {
        return
      }

      const now = Date.now()
      reconnectTimestamps = reconnectTimestamps.filter(
        (ts) => now - ts < this.reconnectWindowMs,
      )

      if (
        reconnectAttempts >= this.maxReconnectAttempts ||
        reconnectTimestamps.length >= this.maxTotalReconnectAttempts
      ) {
        disconnected = true
        clearReconnectTimer()
        abortActiveRequest()
        callbacks.onStreamError(
          'Lost connection to job progress stream after maximum reconnect attempts.',
        )
        return
      }

      const delayMs = this.reconnectDelayMs * 2 ** reconnectAttempts
      reconnectAttempts += 1
      reconnectTimestamps.push(now)
      reconnectTimer = setTimeout(() => {
        reconnectTimer = null
        void openStream()
      }, delayMs)
    }

    const handleFrame = (rawFrame: string): boolean => {
      const dataStr = extractDataFromSseFrame(rawFrame)
      if (!dataStr) {
        return false
      }

      let parsed: unknown
      try {
        parsed = JSON.parse(dataStr)
      } catch {
        return false
      }

      if (!isValidJobProgressDto(parsed)) {
        return false
      }

      if (!parsed.job_id || parsed.job_id !== jobId) {
        return false
      }

      reconnectAttempts = 0
      const mapped = mapJobProgressDtoToEvent(parsed)
      if (mapped.progress > 0) {
        lastPolledProgress = mapped.progress
        this.rememberProgress(jobId, mapped.progress)
      }

      let accepted = true
      try {
        accepted = callbacks.onEvent(mapped) !== false
      } catch {
        // Isolate downstream callback errors so they never trigger false SSE reconnect loops
      }

      // Close only on a terminal event the subscriber actually applied: an
      // out-of-order terminal event (older version) must not end the stream.
      const isTerminal = accepted && isTerminalJobStatus(mapped.status)
      if (isTerminal && !disconnected) {
        disconnected = true
        clearReconnectTimer()
        abortActiveRequest()
      }

      return isTerminal || disconnected
    }

    // ---- Polling fallback (SSE route missing) -------------------------------
    let isPolling = false
    let pollFailures = 0
    let pollAuthRetried = false
    let lastPolledKey: string | null = null

    const failPolling = (message: string) => {
      disconnected = true
      clearReconnectTimer()
      abortActiveRequest()
      callbacks.onStreamError(message)
    }

    const schedulePoll = (delayMs: number) => {
      if (disconnected) {
        return
      }
      clearReconnectTimer()
      reconnectTimer = setTimeout(() => {
        reconnectTimer = null
        void pollOnce()
      }, delayMs)
    }

    const toPolledEvent = (dto: JobResponseDto): JobProgressEvent => {
      const status = dto.status as JobStatus
      // Prefer server-supplied progress if `JobResponse` adds it in the future;
      // otherwise follow the stage (including a retry back to PENDING), while
      // FAILED and CANCELLED keep cached progress or infer attempt 1's stage.
      const rawProgress = (dto as { progress?: unknown }).progress
      if (typeof rawProgress === 'number' && Number.isFinite(rawProgress)) {
        const clamped = Math.max(0, Math.min(100, Math.round(rawProgress)))
        lastPolledProgress = clamped
        this.rememberProgress(jobId, clamped)
      } else {
        const derived = POLLED_PROGRESS_BY_STATUS[status]
        if (derived !== undefined) {
          lastPolledProgress = derived
          this.rememberProgress(jobId, derived)
        } else if (lastPolledProgress === 0) {
          const inferred = deriveTerminalFallbackProgress(dto)
          if (inferred > 0) {
            lastPolledProgress = inferred
            this.rememberProgress(jobId, inferred)
          }
        }
      }
      return {
        jobId: dto.job_id,
        lessonId: dto.lesson_id,
        status,
        progress: lastPolledProgress,
        ...(!isTerminalJobStatus(status) && dto.cancel_requested
          ? { message: 'Cancelling' }
          : {}),
        error: typeof dto.error === 'string' ? dto.error : null,
        errorKind: typeof dto.error_kind === 'string' ? dto.error_kind : null,
        version:
          typeof dto.version === 'number' && Number.isFinite(dto.version)
            ? dto.version
            : null,
        // No per-event sequence over plain GET; ordering falls back to version.
        seq: null,
        updatedAt:
          typeof dto.updated_at === 'string' && dto.updated_at.length > 0
            ? dto.updated_at
            : new Date().toISOString(),
      }
    }

    const pollOnce = async (tokenOverride?: string): Promise<void> => {
      if (disconnected) {
        return
      }
      const controller = new AbortController()
      activeController = controller
      const headers: Record<string, string> = { Accept: 'application/json' }
      const accessToken = tokenOverride ?? this.getAccessToken?.() ?? null
      if (accessToken) {
        headers.Authorization = `Bearer ${accessToken}`
      }

      try {
        const response = await this.fetchImpl(jobUrl, {
          method: 'GET',
          headers,
          signal: controller.signal,
        })
        if (disconnected) {
          return
        }

        if (!response.ok) {
          void response.body?.cancel().catch(() => {})
          if (
            response.status === 401 &&
            !pollAuthRetried &&
            this.refreshAccessToken
          ) {
            pollAuthRetried = true
            let refreshed: string | null = null
            try {
              refreshed = await this.refreshAccessToken(accessToken)
            } catch {
              // Transient refresh failure (network/5xx): back off and poll
              // again rather than reporting an auth failure, like the SSE path.
              pollAuthRetried = false
              throw new Error('Token refresh failed transiently.')
            }
            if (disconnected) {
              return
            }
            if (refreshed) {
              void pollOnce(refreshed)
              return
            }
          }
          if (isNonRetryableHttpStatus(response.status)) {
            failPolling(
              response.status === 404
                ? 'Job was not found.'
                : response.status === 401 || response.status === 403
                  ? `Authentication failed (${response.status}) while reading job status.`
                  : `Job status request rejected with HTTP ${response.status}.`,
            )
            return
          }
          throw new Error(`HTTP ${response.status}`)
        }

        const payload: unknown = await response.json()
        if (disconnected) {
          return
        }
        if (!isValidJobResponse(payload) || payload.job_id !== jobId) {
          throw new Error('Malformed job status response.')
        }

        pollFailures = 0
        pollAuthRetried = false
        // Skip unchanged snapshots so observers are not re-notified every poll.
        const pollKey = `${payload.status}:${String(payload.version)}:${String(Boolean(payload.cancel_requested))}`
        if (pollKey === lastPolledKey) {
          schedulePoll(this.pollIntervalMs)
          return
        }
        lastPolledKey = pollKey
        const event = toPolledEvent(payload)
        let accepted = true
        try {
          accepted = callbacks.onEvent(event) !== false
        } catch {
          // Isolate downstream callback errors from the polling loop
        }
        if (accepted && isTerminalJobStatus(event.status)) {
          disconnected = true
          clearReconnectTimer()
          abortActiveRequest()
          return
        }
        schedulePoll(this.pollIntervalMs)
      } catch {
        if (disconnected || controller.signal.aborted) {
          return
        }
        pollFailures += 1
        if (pollFailures > this.maxReconnectAttempts) {
          failPolling('Lost connection while reading job status.')
          return
        }
        schedulePoll(this.reconnectDelayMs * 2 ** (pollFailures - 1))
      } finally {
        if (activeController === controller) {
          activeController = null
        }
      }
    }

    const startPollingFallback = () => {
      if (isPolling || disconnected) {
        return
      }
      isPolling = true
      // Each poll is a fresh DB snapshot, like a new SSE connection (4.2).
      try {
        callbacks.onConnected?.()
      } catch {
        // Isolate downstream callback errors
      }
      void pollOnce()
    }

    const openStream = async (tokenOverride?: string): Promise<void> => {
      if (disconnected) {
        return
      }

      const controller = new AbortController()
      activeController = controller

      const headers: Record<string, string> = {
        Accept: 'text/event-stream',
      }
      const accessToken = tokenOverride ?? this.getAccessToken?.() ?? null
      if (accessToken) {
        headers.Authorization = `Bearer ${accessToken}`
      }

      try {
        const response = await this.fetchImpl(url, {
          method: 'GET',
          headers,
          signal: controller.signal,
        })

        if (disconnected) {
          void response.body?.cancel().catch(() => {})
          return
        }

        if (!response.ok) {
          void response.body?.cancel().catch(() => {})

          if (
            response.status === 401 &&
            !authRetried &&
            this.refreshAccessToken
          ) {
            authRetried = true
            let refreshedToken: string | null = null
            try {
              refreshedToken = await this.refreshAccessToken(accessToken)
            } catch {
              if (disconnected) {
                return
              }
              // Transient error (network/5xx) during refresh: allow retrying on reconnect
              authRetried = false
              scheduleReconnect()
              return
            }

            if (disconnected) {
              return
            }

            if (refreshedToken) {
              void openStream(refreshedToken)
              return
            }
          }

          if (response.status === 404 && this.pollIntervalMs > 0) {
            // SSE route not deployed yet: read GET /jobs/{id} instead of
            // reporting a job the backend accepted as failed.
            startPollingFallback()
            return
          }

          if (isNonRetryableHttpStatus(response.status)) {
            disconnected = true
            clearReconnectTimer()
            abortActiveRequest()
            callbacks.onStreamError(
              response.status === 401 || response.status === 403
                ? `Authentication failed (${response.status}) while streaming job progress.`
                : `Job progress stream rejected with HTTP ${response.status}.`,
            )
            return
          }
          scheduleReconnect()
          return
        }

        // Stream authenticated successfully; allow future 401 refresh if a long job outlives its JWT
        authRetried = false

        // Contract section 4.2: every new connection starts with a fresh
        // snapshot, so the subject must drop the `(version, seq)` it holds.
        try {
          callbacks.onConnected?.()
        } catch {
          // Isolate downstream callback errors from the stream lifecycle
        }

        if (!response.body) {
          scheduleReconnect()
          return
        }

        const reader = response.body.getReader()
        const decoder = new TextDecoder()
        let buffer = ''
        let reachedEof = false

        try {
          while (!disconnected) {
            const { value, done } = await reader.read()
            if (done) {
              reachedEof = true
              buffer += decoder.decode()
              break
            }

            buffer += decoder.decode(value, { stream: true })
            const frames = buffer.split(/\r?\n\r?\n/)
            buffer = frames.pop() ?? ''

            for (const frame of frames) {
              if (disconnected) {
                break
              }
              if (handleFrame(frame)) {
                return
              }
            }
          }

          if (!disconnected && buffer.trim().length > 0) {
            if (handleFrame(buffer)) {
              return
            }
          }
        } finally {
          if (!reachedEof) {
            void reader.cancel().catch(() => {})
          }
          reader.releaseLock()
        }

        // Stream closed cleanly before a terminal event -> reconnect within budget
        if (!disconnected) {
          scheduleReconnect()
        }
      } catch {
        if (disconnected || controller.signal.aborted) {
          return
        }
        scheduleReconnect()
      } finally {
        if (activeController === controller) {
          activeController = null
        }
      }
    }

    void openStream()

    return () => {
      disconnected = true
      clearReconnectTimer()
      abortActiveRequest()
    }
  }
}
