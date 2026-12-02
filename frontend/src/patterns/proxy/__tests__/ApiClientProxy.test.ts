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
  method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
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

  public async patch<T>(
    path: string,
    body?: unknown,
    config?: RequestConfig,
  ): Promise<T> {
    const call: RecordedCall = { method: 'PATCH', path, body, config }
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
    maxCacheEntries?: number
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
    maxCacheEntries: options?.maxCacheEntries,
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
 * Covers Steps 1-4 of `ApiClientProxy.ts` plus production and review regressions.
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
      proxy.get<{ endpoint: string; ok: boolean }>('/users/me'),
      proxy.get<{ endpoint: string; ok: boolean }>('/progress'),
    ])

    expect(results).toEqual([
      { endpoint: '/lessons', ok: true },
      { endpoint: '/users/me', ok: true },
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

  it('[Production] preserves lowercase authorization header and replaces stale header on 401 replay', async () => {
    const { proxy, realClient } = createHarness(
      (call) => {
        if (call.method === 'POST' && call.path === '/auth/refresh') {
          const refreshed: TokenPairResponseDto = {
            access_token: 'brand-new-token',
            refresh_token: 'brand-new-refresh',
            token_type: 'bearer',
          }
          return refreshed
        }

        const headers = call.config?.headers ?? {}
        if (headers.Authorization === 'Bearer brand-new-token') {
          return { replayed: true }
        }

        throw new ApiError({
          status: 401,
          code: 'TOKEN_EXPIRED',
          message: 'Expired',
        })
      },
      {
        accessToken: 'store-token',
        refreshToken: 'valid-refresh',
      },
    )

    const result = await proxy.get<{ replayed: boolean }>('/users/me', {
      headers: { authorization: 'Bearer stale-explicit-token' },
    })

    expect(result).toEqual({ replayed: true })
    expect(realClient.calls[0]?.config?.headers).toEqual({
      authorization: 'Bearer stale-explicit-token',
    })
    expect(realClient.calls[2]?.config?.headers).toEqual({
      Authorization: 'Bearer brand-new-token',
    })
  })

  it('[Production] enforces segment-safe cache invalidation, PATCH invalidation, and bounded LRU eviction', async () => {
    let counts: Record<string, number> = {}
    const { proxy } = createHarness(
      (call) => {
        if (call.method === 'GET') {
          counts[call.path] = (counts[call.path] ?? 0) + 1
          return { path: call.path, hit: counts[call.path] }
        }
        return { updated: true }
      },
      { maxCacheEntries: 2 },
    )

    // Segment boundary check: POST /lessons must NOT evict /lessons-archive
    await proxy.get('/lessons', { cacheTtlMs: 60_000 })
    await proxy.get('/lessons-archive', { cacheTtlMs: 60_000 })
    await proxy.post('/lessons', { title: 'New' })

    expect(
      await proxy.get('/lessons', { cacheTtlMs: 60_000 }),
    ).toEqual({ path: '/lessons', hit: 2 })
    expect(
      await proxy.get('/lessons-archive', { cacheTtlMs: 60_000 }),
    ).toEqual({ path: '/lessons-archive', hit: 1 })

    // LRU bound check (maxCacheEntries: 2): adding /users/me evicts oldest (/lessons)
    await proxy.get('/users/me', { cacheTtlMs: 60_000 })
    expect(
      await proxy.get('/lessons', { cacheTtlMs: 60_000 }),
    ).toEqual({ path: '/lessons', hit: 3 })

    // PATCH /users/me must invalidate cached GET /users/me
    await proxy.patch('/users/me', { full_name: 'Neko' })
    expect(
      await proxy.get('/users/me', { cacheTtlMs: 60_000 }),
    ).toEqual({ path: '/users/me', hit: 2 })

    counts = {}
  })

  it('[Production] does not retry or emit error notifications for aborted requests', async () => {
    let attempts = 0
    const { proxy, notifyErrorSpy } = createHarness(() => {
      attempts += 1
      throw new ApiError({
        status: 0,
        code: 'REQUEST_ABORTED',
        message: 'The request was cancelled.',
        isNetworkError: false,
      })
    })

    const controller = new AbortController()
    controller.abort()

    await expect(
      proxy.get('/lessons', {
        retries: 3,
        retryDelayMs: 50,
        signal: controller.signal,
      }),
    ).rejects.toMatchObject({
      code: 'REQUEST_ABORTED',
      isAborted: true,
    })

    expect(attempts).toBe(1)
    expect(notifyErrorSpy).not.toHaveBeenCalled()
  })

  it('[Production] clears session only when 401 replay still returns 401, not on replay 500 errors', async () => {
    const serverErrorHarness = createHarness(
      (call) => {
        if (call.method === 'POST' && call.path === '/auth/refresh') {
          const refreshed: TokenPairResponseDto = {
            access_token: 'fresh-token',
            refresh_token: 'fresh-refresh',
            token_type: 'bearer',
          }
          return refreshed
        }
        if (call.config?.headers?.Authorization === 'Bearer fresh-token') {
          throw new ApiError({
            status: 500,
            code: 'INTERNAL_ERROR',
            message: 'Server error on replay.',
          })
        }
        throw new ApiError({
          status: 401,
          code: 'TOKEN_EXPIRED',
          message: 'Expired.',
        })
      },
      { accessToken: 'expired-token', refreshToken: 'valid-refresh' },
    )

    await expect(serverErrorHarness.proxy.get('/lessons')).rejects.toMatchObject(
      { status: 500 },
    )
    expect(serverErrorHarness.clearSessionSpy).not.toHaveBeenCalled()
    expect(serverErrorHarness.notifyErrorSpy).toHaveBeenCalledTimes(1)

    const revokedReplayHarness = createHarness(
      (call) => {
        if (call.method === 'POST' && call.path === '/auth/refresh') {
          const refreshed: TokenPairResponseDto = {
            access_token: 'fresh-but-blocked',
            refresh_token: 'fresh-refresh',
            token_type: 'bearer',
          }
          return refreshed
        }
        throw new ApiError({
          status: 401,
          code: 'USER_INACTIVE',
          message: 'Account disabled.',
        })
      },
      { accessToken: 'expired-token', refreshToken: 'valid-refresh' },
    )

    await expect(
      revokedReplayHarness.proxy.get('/lessons'),
    ).rejects.toMatchObject({ status: 401, code: 'USER_INACTIVE' })
    expect(revokedReplayHarness.clearSessionSpy).toHaveBeenCalledTimes(1)
    expect(revokedReplayHarness.notifyErrorSpy).toHaveBeenCalledTimes(1)
  })

  it('[Review #3] preserves original 401 error for guests without an active session instead of reporting SESSION_EXPIRED', async () => {
    let refreshCalls = 0
    const { proxy, clearSessionSpy, notifyErrorSpy } = createHarness(
      (call) => {
        if (call.path === '/auth/refresh') {
          refreshCalls += 1
        }
        throw new ApiError({
          status: 401,
          code: 'UNAUTHORIZED',
          message: 'Authentication required to view private lessons.',
        })
      },
      { accessToken: null, refreshToken: null },
    )

    await expect(proxy.get('/lessons')).rejects.toMatchObject({
      status: 401,
      code: 'UNAUTHORIZED',
      message: 'Authentication required to view private lessons.',
    })
    expect(refreshCalls).toBe(0)
    expect(clearSessionSpy).not.toHaveBeenCalled()
    expect(notifyErrorSpy).toHaveBeenCalledTimes(1)
  })

  it('[Review #4] applies configured retries to the post-refresh 401 replay request', async () => {
    let replayAttempts = 0
    const { proxy, notifyErrorSpy } = createHarness(
      (call) => {
        if (call.method === 'POST' && call.path === '/auth/refresh') {
          const refreshed: TokenPairResponseDto = {
            access_token: 'fresh-token',
            refresh_token: 'fresh-refresh',
            token_type: 'bearer',
          }
          return refreshed
        }

        if (call.config?.headers?.Authorization === 'Bearer fresh-token') {
          replayAttempts += 1
          if (replayAttempts === 1) {
            throw new ApiError({
              status: 503,
              code: 'HTTP_503',
              message: 'Temporary replay failure.',
            })
          }
          return { recoveredAfterRefreshAndRetry: true }
        }

        throw new ApiError({
          status: 401,
          code: 'TOKEN_EXPIRED',
          message: 'Expired.',
        })
      },
      { accessToken: 'expired-token', refreshToken: 'valid-refresh' },
    )

    const result = await proxy.get<{ recoveredAfterRefreshAndRetry: boolean }>(
      '/lessons',
      { retries: 2, retryDelayMs: 0 },
    )

    expect(result).toEqual({ recoveredAfterRefreshAndRetry: true })
    expect(replayAttempts).toBe(2)
    expect(notifyErrorSpy).not.toHaveBeenCalled()
  })

  it('[Review #5] keeps the session when /auth/refresh fails with a network or 5xx error', async () => {
    const outcomes: ApiError[] = [
      new ApiError({
        status: 503,
        code: 'HTTP_503',
        message: 'Backend restarting.',
      }),
      new ApiError({
        status: 0,
        code: 'NETWORK_ERROR',
        message: 'Failed to fetch',
        isNetworkError: true,
      }),
    ]

    for (const refreshFailure of outcomes) {
      const { proxy, authState, clearSessionSpy, notifyErrorSpy } =
        createHarness(
          (call) => {
            if (call.method === 'POST' && call.path === '/auth/refresh') {
              throw refreshFailure
            }
            throw new ApiError({
              status: 401,
              code: 'TOKEN_EXPIRED',
              message: 'Expired.',
            })
          },
          { accessToken: 'expired-token', refreshToken: 'valid-refresh' },
        )

      await expect(proxy.get('/lessons')).rejects.toMatchObject({
        code: refreshFailure.code,
      })
      expect(clearSessionSpy).not.toHaveBeenCalled()
      expect(authState.refreshToken).toBe('valid-refresh')
      expect(notifyErrorSpy).toHaveBeenCalledTimes(1)
    }
  })

  it('[Review #5] clears the session when /auth/refresh is rejected with 403 (inactive account)', async () => {
    const { proxy, clearSessionSpy } = createHarness(
      (call) => {
        if (call.method === 'POST' && call.path === '/auth/refresh') {
          throw new ApiError({
            status: 403,
            code: 'INACTIVE_USER',
            message: 'Account disabled.',
          })
        }
        throw new ApiError({
          status: 401,
          code: 'TOKEN_EXPIRED',
          message: 'Expired.',
        })
      },
      { accessToken: 'expired-token', refreshToken: 'valid-refresh' },
    )

    await expect(proxy.get('/lessons')).rejects.toMatchObject({ status: 403 })
    expect(clearSessionSpy).toHaveBeenCalledTimes(1)
  })

  it('[Review #6] replays a late 401 with the already-rotated token instead of refreshing twice', async () => {
    let refreshCalls = 0
    let releaseSlow: () => void = () => {}
    const slowGate = new Promise<void>((resolve) => {
      releaseSlow = resolve
    })

    const { proxy, clearSessionSpy } = createHarness(
      async (call) => {
        if (call.method === 'POST' && call.path === '/auth/refresh') {
          refreshCalls += 1
          const refreshed: TokenPairResponseDto = {
            access_token: 'fresh-token',
            refresh_token: 'fresh-refresh',
            token_type: 'bearer',
          }
          return refreshed
        }

        if (call.config?.headers?.Authorization === 'Bearer fresh-token') {
          return { path: call.path, ok: true }
        }

        if (call.path === '/slow') {
          await slowGate
        }
        throw new ApiError({
          status: 401,
          code: 'TOKEN_EXPIRED',
          message: 'Expired.',
        })
      },
      { accessToken: 'expired-token', refreshToken: 'valid-refresh' },
    )

    // /slow leaves with the expired token but its 401 arrives after /fast refreshed.
    const slowRequest = proxy.get('/slow')
    expect(await proxy.get('/fast')).toEqual({ path: '/fast', ok: true })

    releaseSlow()
    expect(await slowRequest).toEqual({ path: '/slow', ok: true })
    expect(refreshCalls).toBe(1)
    expect(clearSessionSpy).not.toHaveBeenCalled()
  })

  it('[Review #7] does not cache a GET response that resolves after a mutation invalidated it', async () => {
    let getCount = 0
    let releaseFirstGet: () => void = () => {}
    const firstGetGate = new Promise<void>((resolve) => {
      releaseFirstGet = resolve
    })

    const { proxy } = createHarness(async (call) => {
      if (call.method === 'GET') {
        getCount += 1
        const version = getCount
        if (version === 1) {
          await firstGetGate
        }
        return { version }
      }
      return { created: true }
    })

    const staleRead = proxy.get('/lessons', { cacheTtlMs: 60_000 })
    await proxy.post('/lessons', { title: 'New lesson' })
    releaseFirstGet()

    expect(await staleRead).toEqual({ version: 1 })
    expect(await proxy.get('/lessons', { cacheTtlMs: 60_000 })).toEqual({
      version: 2,
    })
    // The fresh response is cached normally.
    expect(await proxy.get('/lessons', { cacheTtlMs: 60_000 })).toEqual({
      version: 2,
    })
    expect(getCount).toBe(2)
  })

  it('[Review] does not resurrect tokens if the user logs out while /auth/refresh is in flight', async () => {
    let markRefreshStarted: () => void = () => {}
    const refreshStarted = new Promise<void>((resolve) => {
      markRefreshStarted = resolve
    })
    let releaseRefresh: () => void = () => {}
    const refreshGate = new Promise<void>((resolve) => {
      releaseRefresh = resolve
    })

    const { proxy, authState, updateTokensSpy } = createHarness(
      async (call) => {
        if (call.method === 'POST' && call.path === '/auth/refresh') {
          markRefreshStarted()
          await refreshGate
          const refreshed: TokenPairResponseDto = {
            access_token: 'resurrected-access-token',
            refresh_token: 'resurrected-refresh-token',
            token_type: 'bearer',
          }
          return refreshed
        }

        throw new ApiError({
          status: 401,
          code: 'TOKEN_EXPIRED',
          message: 'Expired.',
        })
      },
      {
        accessToken: 'expired-token',
        refreshToken: 'old-refresh-token',
      },
    )

    const pendingRequest = proxy.get('/lessons', { silentError: true })
    await refreshStarted

    // User clicks Sign out while refresh is genuinely in flight
    authState.accessToken = null
    authState.refreshToken = null
    releaseRefresh()

    await expect(pendingRequest).rejects.toMatchObject({
      status: 401,
      code: 'SESSION_EXPIRED',
    })
    expect(updateTokensSpy).not.toHaveBeenCalled()
    expect(authState.accessToken).toBeNull()
    expect(authState.refreshToken).toBeNull()
  })

  it('[Review] does not clear a newer session when a stale 401 replay fails with 401', async () => {
    let markReplayStarted: () => void = () => {}
    const replayStarted = new Promise<void>((resolve) => {
      markReplayStarted = resolve
    })
    let releaseReplay: () => void = () => {}
    const replayGate = new Promise<void>((resolve) => {
      releaseReplay = resolve
    })

    const { proxy, authState, clearSessionSpy } = createHarness(
      async (call) => {
        if (call.method === 'POST' && call.path === '/auth/refresh') {
          const refreshed: TokenPairResponseDto = {
            access_token: 'account-a-rotated',
            refresh_token: 'account-a-refresh-2',
            token_type: 'bearer',
          }
          return refreshed
        }

        if (call.config?.headers?.Authorization === 'Bearer account-a-rotated') {
          markReplayStarted()
          await replayGate
          throw new ApiError({
            status: 401,
            code: 'TOKEN_REVOKED',
            message: 'Old account token revoked.',
          })
        }

        throw new ApiError({
          status: 401,
          code: 'TOKEN_EXPIRED',
          message: 'Expired.',
        })
      },
      {
        accessToken: 'account-a-expired',
        refreshToken: 'account-a-refresh-1',
      },
    )

    const pendingRequest = proxy.get('/lessons', { silentError: true })
    await replayStarted

    // While Account A's replay is in flight, user switches to Account B
    authState.accessToken = 'account-b-live'
    authState.refreshToken = 'account-b-refresh'
    releaseReplay()

    await expect(pendingRequest).rejects.toMatchObject({
      status: 401,
      code: 'TOKEN_REVOKED',
    })
    expect(clearSessionSpy).not.toHaveBeenCalled()
    expect(authState.accessToken).toBe('account-b-live')
    expect(authState.refreshToken).toBe('account-b-refresh')
  })

  it('refreshAccessToken reuses currentToken when staleToken is null, rethrows transient 503, and notifies SESSION_EXPIRED on 401 refresh rejection', async () => {
    let refreshMode: '503' | '401' | 'ok' = 'ok'
    let refreshCalls = 0
    const { proxy, authState, clearSessionSpy, notifyErrorSpy } = createHarness(
      async ({ method, path }) => {
        if (method === 'POST' && path === '/auth/refresh') {
          refreshCalls += 1
          if (refreshMode === '503') {
            throw new ApiError({
              status: 503,
              code: 'SERVICE_UNAVAILABLE',
              message: 'Auth temporarily down.',
            })
          }
          if (refreshMode === '401') {
            throw new ApiError({
              status: 401,
              code: 'INVALID_TOKEN',
              message: 'Refresh token revoked.',
            })
          }
          return {
            access_token: 'rotated-access',
            refresh_token: 'rotated-refresh',
            token_type: 'bearer',
          }
        }
        return { ok: true }
      },
      {
        accessToken: 'live-access-token',
        refreshToken: 'live-refresh-token',
      },
    )

    // 1. staleToken === null should reuse already-present currentToken without calling /auth/refresh
    const reused = await proxy.refreshAccessToken(null)
    expect(reused).toBe('live-access-token')
    expect(refreshCalls).toBe(0)

    // 2. Transient 503 during /auth/refresh must rethrow (keeping session alive)
    refreshMode = '503'
    await expect(
      proxy.refreshAccessToken('live-access-token'),
    ).rejects.toMatchObject({ status: 503, code: 'SERVICE_UNAVAILABLE' })
    expect(clearSessionSpy).not.toHaveBeenCalled()
    expect(authState.accessToken).toBe('live-access-token')

    // 3. 401 rejection clears session, notifies SESSION_EXPIRED once, and returns null
    refreshMode = '401'
    const rejected = await proxy.refreshAccessToken('live-access-token')
    expect(rejected).toBeNull()
    expect(clearSessionSpy).toHaveBeenCalledTimes(1)
    expect(notifyErrorSpy).toHaveBeenCalledWith(
      expect.objectContaining({ code: 'SESSION_EXPIRED' }),
    )
  })

  it('emits only one error toast when a REST request and refreshAccessToken share the same failing 401 refresh', async () => {
    const deferred: { rejectRefresh: ((error: unknown) => void) | null } = {
      rejectRefresh: null,
    }
    let refreshCalls = 0
    const { proxy, clearSessionSpy, notifyErrorSpy } = createHarness(
      async ({ method, path }) => {
        if (method === 'POST' && path === '/auth/refresh') {
          refreshCalls += 1
          return await new Promise<never>((_resolve, reject) => {
            deferred.rejectRefresh = reject
          })
        }
        throw new ApiError({
          status: 401,
          code: 'TOKEN_EXPIRED',
          message: 'Access token expired.',
        })
      },
      { accessToken: 'expired-access', refreshToken: 'revoked-refresh' },
    )

    const restPromise = proxy.get('/lessons')
    // Wait a microtask so REST 401 enters handleUnauthorized()
    await Promise.resolve()
    const sseRefreshPromise = proxy.refreshAccessToken('expired-access')

    deferred.rejectRefresh?.(
      new ApiError({
        status: 401,
        code: 'INVALID_TOKEN',
        message: 'Refresh token revoked.',
      }),
    )

    await expect(restPromise).rejects.toMatchObject({ status: 401 })
    await expect(sseRefreshPromise).resolves.toBeNull()
    expect(refreshCalls).toBe(1)
    expect(clearSessionSpy).toHaveBeenCalledTimes(1)
    expect(notifyErrorSpy).toHaveBeenCalledTimes(1)
  })

  it('notifies SESSION_EXPIRED once when refreshAccessToken clears an access-only session without refreshToken', async () => {
    const { proxy, clearSessionSpy, notifyErrorSpy } = createHarness(
      () => ({ ok: true }),
      { accessToken: 'stale-access-only', refreshToken: null },
    )

    const token = await proxy.refreshAccessToken('stale-access-only')
    expect(token).toBeNull()
    expect(clearSessionSpy).toHaveBeenCalledTimes(1)
    expect(notifyErrorSpy).toHaveBeenCalledTimes(1)
    expect(notifyErrorSpy).toHaveBeenCalledWith(
      expect.objectContaining({ code: 'SESSION_EXPIRED' }),
    )
  })

  it('refreshes 401 on protected blob requests and skips memory cache for blob responses', async () => {
    let mediaCalls = 0
    const { proxy } = createHarness(
      (call) => {
        if (call.method === 'POST' && call.path === '/auth/refresh') {
          const refreshed: TokenPairResponseDto = {
            access_token: 'fresh-media-token',
            refresh_token: 'fresh-refresh-token',
            token_type: 'bearer',
          }
          return refreshed
        }

        if (call.path === '/lessons/lesson-1/media') {
          mediaCalls += 1
          if (call.config?.headers?.Authorization !== 'Bearer fresh-media-token') {
            throw new ApiError({
              status: 401,
              code: 'INVALID_TOKEN',
              message: 'Access token expired.',
            })
          }
          return new Blob([new Uint8Array([1, 2, 3, 4])], { type: 'audio/wav' })
        }

        return {}
      },
      { accessToken: 'expired-media-token', refreshToken: 'valid-refresh' },
    )

    const first = await proxy.get<Blob>('/lessons/lesson-1/media', {
      responseType: 'blob',
      cacheTtlMs: 30_000,
    })
    const second = await proxy.get<Blob>('/lessons/lesson-1/media', {
      responseType: 'blob',
      cacheTtlMs: 30_000,
    })

    expect(first).toBeInstanceOf(Blob)
    expect(second).toBeInstanceOf(Blob)
    // Call 1 = 401 with expired token, Call 2 = replay after refresh, Call 3 = second uncached blob fetch
    expect(mediaCalls).toBe(3)
  })
})
