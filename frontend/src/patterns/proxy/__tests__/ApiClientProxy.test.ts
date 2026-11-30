import { afterEach, describe, expect, it, vi } from 'vitest'
import { API_MODES, type ApiMode } from '@/config/env'
import type { AuthTokens, TokenPairResponseDto } from '@/types'
import { ApiClientProxy } from '../ApiClientProxy'
import { ApiError } from '../ApiError'
import type {
  IApiClient,
  ProxyAuthBridge,
  ProxyNotifier,
  RequestConfig,
} from '../IApiClient'

interface RecordedCall {
  method: 'GET' | 'POST' | 'PUT' | 'DELETE'
  path: string
  body?: unknown
  config?: RequestConfig
}

type FakeHandler = (
  call: RecordedCall,
) => Promise<unknown> | unknown

class FakeHttpClient implements IApiClient {
  public readonly calls: RecordedCall[] = []
  private readonly handler: FakeHandler

  constructor(handler: FakeHandler) {
    this.handler = handler
  }

  public async get<T>(path: string, config?: RequestConfig): Promise<T> {
    const call: RecordedCall = { method: 'GET', path, config }
    this.calls.push(call)
    return (await this.handler(call)) as T
  }

  public async post<T>(
    path: string,
    body?: unknown,
    config?: RequestConfig,
  ): Promise<T> {
    const call: RecordedCall = { method: 'POST', path, body, config }
    this.calls.push(call)
    return (await this.handler(call)) as T
  }

  public async put<T>(
    path: string,
    body?: unknown,
    config?: RequestConfig,
  ): Promise<T> {
    const call: RecordedCall = { method: 'PUT', path, body, config }
    this.calls.push(call)
    return (await this.handler(call)) as T
  }

  public async delete<T>(path: string, config?: RequestConfig): Promise<T> {
    const call: RecordedCall = { method: 'DELETE', path, config }
    this.calls.push(call)
    return (await this.handler(call)) as T
  }
}

interface ProxyTestHarness {
  proxy: ApiClientProxy
  realClient: FakeHttpClient
  mockClient: FakeHttpClient
  authState: {
    accessToken: string | null
    refreshToken: string | null
  }
  updateTokensSpy: ReturnType<typeof vi.fn<(tokens: AuthTokens) => void>>
  clearSessionSpy: ReturnType<typeof vi.fn<() => void>>
  notifyErrorSpy: ReturnType<typeof vi.fn<(error: ApiError) => void>>
}

function createHarness(
  realHandler: FakeHandler,
  options?: {
    mode?: ApiMode
    accessToken?: string | null
    refreshToken?: string | null
  },
): ProxyTestHarness {
  const mode: ApiMode = options?.mode ?? API_MODES.REAL
  const authState = {
    accessToken:
      options && 'accessToken' in options
        ? (options.accessToken ?? null)
        : 'initial-access-token',
    refreshToken:
      options && 'refreshToken' in options
        ? (options.refreshToken ?? null)
        : 'initial-refresh-token',
  }

  const updateTokensSpy = vi.fn<(tokens: AuthTokens) => void>((tokens) => {
    authState.accessToken = tokens.accessToken
    authState.refreshToken = tokens.refreshToken
  })
  const clearSessionSpy = vi.fn<() => void>(() => {
    authState.accessToken = null
    authState.refreshToken = null
  })
  const notifyErrorSpy = vi.fn<(error: ApiError) => void>()

  const authBridge: ProxyAuthBridge = {
    getAccessToken: () => authState.accessToken,
    getRefreshToken: () => authState.refreshToken,
    updateTokens: updateTokensSpy,
    clearSession: clearSessionSpy,
  }
  const notifier: ProxyNotifier = {
    notifyError: notifyErrorSpy,
  }

  const realClient = new FakeHttpClient(realHandler)
  const mockClient = new FakeHttpClient(() => ({ mocked: true }))

  const proxy = new ApiClientProxy({
    realClient,
    mockClient,
    getApiMode: () => mode,
    authBridge,
    notifier,
  })

  return {
    proxy,
    realClient,
    mockClient,
    authState,
    updateTokensSpy,
    clearSessionSpy,
    notifyErrorSpy,
  }
}

/**
 * Auto-grader for Design Pattern #15 — Proxy Pattern (`ApiClientProxy`).
 * Complete TODO(Step 1) through TODO(Step 4) in `ApiClientProxy.ts` until all 7 tests pass!
 */
