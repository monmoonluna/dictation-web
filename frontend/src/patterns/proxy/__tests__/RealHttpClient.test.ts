import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  normalizeUnknownError,
  parseFastApiError,
} from '../ApiError'
import { RealHttpClient } from '../RealHttpClient'

function createJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('ApiError & FastAPI error parsing', () => {
  it('parses FastAPI DomainError detail objects', () => {
    const error = parseFastApiError(401, {
      detail: {
        code: 'INVALID_TOKEN',
        message: 'Token signature has expired.',
      },
    })

    expect(error).toBeInstanceOf(ApiError)
    expect(error.status).toBe(401)
    expect(error.code).toBe('INVALID_TOKEN')
    expect(error.message).toBe('Token signature has expired.')
    expect(error.isUnauthorized).toBe(true)
    expect(error.isRetryable).toBe(false)
  })

  it('surfaces the first field issue from backend unified 422 responses', () => {
    const error = parseFastApiError(422, {
      detail: {
        code: 'VALIDATION_ERROR',
        message: 'The request body is not valid',
        fields: [
          {
            field: 'password',
            message: 'String should have at least 8 characters',
          },
          { field: 'email', message: 'value is not a valid email address' },
        ],
      },
    })

    expect(error.code).toBe('VALIDATION_ERROR')
    expect(error.message).toBe(
      'password: String should have at least 8 characters',
    )

    const withoutFields = parseFastApiError(422, {
      detail: {
        code: 'VALIDATION_ERROR',
        message: 'The request body is not valid',
        fields: [],
      },
    })
    expect(withoutFields.message).toBe('The request body is not valid')
  })

  it('falls back cleanly to HTTP_<status> when payload does not match the unified error envelope', () => {
    const fallback503 = parseFastApiError(503, null)
    expect(fallback503.status).toBe(503)
    expect(fallback503.code).toBe('HTTP_503')
    expect(fallback503.message).toBe('Request failed with status 503.')
    expect(fallback503.isRetryable).toBe(true)

    const fallback500 = parseFastApiError(500, 'raw html error')
    expect(fallback500.code).toBe('HTTP_500')
    expect(fallback500.message).toBe('Request failed with status 500.')
  })

  it('normalizes AbortError and network errors into retryable ApiError instances', () => {
    const timeoutError = normalizeUnknownError(
      new DOMException('The operation was aborted.', 'AbortError'),
    )
    expect(timeoutError.status).toBe(408)
    expect(timeoutError.code).toBe('REQUEST_TIMEOUT')
    expect(timeoutError.isRetryable).toBe(true)

    const networkError = normalizeUnknownError(new TypeError('Failed to fetch'))
    expect(networkError.status).toBe(0)
    expect(networkError.code).toBe('NETWORK_ERROR')
    expect(networkError.isNetworkError).toBe(true)
    expect(networkError.isRetryable).toBe(true)
  })
})

