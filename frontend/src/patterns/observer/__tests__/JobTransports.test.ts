import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, MockHttpClient } from '@/patterns/proxy'
import { JOB_STATUS, type JobProgressEvent, type JobResponseDto } from '@/types/job.types'
import { LESSON_LEVELS, MEDIA_SOURCE_KINDS, type LessonDetailResponseDto } from '@/types/lesson.types'
import { mapJobProgressDtoToEvent } from '../IJobObserver'
import { MockJobTransport } from '../MockJobTransport'
import { SseJobTransport } from '../SseJobTransport'

function createSseResponse(chunks: string[], status = 200): Response {
  const encoder = new TextEncoder()
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      chunks.forEach((chunk) => controller.enqueue(encoder.encode(chunk)))
      controller.close()
    },
  })
  return new Response(stream, {
    status,
    headers: { 'Content-Type': 'text/event-stream' },
  })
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
      seq: 42,
      version: 7,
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
      seq: 42,
      version: 7,
      updatedAt: '2026-11-30T10:00:00.000Z',
    })
  })

  it('maps missing or non-numeric seq/version to null', () => {
    const event = mapJobProgressDtoToEvent({
      job_id: 'job-43',
      lesson_id: 'lesson-uuid-43',
      status: JOB_STATUS.PENDING,
      progress: 0,
      version: 'x' as unknown as number,
    })
    expect(event.seq).toBeNull()
    expect(event.version).toBeNull()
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
      onEvent: (event) => {
        events.push(event)
      },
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
      onEvent: (event) => {
        events.push(event)
      },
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
      onEvent: (event) => {
        events.push(event)
      },
      onStreamError: vi.fn(),
    })

    vi.advanceTimersByTime(1000)

    expect(events.at(-1)?.status).toBe(JOB_STATUS.FAILED)
    expect(events.at(-1)?.error).toMatch(/transcribe|failed/i)
  })

  it('emits the tracked lessonId passed via connect options instead of defaultLessonId', () => {
    const transport = new MockJobTransport({
      stepIntervalMs: 100,
      defaultLessonId: 'lesson-01',
    })
    const events: JobProgressEvent[] = []

    transport.connect(
      'job-custom-lesson',
      {
        onEvent: (event) => {
        events.push(event)
      },
        onStreamError: vi.fn(),
      },
      { lessonId: 'mock-lesson-99' },
    )

    vi.advanceTimersByTime(1000)

    expect(events.length).toBeGreaterThan(0)
    expect(events.every((e) => e.lessonId === 'mock-lesson-99')).toBe(true)
  })
})

