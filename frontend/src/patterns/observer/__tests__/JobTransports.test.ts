import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { JOB_STATUS, type JobProgressEvent } from '@/types/job.types'
import { mapJobProgressDtoToEvent } from '../IJobObserver'
import { MockJobTransport } from '../MockJobTransport'
import { SseJobTransport } from '../SseJobTransport'

class FakeEventSource {
  public static instances: FakeEventSource[] = []

  public readonly url: string
  public onmessage: ((event: MessageEvent<string>) => void) | null = null
  public onerror: (() => void) | null = null
  public closed = false

  constructor(url: string) {
    this.url = url
    FakeEventSource.instances.push(this)
  }

  public close(): void {
    this.closed = true
  }

  public emitMessage(rawData: string): void {
    this.onmessage?.({ data: rawData } as MessageEvent<string>)
  }

  public emitError(): void {
    this.onerror?.()
  }
}

describe('mapJobProgressDtoToEvent', () => {
  it('maps snake_case backend DTO to camelCase JobProgressEvent and clamps progress', () => {
    const event = mapJobProgressDtoToEvent({
      job_id: 'job-42',
      lesson_id: 'lesson-uuid-42',
      status: JOB_STATUS.TRANSCRIBING,
      progress: 145,
      message: 'Transcribing audio with Whisper...',
      error: null,
      error_kind: null,
      updated_at: '2026-11-30T10:00:00.000Z',
    })

    expect(event).toEqual({
      jobId: 'job-42',
      lessonId: 'lesson-uuid-42',
      status: JOB_STATUS.TRANSCRIBING,
      progress: 100,
      message: 'Transcribing audio with Whisper...',
      error: null,
      errorKind: null,
      updatedAt: '2026-11-30T10:00:00.000Z',
    })
  })
})

describe('MockJobTransport', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('emits full realistic pipeline progression from PENDING to DONE', () => {
    const transport = new MockJobTransport({ stepIntervalMs: 100 })
    const events: JobProgressEvent[] = []
    const onStreamError = vi.fn()

    transport.connect('job-1', {
      onEvent: (event) => events.push(event),
      onStreamError,
    })

    vi.advanceTimersByTime(1000)

    expect(onStreamError).not.toHaveBeenCalled()
    expect(events.map((e) => [e.status, e.progress])).toEqual([
      [JOB_STATUS.PENDING, 10],
      [JOB_STATUS.DOWNLOADING, 30],
      [JOB_STATUS.TRANSCRIBING, 65],
      [JOB_STATUS.SEGMENTING, 90],
      [JOB_STATUS.DONE, 100],
    ])
    expect(events.at(-1)?.lessonId).toBeTruthy()
  })

  it('stops emitting immediately when disconnected', () => {
    const transport = new MockJobTransport({ stepIntervalMs: 100 })
    const events: JobProgressEvent[] = []

    const disconnect = transport.connect('job-stop', {
      onEvent: (event) => events.push(event),
      onStreamError: vi.fn(),
    })

    vi.advanceTimersByTime(150)
    const countBeforeDisconnect = events.length
    expect(countBeforeDisconnect).toBeGreaterThan(0)

    disconnect()
    vi.advanceTimersByTime(1000)

    expect(events).toHaveLength(countBeforeDisconnect)
  })

  it('emits FAILED status for failure simulation job IDs', () => {
    const transport = new MockJobTransport({ stepIntervalMs: 100 })
    const events: JobProgressEvent[] = []

    transport.connect('job-fail-demo', {
      onEvent: (event) => events.push(event),
      onStreamError: vi.fn(),
    })

    vi.advanceTimersByTime(1000)

    expect(events.at(-1)?.status).toBe(JOB_STATUS.FAILED)
    expect(events.at(-1)?.error).toMatch(/transcribe|failed/i)
  })
})