describe('RealHttpClient', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it('builds URLs with query parameters and sends JSON headers', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      createJsonResponse([{ id: 'lesson-1' }]),
    )
    const client = new RealHttpClient({
      baseUrl: 'http://localhost:8000/api/v1/',
      fetchImpl: fetchMock,
    })

    const result = await client.get<Array<{ id: string }>>('/lessons', {
      query: { level: 'B1', limit: 20, offset: 20, ignored: undefined },
      headers: { Authorization: 'Bearer test-token' },
    })

    expect(result).toEqual([{ id: 'lesson-1' }])
    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [calledUrl, calledInit] = fetchMock.mock.calls[0]
    expect(calledUrl).toBe(
      'http://localhost:8000/api/v1/lessons?level=B1&limit=20&offset=20',
    )
    expect(calledInit?.method).toBe('GET')
    expect(calledInit?.headers).toMatchObject({
      Accept: 'application/json',
      Authorization: 'Bearer test-token',
    })
  })

  it('preserves FormData body without forcing Content-Type: application/json', async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(createJsonResponse({ job_id: 'job-99' }, 201))
    const client = new RealHttpClient({
      baseUrl: 'http://localhost:8000/api/v1',
      fetchImpl: fetchMock,
    })

    const formData = new FormData()
    formData.append('title', 'Podcast Episode 1')

    const response = await client.post<{ job_id: string }>(
      '/lessons/upload',
      formData,
    )

    expect(response).toEqual({ job_id: 'job-99' })
    const [, calledInit] = fetchMock.mock.calls[0]
    expect(calledInit?.body).toBe(formData)
    expect(
      (calledInit?.headers as Record<string, string>)['Content-Type'],
    ).toBeUndefined()
  })

  it('throws a parsed ApiError on non-2xx HTTP responses and handles 204 No Content', async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(
        createJsonResponse(
          {
            detail: {
              code: 'INVALID_CREDENTIALS',
              message: 'Invalid email or password.',
            },
          },
          401,
        ),
      )

    const client = new RealHttpClient({
      baseUrl: 'http://localhost:8000/api/v1',
      fetchImpl: fetchMock,
    })

    await expect(client.delete('/lessons/lesson-1')).resolves.toBeUndefined()
    await expect(
      client.post('/auth/login', { email: 'a@b.com', password: 'wrong' }),
    ).rejects.toMatchObject({
      status: 401,
      code: 'INVALID_CREDENTIALS',
      message: 'Invalid email or password.',
    })
  })

  it('aborts hung requests with 408 REQUEST_TIMEOUT when timeoutMs elapses', async () => {
    vi.useFakeTimers()

    const fetchMock = vi.fn<typeof fetch>().mockImplementation(
      (_input, init) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => {
            reject(new DOMException('The operation was aborted.', 'AbortError'))
          })
        }),
    )

    const client = new RealHttpClient({
      baseUrl: 'http://localhost:8000/api/v1',
      fetchImpl: fetchMock,
    })

    const pending = client.get('/lessons', { timeoutMs: 200 })
    const expectation = expect(pending).rejects.toMatchObject({
      status: 408,
      code: 'REQUEST_TIMEOUT',
      isRetryable: true,
    })

    await vi.advanceTimersByTimeAsync(205)
    await expectation
  })

  it('distinguishes caller AbortSignal cancellation (REQUEST_ABORTED) from timeout and supports PATCH', async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockImplementationOnce(
        (_input, init) =>
          new Promise<Response>((_resolve, reject) => {
            init?.signal?.addEventListener('abort', () => {
              reject(new DOMException('The operation was aborted.', 'AbortError'))
            })
          }),
      )
      .mockResolvedValueOnce(
        createJsonResponse({ id: 'u1', full_name: 'Updated Name' }),
      )

    const client = new RealHttpClient({
      baseUrl: 'http://localhost:8000/api/v1',
      fetchImpl: fetchMock,
    })

    const controller = new AbortController()
    const pending = client.get('/lessons', { signal: controller.signal })
    controller.abort()

    await expect(pending).rejects.toMatchObject({
      status: 0,
      code: 'REQUEST_ABORTED',
      isAborted: true,
      isRetryable: false,
    })

    const patched = await client.patch<{ id: string; full_name: string }>(
      '/users/me',
      { full_name: 'Updated Name' },
    )
    expect(patched).toEqual({ id: 'u1', full_name: 'Updated Name' })
    expect(fetchMock.mock.calls[1]?.[1]?.method).toBe('PATCH')
  })

  it('returns a Blob without forcing Accept: application/json when responseType is blob', async () => {
    const audioBytes = new Uint8Array([82, 73, 70, 70])
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(audioBytes, {
        status: 200,
        headers: { 'Content-Type': 'audio/wav' },
      }),
    )

    const client = new RealHttpClient({
      baseUrl: 'http://localhost:8000/api/v1',
      fetchImpl: fetchMock,
    })

    const blob = await client.get<Blob>('/lessons/lesson-1/media', {
      responseType: 'blob',
    })

    expect(blob.type).toBe('audio/wav')
    expect(blob.size).toBe(4)
    expect([...new Uint8Array(await blob.arrayBuffer())]).toEqual([
      ...audioBytes,
    ])
    const headers = fetchMock.mock.calls[0]?.[1]?.headers as Record<
      string,
      string
    >
    expect(headers.Accept).not.toBe('application/json')
  })

  it('parses FastAPI JSON error detail even when responseType is blob', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      createJsonResponse(
        {
          detail: {
            code: 'LESSON_NOT_FOUND',
            message: 'Media missing',
          },
        },
        404,
      ),
    )

    const client = new RealHttpClient({
      baseUrl: 'http://localhost:8000/api/v1',
      fetchImpl: fetchMock,
    })

    await expect(
      client.get<Blob>('/lessons/missing/media', { responseType: 'blob' }),
    ).rejects.toMatchObject({
      status: 404,
      code: 'LESSON_NOT_FOUND',
      message: 'Media missing',
    })
  })

  it('parses flat Practice API error envelopes { detail: string, code?: string }', async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        createJsonResponse(
          {
            detail: 'Cloze mode is not supported yet',
            code: 'MODE_NOT_SUPPORTED',
          },
          422,
        ),
      )
      .mockResolvedValueOnce(
        createJsonResponse({ detail: 'Session not found' }, 404),
      )

    const client = new RealHttpClient({
      baseUrl: 'http://localhost:8000/api/v1',
      fetchImpl: fetchMock,
    })

    await expect(
      client.post('/practice/sessions', { mode: 'cloze' }),
    ).rejects.toMatchObject({
      status: 422,
      code: 'MODE_NOT_SUPPORTED',
      message: 'Cloze mode is not supported yet',
    })

    await expect(
      client.post('/practice/sessions/missing/finish'),
    ).rejects.toMatchObject({
      status: 404,
      code: 'HTTP_404',
      message: 'Session not found',
    })
  })
})