describe('SseJobTransport (authenticated fetch SSE stream)', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('sends Authorization Bearer header, parses split SSE frames, and ignores malformed JSON or unknown statuses', async () => {
    const validPayload = JSON.stringify({
      job_id: 'job/123',
      lesson_id: 'lesson-123',
      status: JOB_STATUS.DONE,
      progress: 100,
      message: 'Ready!',
      updated_at: '2026-12-01T10:01:00.000Z',
    })
    const unknownStatusPayload = JSON.stringify({
      job_id: 'job/123',
      lesson_id: 'lesson-123',
      status: 'HEARTBEAT_UNKNOWN',
      progress: 50,
      updated_at: '2026-12-01T10:00:00.000Z',
    })

    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      createSseResponse([
        'data: {broken-json\n\n',
        `data: ${unknownStatusPayload}\n\n`,
        `data: ${validPayload.slice(0, 20)}`,
        `${validPayload.slice(20)}\n\n`,
      ]),
    )

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1/',
      getAccessToken: () => 'live-jwt-token',
      fetchImpl: fetchMock,
    })

    const events: JobProgressEvent[] = []
    const onStreamError = vi.fn()

    transport.connect('job/123', {
      onEvent: (event) => {
        events.push(event)
      },
      onStreamError,
    })

    await vi.runAllTimersAsync()

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://localhost:8000/api/v1/jobs/job%2F123/events')
    expect(init?.headers).toEqual(
      expect.objectContaining({
        Accept: 'text/event-stream',
        Authorization: 'Bearer live-jwt-token',
      }),
    )
    expect(onStreamError).not.toHaveBeenCalled()
    expect(events).toHaveLength(1)
    expect(events[0]).toEqual(
      expect.objectContaining({
        jobId: 'job/123',
        lessonId: 'lesson-123',
        status: JOB_STATUS.DONE,
        progress: 100,
      }),
    )
  })

  it('fails immediately without retrying on non-retryable 4xx responses (e.g. 401, 410)', async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(new Response(null, { status: 410 }))

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      maxReconnectAttempts: 3,
      reconnectDelayMs: 100,
      fetchImpl: fetchMock,
    })
    const onStreamError = vi.fn()

    transport.connect('job-unauth', {
      onEvent: vi.fn(),
      onStreamError,
    })
    await vi.runAllTimersAsync()

    transport.connect('job-gone', {
      onEvent: vi.fn(),
      onStreamError,
    })
    await vi.runAllTimersAsync()

    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(onStreamError).toHaveBeenCalledTimes(2)
    expect(onStreamError).toHaveBeenNthCalledWith(
      1,
      expect.stringMatching(/401|auth/i),
    )
    expect(onStreamError).toHaveBeenNthCalledWith(
      2,
      expect.stringMatching(/410/),
    )
  })

  it('reconnects with backoff up to maxReconnectAttempts on network failures and stops', async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockRejectedValue(new TypeError('Failed to fetch'))

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      maxReconnectAttempts: 2,
      reconnectDelayMs: 200,
      fetchImpl: fetchMock,
    })
    const onStreamError = vi.fn()

    transport.connect('job-flaky', {
      onEvent: vi.fn(),
      onStreamError,
    })

    // Initial attempt + 2 retries = 3 total fetch calls
    await vi.runAllTimersAsync()

    expect(fetchMock).toHaveBeenCalledTimes(3)
    expect(onStreamError).toHaveBeenCalledTimes(1)
    expect(onStreamError).toHaveBeenCalledWith(
      expect.stringMatching(/lost connection|reconnect/i),
    )
  })

  it('bounds total reconnects even when a flapping stream delivers a valid frame before each drop', async () => {
    let callNum = 0
    const fetchMock = vi.fn<typeof fetch>().mockImplementation(async () => {
      callNum += 1
      const payload = JSON.stringify({
        job_id: 'job-flap',
        lesson_id: 'lesson-flap',
        status: JOB_STATUS.DOWNLOADING,
        progress: callNum * 10,
        updated_at: '2026-12-01T00:00:00.000Z',
      })
      // Stream emits 1 valid frame then closes prematurely (non-terminal)
      return createSseResponse([`data: ${payload}\n\n`])
    })

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      maxReconnectAttempts: 2,
      maxTotalReconnectAttempts: 3,
      reconnectDelayMs: 100,
      fetchImpl: fetchMock,
    })
    const onEvent = vi.fn()
    const onStreamError = vi.fn()

    transport.connect('job-flap', {
      onEvent,
      onStreamError,
    })

    await vi.runAllTimersAsync()

    // Initial connect + 3 total reconnects = 4 fetch calls, then stops with onStreamError
    expect(fetchMock).toHaveBeenCalledTimes(4)
    expect(onEvent).toHaveBeenCalledTimes(4)
    expect(onStreamError).toHaveBeenCalledTimes(1)
  })

  it('aborts in-flight fetch immediately when disconnect() is called', async () => {
    let capturedSignal: AbortSignal | undefined
    const fetchMock = vi.fn<typeof fetch>().mockImplementation((_url, init) => {
      capturedSignal = init?.signal ?? undefined
      return new Promise<Response>((_resolve, reject) => {
        capturedSignal?.addEventListener('abort', () => {
          reject(new DOMException('Aborted', 'AbortError'))
        })
      })
    })

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      fetchImpl: fetchMock,
    })
    const onStreamError = vi.fn()

    const disconnect = transport.connect('job-abort', {
      onEvent: vi.fn(),
      onStreamError,
    })

    expect(capturedSignal?.aborted).toBe(false)
    disconnect()
    expect(capturedSignal?.aborted).toBe(true)

    await vi.runAllTimersAsync()
    expect(onStreamError).not.toHaveBeenCalled()
  })

  it('refreshes access token once on 401 and retries stream with the new Bearer token', async () => {
    const donePayload = JSON.stringify({
      job_id: 'job-refresh',
      lesson_id: 'lesson-refresh',
      status: JOB_STATUS.DONE,
      progress: 100,
      updated_at: '2026-12-01T00:00:00.000Z',
    })

    let currentToken = 'expired-jwt'
    const refreshAccessToken = vi.fn(async () => {
      currentToken = 'fresh-jwt'
      return currentToken
    })
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(createSseResponse([`data: ${donePayload}\n\n`]))

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      getAccessToken: () => currentToken,
      refreshAccessToken,
      fetchImpl: fetchMock,
    })
    const events: JobProgressEvent[] = []
    const onStreamError = vi.fn()

    transport.connect('job-refresh', {
      onEvent: (event) => {
        events.push(event)
      },
      onStreamError,
    })

    await vi.runAllTimersAsync()

    expect(refreshAccessToken).toHaveBeenCalledTimes(1)
    expect(refreshAccessToken).toHaveBeenCalledWith('expired-jwt')
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(fetchMock.mock.calls[1][1]?.headers).toEqual(
      expect.objectContaining({
        Authorization: 'Bearer fresh-jwt',
      }),
    )
    expect(onStreamError).not.toHaveBeenCalled()
    expect(events).toHaveLength(1)
    expect(events[0].status).toBe(JOB_STATUS.DONE)
  })

  it('fails fast without looping if post-refresh retry still returns 401', async () => {
    const refreshAccessToken = vi.fn(async () => 'still-bad-jwt')
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(new Response(null, { status: 401 }))

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      getAccessToken: () => 'expired-jwt',
      refreshAccessToken,
      fetchImpl: fetchMock,
    })
    const onStreamError = vi.fn()

    transport.connect('job-401-twice', {
      onEvent: vi.fn(),
      onStreamError,
    })

    await vi.runAllTimersAsync()

    expect(refreshAccessToken).toHaveBeenCalledTimes(1)
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(onStreamError).toHaveBeenCalledTimes(1)
    expect(onStreamError).toHaveBeenCalledWith(expect.stringMatching(/401|auth/i))
  })

  it('allows long healthy jobs that reconnect periodically behind a proxy timeout without hitting the flapping cap', async () => {
    let callCount = 0
    const fetchMock = vi.fn<typeof fetch>().mockImplementation(async () => {
      callCount += 1
      // Simulate proxy keeping each stream open ~65s before recycling, finishing on call 12
      const status =
        callCount < 12 ? JOB_STATUS.TRANSCRIBING : JOB_STATUS.DONE
      const progress = Math.min(100, callCount * 8)
      const payload = JSON.stringify({
        job_id: 'job-long',
        lesson_id: 'lesson-long',
        status,
        progress,
        updated_at: '2026-12-01T00:00:00.000Z',
      })
      const encoder = new TextEncoder()
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          controller.enqueue(encoder.encode(`data: ${payload}\n\n`))
          if (callCount < 12) {
            setTimeout(() => controller.close(), 65_000)
          } else {
            controller.close()
          }
        },
      })
      return new Response(stream, {
        status: 200,
        headers: { 'Content-Type': 'text/event-stream' },
      })
    })

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      maxReconnectAttempts: 2,
      maxTotalReconnectAttempts: 3,
      reconnectWindowMs: 60_000,
      reconnectDelayMs: 100,
      fetchImpl: fetchMock,
    })
    const events: JobProgressEvent[] = []
    const onStreamError = vi.fn()

    transport.connect('job-long', {
      onEvent: (event) => {
        events.push(event)
      },
      onStreamError,
    })

    await vi.runAllTimersAsync()

    expect(onStreamError).not.toHaveBeenCalled()
    expect(fetchMock).toHaveBeenCalledTimes(12)
    expect(events.at(-1)?.status).toBe(JOB_STATUS.DONE)
  })

  it('schedules reconnect instead of failing permanently when refreshAccessToken throws a transient error', async () => {
    const donePayload = JSON.stringify({
      job_id: 'job-transient-refresh',
      lesson_id: 'lesson-tr',
      status: JOB_STATUS.DONE,
      progress: 100,
      updated_at: '2026-12-01T00:00:00.000Z',
    })

    const refreshAccessToken = vi
      .fn<() => Promise<string | null>>()
      .mockRejectedValueOnce(new Error('503 auth service temporarily unavailable'))
      .mockResolvedValueOnce('fresh-jwt')

    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(createSseResponse([`data: ${donePayload}\n\n`]))

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      getAccessToken: () => 'expired-jwt',
      refreshAccessToken,
      reconnectDelayMs: 100,
      fetchImpl: fetchMock,
    })

    const events: JobProgressEvent[] = []
    const onStreamError = vi.fn()

    transport.connect('job-transient-refresh', {
      onEvent: (event) => {
        events.push(event)
      },
      onStreamError,
    })

    await vi.runAllTimersAsync()

    expect(refreshAccessToken).toHaveBeenCalledTimes(2)
    expect(fetchMock).toHaveBeenCalledTimes(3)
    expect(onStreamError).not.toHaveBeenCalled()
    expect(events.at(-1)?.status).toBe(JOB_STATUS.DONE)
  })

  it('does not retry or call onStreamError if disconnected while refreshAccessToken is in flight', async () => {
    const deferred: { resolve: ((token: string | null) => void) | null } = {
      resolve: null,
    }
    const refreshAccessToken = vi.fn(
      () =>
        new Promise<string | null>((resolve) => {
          deferred.resolve = resolve
        }),
    )
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(new Response(null, { status: 401 }))

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      getAccessToken: () => 'expired-jwt',
      refreshAccessToken,
      fetchImpl: fetchMock,
    })
    const onStreamError = vi.fn()

    const disconnect = transport.connect('job-disc-refresh', {
      onEvent: vi.fn(),
      onStreamError,
    })

    await vi.advanceTimersByTimeAsync(10)
    expect(refreshAccessToken).toHaveBeenCalledTimes(1)

    disconnect()
    deferred.resolve?.('late-fresh-jwt')
    await vi.runAllTimersAsync()

    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(onStreamError).not.toHaveBeenCalled()
  })

  it('rejects SSE frames whose job_id does not match the connected job and narrows non-string optional fields', async () => {
    const foreignPayload = JSON.stringify({
      job_id: 'other-job',
      lesson_id: 'lesson-other',
      status: JOB_STATUS.DONE,
      progress: 100,
      updated_at: '2026-12-01T00:00:00.000Z',
    })
    const malformedOptionalPayload = JSON.stringify({
      job_id: 'job-target',
      lesson_id: 'lesson-target',
      status: JOB_STATUS.FAILED,
      progress: 40,
      message: { nested: 'not-a-string' },
      error: { code: 'BAD_OBJECT' },
      updated_at: '2026-12-01T00:00:00.000Z',
    })

    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      createSseResponse([
        `data: ${foreignPayload}\n\n`,
        `data: ${malformedOptionalPayload}\n\n`,
      ]),
    )

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      fetchImpl: fetchMock,
    })

    const events: JobProgressEvent[] = []
    transport.connect('job-target', {
      onEvent: (event) => {
        events.push(event)
      },
      onStreamError: vi.fn(),
    })

    await vi.runAllTimersAsync()

    expect(events).toHaveLength(1)
    expect(events[0].jobId).toBe('job-target')
    expect(events[0].message).toBeUndefined()
    expect(events[0].error).toBeNull()
  })

  it('does not trigger false SSE reconnect loops when callbacks.onEvent throws synchronously', async () => {
    const donePayload = JSON.stringify({
      job_id: 'job-throw-cb',
      lesson_id: 'lesson-cb',
      status: JOB_STATUS.DONE,
      progress: 100,
      updated_at: '2026-12-01T00:00:00.000Z',
    })

    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(createSseResponse([`data: ${donePayload}\n\n`]))

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      maxReconnectAttempts: 3,
      reconnectDelayMs: 50,
      fetchImpl: fetchMock,
    })
    const onStreamError = vi.fn()

    transport.connect('job-throw-cb', {
      onEvent: () => {
        throw new Error('downstream observer boom')
      },
      onStreamError,
    })

    await vi.runAllTimersAsync()

    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(onStreamError).not.toHaveBeenCalled()
  })

  it('keeps the stream open when the subscriber drops an out-of-order terminal event', async () => {
    const frame = (status: string, version: number, seq: number) =>
      `data: ${JSON.stringify({
        job_id: 'job-ooo',
        lesson_id: 'lesson-ooo',
        status,
        progress: 10,
        version,
        seq,
      })}\n\n`

    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      createSseResponse([
        frame(JOB_STATUS.PENDING, 6, 10),
        frame(JOB_STATUS.FAILED, 5, 9),
        frame(JOB_STATUS.DOWNLOADING, 6, 11),
      ]),
    )
    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      fetchImpl: fetchMock,
    })

    const statuses: string[] = []
    const onConnected = vi.fn()
    const disconnect = transport.connect('job-ooo', {
      onEvent: (event) => {
        statuses.push(event.status)
        // Simulate the subject dropping the stale FAILED (version 5 < 6)
        return event.status !== JOB_STATUS.FAILED
      },
      onStreamError: vi.fn(),
      onConnected,
    })

    await vi.advanceTimersByTimeAsync(0)

    expect(onConnected).toHaveBeenCalledTimes(1)
    expect(statuses).toEqual([
      JOB_STATUS.PENDING,
      JOB_STATUS.FAILED,
      JOB_STATUS.DOWNLOADING,
    ])
    disconnect()
  })

  it('falls back to polling GET /jobs/{id} when the SSE route returns 404', async () => {
    const jobJson = (status: string, version: number) =>
      new Response(
        JSON.stringify({
          job_id: 'job-poll',
          lesson_id: 'lesson-poll',
          status,
          attempt: 1,
          max_attempts: 3,
          version,
          error: null,
          error_kind: null,
          cancel_requested: false,
          created_at: '2026-12-02T03:00:00Z',
          updated_at: '2026-12-02T03:00:01Z',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      )
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(null, { status: 404 }))
      .mockResolvedValueOnce(jobJson(JOB_STATUS.PENDING, 1))
      .mockResolvedValueOnce(jobJson(JOB_STATUS.TRANSCRIBING, 2))
      .mockResolvedValueOnce(jobJson(JOB_STATUS.DONE, 3))

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      getAccessToken: () => 'jwt',
      pollIntervalMs: 1000,
      fetchImpl: fetchMock,
    })
    const events: JobProgressEvent[] = []
    const onStreamError = vi.fn()
    const onConnected = vi.fn()
    transport.connect('job-poll', {
      onEvent: (event) => {
        events.push(event)
      },
      onStreamError,
      onConnected,
    })

    await vi.advanceTimersByTimeAsync(0)
    expect(fetchMock.mock.calls[1]?.[0]).toBe(
      'http://localhost:8000/api/v1/jobs/job-poll',
    )
    expect(onConnected).toHaveBeenCalledTimes(1)
    expect(events.at(-1)).toMatchObject({
      status: JOB_STATUS.PENDING,
      version: 1,
      seq: null,
    })

    await vi.advanceTimersByTimeAsync(1000)
    await vi.advanceTimersByTimeAsync(1000)
    expect(events.map((e) => e.status)).toEqual([
      JOB_STATUS.PENDING,
      JOB_STATUS.TRANSCRIBING,
      JOB_STATUS.DONE,
    ])
    expect(events.at(-1)?.progress).toBe(100)
    expect(onStreamError).not.toHaveBeenCalled()

    // DONE ends polling
    await vi.advanceTimersByTimeAsync(5000)
    expect(fetchMock).toHaveBeenCalledTimes(4)
  })

  it('reports a missing job when both the SSE route and GET /jobs/{id} return 404', async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(new Response(null, { status: 404 }))
    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      fetchImpl: fetchMock,
    })
    const onStreamError = vi.fn()
    transport.connect('job-missing', { onEvent: vi.fn(), onStreamError })

    await vi.advanceTimersByTimeAsync(0)
    expect(onStreamError).toHaveBeenCalledWith('Job was not found.')
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('keeps polling after a transient token-refresh failure and skips unchanged snapshots', async () => {
    const jobJson = (status: string, version: number) =>
      new Response(
        JSON.stringify({
          job_id: 'job-refresh',
          lesson_id: 'lesson-refresh',
          status,
          version,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      )
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(null, { status: 404 }))
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(jobJson(JOB_STATUS.PENDING, 1))
      .mockResolvedValueOnce(jobJson(JOB_STATUS.PENDING, 1))
      .mockResolvedValueOnce(jobJson(JOB_STATUS.DOWNLOADING, 2))
    const refreshAccessToken = vi
      .fn<(stale?: string | null) => Promise<string | null>>()
      .mockRejectedValueOnce(new Error('network down'))

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      getAccessToken: () => 'expired-jwt',
      refreshAccessToken,
      pollIntervalMs: 1000,
      reconnectDelayMs: 500,
      fetchImpl: fetchMock,
    })
    const onEvent = vi.fn()
    const onStreamError = vi.fn()
    transport.connect('job-refresh', { onEvent, onStreamError })

    await vi.advanceTimersByTimeAsync(0)
    expect(refreshAccessToken).toHaveBeenCalledTimes(1)
    expect(onStreamError).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(500) // backoff poll -> PENDING v1
    await vi.advanceTimersByTimeAsync(1000) // same PENDING v1 -> skipped
    await vi.advanceTimersByTimeAsync(1000) // DOWNLOADING v2
    expect(onEvent.mock.calls.map(([event]) => event.status)).toEqual([
      JOB_STATUS.PENDING,
      JOB_STATUS.DOWNLOADING,
    ])
    expect(onStreamError).not.toHaveBeenCalled()
  })

  it('retains last known progress across reconnects and derives stage progress on cold terminal polls', async () => {
    const jobJson = (
      jobId: string,
      status: string,
      version: number,
      attempt = 1,
      cancelRequested = false,
    ) =>
      new Response(
        JSON.stringify({
          job_id: jobId,
          lesson_id: `lesson-${jobId}`,
          status,
          attempt,
          max_attempts: 3,
          version,
          error: status === JOB_STATUS.FAILED ? 'Whisper failed' : null,
          error_kind: status === JOB_STATUS.FAILED ? 'PERMANENT' : null,
          cancel_requested: cancelRequested,
          created_at: '2026-12-02T03:00:00Z',
          updated_at: '2026-12-02T03:00:05Z',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      )

    // 1. Reconnect case: first connect sees TRANSCRIBING (50%), disconnects,
    //    second connect immediately sees FAILED (attempt 2) -> keeps 50%
    const fetchReconnect = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(null, { status: 404 }))
      .mockResolvedValueOnce(jobJson('job-reconn', JOB_STATUS.TRANSCRIBING, 3, 2))
      .mockResolvedValueOnce(new Response(null, { status: 404 }))
      .mockResolvedValueOnce(jobJson('job-reconn', JOB_STATUS.FAILED, 4, 2))

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      pollIntervalMs: 1000,
      fetchImpl: fetchReconnect,
    })

    const firstEvents: JobProgressEvent[] = []
    const disconnectFirst = transport.connect('job-reconn', {
      onEvent: (e) => {
        firstEvents.push(e)
      },
      onStreamError: vi.fn(),
    })
    await vi.advanceTimersByTimeAsync(0)
    expect(firstEvents.at(-1)?.progress).toBe(50)
    disconnectFirst()

    const secondEvents: JobProgressEvent[] = []
    transport.connect('job-reconn', {
      onEvent: (e) => {
        secondEvents.push(e)
      },
      onStreamError: vi.fn(),
    })
    await vi.advanceTimersByTimeAsync(0)
    expect(secondEvents.at(-1)).toMatchObject({
      status: JOB_STATUS.FAILED,
      progress: 50,
    })

    // 2. Cold first-poll-is-terminal case: attempt 1, version 4 (PENDING->DOWNLOADING->TRANSCRIBING->FAILED) -> 50%
    const fetchCold = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(null, { status: 404 }))
      .mockResolvedValueOnce(jobJson('job-cold', JOB_STATUS.FAILED, 4, 1))
    const coldTransport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      pollIntervalMs: 1000,
      fetchImpl: fetchCold,
    })
    const coldEvents: JobProgressEvent[] = []
    coldTransport.connect('job-cold', {
      onEvent: (e) => {
        coldEvents.push(e)
      },
      onStreamError: vi.fn(),
    })
    await vi.advanceTimersByTimeAsync(0)
    expect(coldEvents.at(-1)).toMatchObject({
      status: JOB_STATUS.FAILED,
      progress: 50,
    })

    // 3. Cold CANCELLED poll: cancel_requested=true subtracts 2 (v4 -> DOWNLOADING 20%);
    //    cancel_requested=false subtracts 1 (v2 -> PENDING 5%), and reset() clears cached progress.
    const fetchCancelled = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(null, { status: 404 }))
      .mockResolvedValueOnce(jobJson('job-cancel-run', JOB_STATUS.CANCELLED, 4, 1, true))
      .mockResolvedValueOnce(new Response(null, { status: 404 }))
      .mockResolvedValueOnce(jobJson('job-cancel-pend', JOB_STATUS.CANCELLED, 2, 1, false))
    const cancelTransport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      pollIntervalMs: 1000,
      fetchImpl: fetchCancelled,
    })
    const cancelRunEvents: JobProgressEvent[] = []
    cancelTransport.connect('job-cancel-run', {
      onEvent: (e) => {
        cancelRunEvents.push(e)
      },
      onStreamError: vi.fn(),
    })
    await vi.advanceTimersByTimeAsync(0)
    expect(cancelRunEvents.at(-1)).toMatchObject({
      status: JOB_STATUS.CANCELLED,
      progress: 20,
    })

    const cancelPendEvents: JobProgressEvent[] = []
    cancelTransport.connect('job-cancel-pend', {
      onEvent: (e) => {
        cancelPendEvents.push(e)
      },
      onStreamError: vi.fn(),
    })
    await vi.advanceTimersByTimeAsync(0)
    expect(cancelPendEvents.at(-1)).toMatchObject({
      status: JOB_STATUS.CANCELLED,
      progress: 5,
    })

    cancelTransport.reset()
  })

  it('aborts the active poll request when failPolling triggers', async () => {
    const observedSignals: AbortSignal[] = []
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockImplementationOnce(async () => new Response(null, { status: 404 }))
      .mockImplementationOnce(async (_url, init) => {
        if (init?.signal) {
          observedSignals.push(init.signal)
        }
        return new Response(null, { status: 404 })
      })

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      fetchImpl: fetchMock,
    })
    const onStreamError = vi.fn()
    transport.connect('job-fail-abort', { onEvent: vi.fn(), onStreamError })

    await vi.advanceTimersByTimeAsync(0)
    expect(onStreamError).toHaveBeenCalledWith('Job was not found.')
    expect(observedSignals).toHaveLength(1)
    expect(observedSignals[0]?.aborted).toBe(true)
  })

  it('exercises the 404 SSE -> GET /jobs/{id} polling fallback end-to-end against pure wall-clock MockHttpClient', async () => {
    const mockClient = new MockHttpClient({
      latencyMs: 0,
      jobStepIntervalMs: 1000,
    })
    const lesson = await mockClient.post<LessonDetailResponseDto>('/lessons', {
      title: 'Mock Polled Lesson',
      source_type: MEDIA_SOURCE_KINDS.YOUTUBE,
      media_path: 'https://youtu.be/mock-poll',
      level: LESSON_LEVELS.B1,
    })
    const createdJob = await mockClient.post<JobResponseDto>(
      `/lessons/${encodeURIComponent(lesson.id)}/jobs`,
    )

    // Repeated GETs at the same timestamp must be pure reads (identical status/version)
    const read1 = await mockClient.get<JobResponseDto>(
      `/jobs/${encodeURIComponent(createdJob.job_id)}`,
    )
    const read2 = await mockClient.get<JobResponseDto>(
      `/jobs/${encodeURIComponent(createdJob.job_id)}`,
    )
    expect(read1).toEqual(read2)
    expect(read1.status).toBe(JOB_STATUS.PENDING)
    expect(read1.version).toBe(1)

    const fetchAgainstMock = vi.fn<typeof fetch>(async (input) => {
      const url = typeof input === 'string' ? input : input.toString()
      const path = new URL(url).pathname.replace(/^\/api\/v1/, '')
      if (path.endsWith('/events')) {
        return new Response(null, { status: 404 })
      }
      try {
        const dto = await mockClient.get<JobResponseDto>(path)
        return new Response(JSON.stringify(dto), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      } catch (error) {
        const status = error instanceof ApiError ? error.status : 500
        return new Response(null, { status })
      }
    })

    // Two concurrent subscribers polling twice as fast (500ms) as wall-clock stage
    // transitions (1000ms) must NOT race the job to DONE early, and dedupe must
    // suppress repeated unchanged snapshots.
    const transportA = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      pollIntervalMs: 500,
      fetchImpl: fetchAgainstMock,
    })
    const transportB = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      pollIntervalMs: 500,
      fetchImpl: fetchAgainstMock,
    })

    const eventsA: JobProgressEvent[] = []
    const eventsB: JobProgressEvent[] = []
    const onStreamError = vi.fn()
    transportA.connect(createdJob.job_id, {
      onEvent: (event) => {
        eventsA.push(event)
      },
      onStreamError,
    })
    transportB.connect(createdJob.job_id, {
      onEvent: (event) => {
        eventsB.push(event)
      },
      onStreamError,
    })

    // At 2000ms (2 wall-clock steps), job must be at TRANSCRIBING — NOT DONE
    await vi.advanceTimersByTimeAsync(2000)
    expect(eventsA.at(-1)?.status).toBe(JOB_STATUS.TRANSCRIBING)
    expect(eventsB.at(-1)?.status).toBe(JOB_STATUS.TRANSCRIBING)

    // Advance remaining 2000ms -> reaches DONE at 4000ms
    await vi.advanceTimersByTimeAsync(2000)

    const expectedTimeline = [
      [JOB_STATUS.PENDING, 5, 1],
      [JOB_STATUS.DOWNLOADING, 20, 2],
      [JOB_STATUS.TRANSCRIBING, 50, 3],
      [JOB_STATUS.SEGMENTING, 85, 4],
      [JOB_STATUS.DONE, 100, 5],
    ]
    expect(onStreamError).not.toHaveBeenCalled()
    expect(eventsA.map((e) => [e.status, e.progress, e.version])).toEqual(
      expectedTimeline,
    )
    expect(eventsB.map((e) => [e.status, e.progress, e.version])).toEqual(
      expectedTimeline,
    )
  })

  it('prefers server-supplied progress on GET /jobs/{id} when present and avoids guessing stage on cold retried terminal polls', async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(null, { status: 404 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            job_id: 'job-with-progress',
            lesson_id: 'lesson-p',
            status: JOB_STATUS.FAILED,
            attempt: 2,
            max_attempts: 3,
            version: 7,
            progress: 63,
            error: 'Whisper timeout',
            error_kind: 'TRANSIENT',
            cancel_requested: false,
            created_at: '2026-12-02T03:00:00Z',
            updated_at: '2026-12-02T03:01:00Z',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(new Response(null, { status: 404 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            job_id: 'job-retried-cold',
            lesson_id: 'lesson-r',
            status: JOB_STATUS.FAILED,
            attempt: 2,
            max_attempts: 3,
            version: 7,
            error: 'Retry failed',
            error_kind: 'PERMANENT',
            cancel_requested: false,
            created_at: '2026-12-02T03:00:00Z',
            updated_at: '2026-12-02T03:01:00Z',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      pollIntervalMs: 1000,
      fetchImpl: fetchMock,
    })

    const withProgressEvents: JobProgressEvent[] = []
    transport.connect('job-with-progress', {
      onEvent: (e) => {
        withProgressEvents.push(e)
      },
      onStreamError: vi.fn(),
    })
    await vi.advanceTimersByTimeAsync(0)
    expect(withProgressEvents.at(-1)).toMatchObject({
      status: JOB_STATUS.FAILED,
      progress: 63,
    })

    const coldRetryEvents: JobProgressEvent[] = []
    transport.connect('job-retried-cold', {
      onEvent: (e) => {
        coldRetryEvents.push(e)
      },
      onStreamError: vi.fn(),
    })
    await vi.advanceTimersByTimeAsync(0)
    expect(coldRetryEvents.at(-1)).toMatchObject({
      status: JOB_STATUS.FAILED,
      progress: 0,
    })
  })

  it('emits Cancelling message on polled cancel_requested and clears remembered progress when isRetry is true', async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      // Attempt 1: 404 SSE -> polled TRANSCRIBING with cancel_requested=true -> FAILED
      .mockResolvedValueOnce(new Response(null, { status: 404 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            job_id: 'job-retry-clear',
            lesson_id: 'lesson-1',
            status: JOB_STATUS.TRANSCRIBING,
            attempt: 1,
            max_attempts: 3,
            version: 3,
            error: null,
            error_kind: null,
            cancel_requested: true,
            created_at: '2026-12-04T00:00:00Z',
            updated_at: '2026-12-04T00:00:01Z',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            job_id: 'job-retry-clear',
            lesson_id: 'lesson-1',
            status: JOB_STATUS.FAILED,
            attempt: 1,
            max_attempts: 3,
            version: 4,
            error: 'Worker crashed',
            error_kind: 'TRANSIENT',
            cancel_requested: false,
            created_at: '2026-12-04T00:00:00Z',
            updated_at: '2026-12-04T00:00:02Z',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      // Attempt 2 (isRetry: true): 404 SSE -> immediate FAILED must report 0%, not stale 50%
      .mockResolvedValueOnce(new Response(null, { status: 404 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            job_id: 'job-retry-clear',
            lesson_id: 'lesson-1',
            status: JOB_STATUS.FAILED,
            attempt: 2,
            max_attempts: 3,
            version: 6,
            error: 'Queue failure on retry',
            error_kind: 'TRANSIENT',
            cancel_requested: false,
            created_at: '2026-12-04T00:00:00Z',
            updated_at: '2026-12-04T00:00:03Z',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )

    const transport = new SseJobTransport({
      baseUrl: 'http://localhost:8000/api/v1',
      pollIntervalMs: 1000,
      fetchImpl: fetchMock,
    })

    const attempt1Events: JobProgressEvent[] = []
    transport.connect('job-retry-clear', {
      onEvent: (e) => {
        attempt1Events.push(e)
      },
      onStreamError: vi.fn(),
    })

    await vi.advanceTimersByTimeAsync(0)
    expect(attempt1Events[0]).toMatchObject({
      status: JOB_STATUS.TRANSCRIBING,
      progress: 50,
      message: 'Cancelling',
    })

    await vi.advanceTimersByTimeAsync(1000)
    expect(attempt1Events.at(-1)).toMatchObject({
      status: JOB_STATUS.FAILED,
      progress: 50,
    })

    const attempt2Events: JobProgressEvent[] = []
    transport.connect(
      'job-retry-clear',
      {
        onEvent: (e) => {
          attempt2Events.push(e)
        },
        onStreamError: vi.fn(),
      },
      { isRetry: true },
    )
    await vi.advanceTimersByTimeAsync(0)
    expect(attempt2Events.at(-1)).toMatchObject({
      status: JOB_STATUS.FAILED,
      progress: 0,
    })
  })
})