describe('SseJobTransport', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    FakeEventSource.instances = []
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('connects to encoded SSE endpoint, maps valid JSON, and ignores malformed frames', () => {
    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1/',
      eventSourceFactory: (url) => new FakeEventSource(url) as unknown as EventSource,
    })
    const events: JobProgressEvent[] = []
    const onStreamError = vi.fn()

    const disconnect = transport.connect('job/123', {
      onEvent: (event) => events.push(event),
      onStreamError,
    })

    expect(FakeEventSource.instances).toHaveLength(1)
    const source = FakeEventSource.instances[0]
    expect(source.url).toBe('http://localhost:8000/api/v1/jobs/job%2F123/events')

    // Malformed JSON should be ignored safely without throwing or calling onStreamError
    source.emitMessage('{not-valid-json')
    expect(events).toHaveLength(0)
    expect(onStreamError).not.toHaveBeenCalled()

    source.emitMessage(
      JSON.stringify({
        job_id: 'job/123',
        lesson_id: 'lesson-123',
        status: JOB_STATUS.DOWNLOADING,
        progress: 35,
        message: 'Downloading audio...',
        updated_at: '2026-11-30T10:01:00.000Z',
      }),
    )

    expect(events).toHaveLength(1)
    expect(events[0].status).toBe(JOB_STATUS.DOWNLOADING)
    expect(events[0].progress).toBe(35)

    disconnect()
    expect(source.closed).toBe(true)
  })

  it('reconnects up to maxReconnectAttempts and reports stream error after exhaustion', () => {
    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      maxReconnectAttempts: 2,
      reconnectDelayMs: 200,
      eventSourceFactory: (url) => new FakeEventSource(url) as unknown as EventSource,
    })
    const onStreamError = vi.fn()

    transport.connect('job-flaky', {
      onEvent: vi.fn(),
      onStreamError,
    })

    // Initial connection fails -> schedules attempt 1
    FakeEventSource.instances[0].emitError()
    expect(FakeEventSource.instances[0].closed).toBe(true)
    expect(onStreamError).not.toHaveBeenCalled()

    vi.advanceTimersByTime(200)
    expect(FakeEventSource.instances).toHaveLength(2)

    // Attempt 1 fails -> schedules attempt 2
    FakeEventSource.instances[1].emitError()
    expect(onStreamError).not.toHaveBeenCalled()

    vi.advanceTimersByTime(400)
    expect(FakeEventSource.instances).toHaveLength(3)

    // Attempt 2 fails -> maxReconnectAttempts exhausted
    FakeEventSource.instances[2].emitError()
    expect(onStreamError).toHaveBeenCalledTimes(1)
    expect(onStreamError).toHaveBeenCalledWith(
      expect.stringMatching(/lost connection|reconnect/i),
    )

    // No further reconnects scheduled
    vi.advanceTimersByTime(5000)
    expect(FakeEventSource.instances).toHaveLength(3)
  })

  it('ignores SSE frames with unknown status values outside JOB_STATUS', () => {
    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      eventSourceFactory: (url) => new FakeEventSource(url) as unknown as EventSource,
    })
    const events: JobProgressEvent[] = []

    const disconnect = transport.connect('job-unknown-status', {
      onEvent: (event) => events.push(event),
      onStreamError: vi.fn(),
    })

    FakeEventSource.instances[0].emitMessage(
      JSON.stringify({
        job_id: 'job-unknown-status',
        lesson_id: 'lesson-uuid-1',
        status: 'HEARTBEAT_UNKNOWN',
        progress: 50,
        updated_at: '2026-12-01T00:00:00.000Z',
      }),
    )

    expect(events).toHaveLength(0)
    disconnect()
  })

  it('reports onStreamError cleanly when EventSource is unavailable in the runtime', () => {
    const originalEventSource = globalThis.EventSource
    // @ts-expect-error simulating environment without EventSource
    delete globalThis.EventSource

    try {
      const transport = new SseJobTransport({
        baseUrl: 'http://localhost:8000/api/v1',
      })
      const onStreamError = vi.fn()

      const disconnect = transport.connect('job-no-sse', {
        onEvent: vi.fn(),
        onStreamError,
      })

      expect(onStreamError).toHaveBeenCalledWith(
        expect.stringMatching(/not supported/i),
      )
      disconnect()
    } finally {
      globalThis.EventSource = originalEventSource
    }
  })
})
