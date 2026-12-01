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
  maxReconnectAttempts?: number
  reconnectDelayMs?: number
  eventSourceFactory?: (url: string) => EventSource
}

const DEFAULT_MAX_RECONNECT_ATTEMPTS = 3
const DEFAULT_RECONNECT_DELAY_MS = 1000
const VALID_JOB_STATUSES = new Set<string>(Object.values(JOB_STATUS))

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

/**
 * Real Server-Sent Events (SSE) transport backed by browser `EventSource`.
 * Handles malformed JSON safely and bounds reconnect attempts on network errors.
 */
export class SseJobTransport implements IJobStreamTransport {
  private readonly baseUrl: string
  private readonly maxReconnectAttempts: number
  private readonly reconnectDelayMs: number
  private readonly customEventSourceFactory?: (url: string) => EventSource

  constructor(options: SseJobTransportOptions) {
    this.baseUrl = trimTrailingSlash(options.baseUrl)
    this.maxReconnectAttempts =
      options.maxReconnectAttempts ?? DEFAULT_MAX_RECONNECT_ATTEMPTS
    this.reconnectDelayMs =
      options.reconnectDelayMs ?? DEFAULT_RECONNECT_DELAY_MS
    this.customEventSourceFactory = options.eventSourceFactory
  }

  public connect(jobId: string, callbacks: JobStreamCallbacks): DisconnectFn {
    const url = `${this.baseUrl}/jobs/${encodeURIComponent(jobId)}/events`

    let disconnected = false
    let reconnectAttempts = 0
    let currentSource: EventSource | null = null
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null

    const closeSource = () => {
      if (currentSource) {
        currentSource.onmessage = null
        currentSource.onerror = null
        currentSource.close()
        currentSource = null
      }
    }

    const clearReconnectTimer = () => {
      if (reconnectTimer !== null) {
        clearTimeout(reconnectTimer)
        reconnectTimer = null
      }
    }

    const openStream = () => {
      if (disconnected) {
        return
      }

      if (!this.customEventSourceFactory && typeof EventSource === 'undefined') {
        disconnected = true
        callbacks.onStreamError(
          'Server-Sent Events are not supported in this browser.',
        )
        return
      }

      let source: EventSource
      try {
        source = this.customEventSourceFactory
          ? this.customEventSourceFactory(url)
          : new EventSource(url)
      } catch (error) {
        disconnected = true
        callbacks.onStreamError(
          error instanceof Error
            ? error.message
            : 'Unable to open Server-Sent Events stream.',
        )
        return
      }
      currentSource = source

      source.onmessage = (messageEvent) => {
        if (disconnected) {
          return
        }

        let parsed: unknown
        try {
          parsed = JSON.parse(messageEvent.data)
        } catch {
          // Ignore malformed SSE frames without crashing the stream
          return
        }

        if (!isValidJobProgressDto(parsed)) {
          return
        }

        reconnectAttempts = 0
        const mapped = mapJobProgressDtoToEvent(parsed)
        callbacks.onEvent(mapped)

        if (isTerminalJobStatus(mapped.status)) {
          disconnected = true
          clearReconnectTimer()
          closeSource()
        }
      }

      source.onerror = () => {
        if (disconnected) {
          return
        }

        closeSource()

        if (reconnectAttempts >= this.maxReconnectAttempts) {
          disconnected = true
          clearReconnectTimer()
          callbacks.onStreamError(
            'Lost connection to job progress stream after maximum reconnect attempts.',
          )
          return
        }

        const delayMs = this.reconnectDelayMs * 2 ** reconnectAttempts
        reconnectAttempts += 1
        reconnectTimer = setTimeout(() => {
          reconnectTimer = null
          openStream()
        }, delayMs)
      }
    }

    openStream()

    return () => {
      disconnected = true
      clearReconnectTimer()
      closeSource()
    }
  }
}