describe('ApiClientProxy (Design Pattern #15 Auto-Grader)', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it('[Step 1] Protection Proxy: attaches Authorization Bearer header and respects skipAuth: true', async () => {
    const { proxy, realClient } = createHarness(() => ({ ok: true }), {
      accessToken: 'jwt-secret-123',
    })

    await proxy.get('/lessons')
    await proxy.post(
      '/auth/login',
      { email: 'learner@example.com', password: 'password123' },
      { skipAuth: true },
    )

    expect(realClient.calls).toHaveLength(2)
    expect(realClient.calls[0].config?.headers?.Authorization).toBe(
      'Bearer jwt-secret-123',
    )
    expect(
      realClient.calls[1].config?.headers?.Authorization,
    ).toBeUndefined()
  })

  it('[Step 2] Caching Proxy: caches GET responses within cacheTtlMs and refetches after TTL expires', async () => {
    vi.useFakeTimers()
    let counter = 0
    const { proxy, realClient } = createHarness(() => {
      counter += 1
      return { items: [`lesson-${counter}`] }
    })

    const first = await proxy.get<{ items: string[] }>('/lessons', {
      cacheTtlMs: 30_000,
    })
    const second = await proxy.get<{ items: string[] }>('/lessons', {
      cacheTtlMs: 30_000,
    })

    expect(first).toEqual({ items: ['lesson-1'] })
    expect(second).toEqual({ items: ['lesson-1'] })
    expect(realClient.calls).toHaveLength(1)

    vi.advanceTimersByTime(30_001)

    const third = await proxy.get<{ items: string[] }>('/lessons', {
      cacheTtlMs: 30_000,
    })
    expect(third).toEqual({ items: ['lesson-2'] })
    expect(realClient.calls).toHaveLength(2)
  })

  it('[Step 2] Caching Proxy: invalidates matching GET cache entries after POST/PUT/DELETE mutations', async () => {
    let lessonsFetchCount = 0
    let profileFetchCount = 0

    const { proxy, realClient } = createHarness((call) => {
      if (call.method === 'GET' && call.path === '/lessons') {
        lessonsFetchCount += 1
        return { version: lessonsFetchCount }
      }
      if (call.method === 'GET' && call.path === '/profile') {
        profileFetchCount += 1
        return { version: profileFetchCount }
      }
      if (call.method === 'POST' && call.path === '/lessons') {
        return { id: 'created-1' }
      }
      return { ok: true }
    })

    await proxy.get('/lessons', { cacheTtlMs: 60_000 })
    await proxy.get('/profile', { cacheTtlMs: 60_000 })
    await proxy.post('/lessons', { title: 'New Dictation' })

    const refreshedLessons = await proxy.get<{ version: number }>('/lessons', {
      cacheTtlMs: 60_000,
    })
    const cachedProfile = await proxy.get<{ version: number }>('/profile', {
      cacheTtlMs: 60_000,
    })

    expect(refreshedLessons).toEqual({ version: 2 })
    expect(cachedProfile).toEqual({ version: 1 })
    expect(
      realClient.calls.filter(
        (call) => call.method === 'GET' && call.path === '/lessons',
      ),
    ).toHaveLength(2)
    expect(
      realClient.calls.filter(
        (call) => call.method === 'GET' && call.path === '/profile',
      ),
    ).toHaveLength(1)
  })

  it('[Step 3 + 4b] Smart Refresh Proxy: coalesces 3 concurrent 401 responses into a single POST /auth/refresh call and replays all 3', async () => {
    let refreshCallCount = 0

    const { proxy, updateTokensSpy, clearSessionSpy } = createHarness(
      async (call) => {
        if (call.method === 'POST' && call.path === '/auth/refresh') {
          refreshCallCount += 1
          await Promise.resolve()
          const refreshed: TokenPairResponseDto = {
            access_token: 'fresh-access-token',
            refresh_token: 'fresh-refresh-token',
            token_type: 'bearer',
          }
          return refreshed
        }

        if (call.config?.headers?.Authorization !== 'Bearer fresh-access-token') {
          throw new ApiError({
            status: 401,
            code: 'TOKEN_EXPIRED',
            message: 'Access token expired.',
          })
        }

        return { endpoint: call.path, ok: true }
      },
      {
        accessToken: 'expired-access-token',
        refreshToken: 'valid-refresh-token',
      },
    )

    const results = await Promise.all([
      proxy.get<{ endpoint: string; ok: boolean }>('/lessons'),
      proxy.get<{ endpoint: string; ok: boolean }>('/auth/me'),
      proxy.get<{ endpoint: string; ok: boolean }>('/progress'),
    ])

    expect(results).toEqual([
      { endpoint: '/lessons', ok: true },
      { endpoint: '/auth/me', ok: true },
      { endpoint: '/progress', ok: true },
    ])
    expect(refreshCallCount).toBe(1)
    expect(updateTokensSpy).toHaveBeenCalledTimes(1)
    expect(updateTokensSpy).toHaveBeenCalledWith({
      accessToken: 'fresh-access-token',
      refreshToken: 'fresh-refresh-token',
      tokenType: 'bearer',
    })
    expect(clearSessionSpy).not.toHaveBeenCalled()
  })

  it('[Step 3 + 4b] Smart Refresh Proxy: clears session and notifies error when /auth/refresh fails without looping', async () => {
    let refreshCallCount = 0

    const { proxy, clearSessionSpy, notifyErrorSpy } = createHarness(
      (call) => {
        if (call.method === 'POST' && call.path === '/auth/refresh') {
          refreshCallCount += 1
          throw new ApiError({
            status: 401,
            code: 'INVALID_TOKEN',
            message: 'Refresh token revoked.',
          })
        }

        throw new ApiError({
          status: 401,
          code: 'TOKEN_EXPIRED',
          message: 'Access token expired.',
        })
      },
      {
        accessToken: 'expired-access-token',
        refreshToken: 'revoked-refresh-token',
      },
    )

    await expect(proxy.get('/lessons')).rejects.toMatchObject({
      status: 401,
      code: 'INVALID_TOKEN',
    })

    expect(refreshCallCount).toBe(1)
    expect(clearSessionSpy).toHaveBeenCalledTimes(1)
    expect(notifyErrorSpy).toHaveBeenCalledTimes(1)
  })

  it('[Step 4b] Smart Refresh Proxy: does NOT trigger /auth/refresh on 401 when skipAuth is true', async () => {
    let refreshCallCount = 0

    const { proxy, clearSessionSpy, notifyErrorSpy } = createHarness((call) => {
      if (call.path === '/auth/refresh') {
        refreshCallCount += 1
      }
      throw new ApiError({
        status: 401,
        code: 'INVALID_CREDENTIALS',
        message: 'Invalid email or password.',
      })
    })

    await expect(
      proxy.post(
        '/auth/login',
        { email: 'learner@example.com', password: 'wrong' },
        { skipAuth: true, silentError: true },
      ),
    ).rejects.toMatchObject({
      status: 401,
      code: 'INVALID_CREDENTIALS',
    })

    expect(refreshCallCount).toBe(0)
    expect(clearSessionSpy).not.toHaveBeenCalled()
    expect(notifyErrorSpy).not.toHaveBeenCalled()

    await expect(
      proxy.post(
        '/auth/login',
        { email: 'learner@example.com', password: 'wrong' },
        { skipAuth: true },
      ),
    ).rejects.toMatchObject({
      status: 401,
      code: 'INVALID_CREDENTIALS',
    })

    expect(refreshCallCount).toBe(0)
    expect(notifyErrorSpy).toHaveBeenCalledTimes(1)
  })

  it('[Step 4a + 4b] Resilience Proxy: retries transient retryable errors up to configured retries and notifies when exhausted', async () => {
    let transientAttempts = 0
    let alwaysFailAttempts = 0

    const { proxy, notifyErrorSpy } = createHarness((call) => {
      if (call.path === '/flaky') {
        transientAttempts += 1
        if (transientAttempts <= 2) {
          throw new ApiError({
            status: 503,
            code: 'HTTP_503',
            message: 'Temporary overload.',
          })
        }
        return { recovered: true }
      }

      alwaysFailAttempts += 1
      throw new ApiError({
        status: 503,
        code: 'HTTP_503',
        message: 'Service down.',
      })
    })

    const recovered = await proxy.get<{ recovered: boolean }>('/flaky', {
      retries: 2,
      retryDelayMs: 0,
    })
    expect(recovered).toEqual({ recovered: true })
    expect(transientAttempts).toBe(3)
    expect(notifyErrorSpy).not.toHaveBeenCalled()

    await expect(
      proxy.get('/down', { retries: 1, retryDelayMs: 0 }),
    ).rejects.toMatchObject({
      status: 503,
      code: 'HTTP_503',
    })
    expect(alwaysFailAttempts).toBe(2)
    expect(notifyErrorSpy).toHaveBeenCalledTimes(1)
  })
})
