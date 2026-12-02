import { trimTrailingSlash } from '@/config/env'
import {
  isTerminalJobStatus,
  JOB_STATUS,
  type JobProgressEventDto,
} from '@/types/job.types'
import {
  mapJobProgressDtoToEvent,
  type DisconnectFn,
  type IJobStreamTransport,
  type JobStreamCallbacks,
} from './IJobObserver'

export interface SseJobTransportOptions {
  baseUrl: string
  getAccessToken?: () => string | null
  refreshAccessToken?: (staleToken?: string | null) => Promise<string | null>
  maxReconnectAttempts?: number
  maxTotalReconnectAttempts?: number
  reconnectWindowMs?: number
  reconnectDelayMs?: number
  fetchImpl?: typeof fetch
}

const DEFAULT_MAX_RECONNECT_ATTEMPTS = 3
const DEFAULT_MAX_TOTAL_RECONNECT_ATTEMPTS = 10
const DEFAULT_RECONNECT_WINDOW_MS = 60_000
const DEFAULT_RECONNECT_DELAY_MS = 1000
const VALID_JOB_STATUSES = new Set<string>(Object.values(JOB_STATUS))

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
  private readonly fetchImpl: typeof fetch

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
    this.fetchImpl = options.fetchImpl ?? ((...args) => fetch(...args))
  }

  public connect(jobId: string, callbacks: JobStreamCallbacks): DisconnectFn {
    const url = `${this.baseUrl}/jobs/${encodeURIComponent(jobId)}/events`

    let disconnected = false
    let reconnectAttempts = 0
    let reconnectTimestamps: number[] = []
    let authRetried = false
    let activeController: AbortController | null = null
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null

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

          if (isNonRetryableHttpStatus(response.status)) {
            disconnected = true
            clearReconnectTimer()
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
