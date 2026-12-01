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
  maxReconnectAttempts?: number
  maxTotalReconnectAttempts?: number
  reconnectDelayMs?: number
  fetchImpl?: typeof fetch
}

const DEFAULT_MAX_RECONNECT_ATTEMPTS = 3
const DEFAULT_MAX_TOTAL_RECONNECT_ATTEMPTS = 10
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
 * handles split/malformed SSE frames safely, fails fast on 401/403/404, and enforces
 * both consecutive and total reconnect caps.
 */
export class SseJobTransport implements IJobStreamTransport {
  private readonly baseUrl: string
  private readonly getAccessToken?: () => string | null
  private readonly maxReconnectAttempts: number
  private readonly maxTotalReconnectAttempts: number
  private readonly reconnectDelayMs: number
  private readonly fetchImpl: typeof fetch

  constructor(options: SseJobTransportOptions) {
    this.baseUrl = trimTrailingSlash(options.baseUrl)
    this.getAccessToken = options.getAccessToken
    this.maxReconnectAttempts =
      options.maxReconnectAttempts ?? DEFAULT_MAX_RECONNECT_ATTEMPTS
    this.maxTotalReconnectAttempts =
      options.maxTotalReconnectAttempts ??
      Math.max(
        this.maxReconnectAttempts * 3,
        DEFAULT_MAX_TOTAL_RECONNECT_ATTEMPTS,
      )
    this.reconnectDelayMs =
      options.reconnectDelayMs ?? DEFAULT_RECONNECT_DELAY_MS
    this.fetchImpl = options.fetchImpl ?? ((...args) => fetch(...args))
  }

  public connect(jobId: string, callbacks: JobStreamCallbacks): DisconnectFn {
    const url = `${this.baseUrl}/jobs/${encodeURIComponent(jobId)}/events`

    let disconnected = false
    let reconnectAttempts = 0
    let totalReconnectAttempts = 0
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

      if (
        reconnectAttempts >= this.maxReconnectAttempts ||
        totalReconnectAttempts >= this.maxTotalReconnectAttempts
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
      totalReconnectAttempts += 1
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

      reconnectAttempts = 0
      const mapped = mapJobProgressDtoToEvent(parsed)
      callbacks.onEvent(mapped)

      if (isTerminalJobStatus(mapped.status)) {
        disconnected = true
        clearReconnectTimer()
        abortActiveRequest()
        return true
      }

      return false
    }

    const openStream = async (): Promise<void> => {
      if (disconnected) {
        return
      }

      const controller = new AbortController()
      activeController = controller

      const headers: Record<string, string> = {
        Accept: 'text/event-stream',
      }
      const accessToken = this.getAccessToken?.()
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
