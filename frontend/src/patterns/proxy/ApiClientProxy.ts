import { API_MODES, type ApiMode } from '@/config/env'
import type { TokenPairResponseDto } from '@/types'
import { ApiError, normalizeUnknownError } from './ApiError'
import type {
  ApiClientProxyDependencies,
  IApiClient,
  ProxyAuthBridge,
  ProxyNotifier,
  RequestConfig,
} from './IApiClient'

interface CacheEntry {
  value: unknown
  expiresAt: number
}

const DEFAULT_RETRY_DELAY_MS = 250

/**
 * Design Pattern #15 — Proxy Pattern (Protection + Caching + Smart Refresh + Resilience).
 *
 * GUIDED HAND-CODING STARTER (Option A):
 * Implement the 4 TODO sections below and watch the auto-grader turn green:
 *   npx vitest --watch src/patterns/proxy/__tests__/ApiClientProxy.test.ts
 *
 *   - TODO(Step 1): attachAuthHeader()       -> Protection Proxy (Bearer token injection)
 *   - TODO(Step 2): readCache / writeCache / invalidateCache -> Caching Proxy (TTL + invalidation)
 *   - TODO(Step 3): handleUnauthorized()     -> Single-Flight 401 Refresh Lock (refreshPromise)
 *   - TODO(Step 4): executeWithRetry() & executeRequest()    -> Retry + 401 Replay + Error Toast
 */
export class ApiClientProxy implements IApiClient {
  private readonly realClient: IApiClient
  private readonly mockClient: IApiClient
  private readonly getApiMode: () => ApiMode
  private readonly authBridge: ProxyAuthBridge
  private readonly notifier: ProxyNotifier
  private readonly cache: Map<string, CacheEntry>
  private refreshPromise: Promise<string> | null

  constructor(deps: ApiClientProxyDependencies) {
    this.realClient = deps.realClient
    this.mockClient = deps.mockClient
    this.getApiMode = deps.getApiMode
    this.authBridge = deps.authBridge
    this.notifier = deps.notifier
    this.cache = new Map<string, CacheEntry>()
    this.refreshPromise = null
  }

  public async get<T>(path: string, config?: RequestConfig): Promise<T> {
    const cacheKey = this.buildCacheKey(path, config)
    const cached = this.readCache<T>(cacheKey)
    if (cached !== undefined) {
      return cached
    }

    const data = await this.executeRequest<T>(
      (client, reqConfig) => client.get<T>(path, reqConfig),
      config,
    )

    if (config?.cacheTtlMs && config.cacheTtlMs > 0) {
      this.writeCache(cacheKey, data, config.cacheTtlMs)
    }

    return data
  }

  public async post<T>(
    path: string,
    body?: unknown,
    config?: RequestConfig,
  ): Promise<T> {
    const data = await this.executeRequest<T>(
      (client, reqConfig) => client.post<T>(path, body, reqConfig),
      config,
    )
    this.invalidateCache(
      config?.invalidatePrefix ?? this.extractResourcePrefix(path),
    )
    return data
  }

  public async put<T>(
    path: string,
    body?: unknown,
    config?: RequestConfig,
  ): Promise<T> {
    const data = await this.executeRequest<T>(
      (client, reqConfig) => client.put<T>(path, body, reqConfig),
      config,
    )
    this.invalidateCache(
      config?.invalidatePrefix ?? this.extractResourcePrefix(path),
    )
    return data
  }

  public async delete<T>(path: string, config?: RequestConfig): Promise<T> {
    const data = await this.executeRequest<T>(
      (client, reqConfig) => client.delete<T>(path, reqConfig),
      config,
    )
    this.invalidateCache(
      config?.invalidatePrefix ?? this.extractResourcePrefix(path),
    )
    return data
  }

  /**
   * TODO(Step 2c) — Cache Invalidation:
   * - If `prefix` is omitted (undefined or empty), clear the entire `this.cache`.
   * - Otherwise, iterate over keys in `this.cache`. Remember each key is formatted
   *   as `${mode}:${path}` (see `buildCacheKey`), so extract the path portion after
   *   the first `:` and delete any entry whose path starts with `prefix`.
   */
  public invalidateCache(prefix?: string): void {
    void prefix
    void this.cache
  }

  /**
   * Routes transparently between RealHttpClient and MockHttpClient based on current app mode.
   */
  private resolveTarget(): IApiClient {
    return this.getApiMode() === API_MODES.REAL
      ? this.realClient
      : this.mockClient
  }

  private buildCacheKey(path: string, config?: RequestConfig): string {
    const mode = this.getApiMode()
    const normalizedPath = path.startsWith('/') ? path : `/${path}`

    if (!config?.query) {
      return `${mode}:${normalizedPath}`
    }

    const sortedEntries = Object.entries(config.query)
      .filter(([, value]) => value !== undefined && value !== null)
      .sort(([a], [b]) => a.localeCompare(b))

    if (sortedEntries.length === 0) {
      return `${mode}:${normalizedPath}`
    }

    const queryString = sortedEntries
      .map(([key, value]) => `${key}=${String(value)}`)
      .join('&')
    return `${mode}:${normalizedPath}?${queryString}`
  }

  private extractResourcePrefix(path: string): string {
    const cleanPath = (path.split('?')[0] ?? path).replace(/^\/+/, '')
    const firstSegment = cleanPath.split('/')[0] ?? ''
    return firstSegment ? `/${firstSegment}` : '/'
  }

  private sleep(delayMs: number): Promise<void> {
    if (delayMs <= 0) {
      return Promise.resolve()
    }
    return new Promise((resolve) => {
      globalThis.setTimeout(resolve, delayMs)
    })
  }

  /**
   * TODO(Step 1) — Protection Proxy (Auth Header Injection):
   * 1. If `config?.skipAuth` is true, return `{ ...config }` unchanged.
   * 2. Check whether `config?.headers` already defines an `Authorization` header
   *    (case-insensitive). If so, return `{ ...config }` unchanged.
   * 3. Read `const accessToken = this.authBridge.getAccessToken()`.
   *    If present, return a new `RequestConfig` with:
   *      headers: { ...config?.headers, Authorization: `Bearer ${accessToken}` }
   * 4. Otherwise return `{ ...config }`.
   */
  private attachAuthHeader(config?: RequestConfig): RequestConfig {
    void this.authBridge
    return { ...config }
  }

  /**
   * TODO(Step 2a) — Caching Proxy (Read with TTL Check):
   * 1. Look up `key` in `this.cache`. If missing, return `undefined`.
   * 2. If `Date.now() >= entry.expiresAt`, delete `key` from `this.cache` and return `undefined`.
   * 3. Otherwise return `entry.value as T`.
   */
  private readCache<T>(key: string): T | undefined {
    void key
    void this.cache
    return undefined
  }

  /**
   * TODO(Step 2b) — Caching Proxy (Write Entry):
   * Store `{ value, expiresAt: Date.now() + ttlMs }` in `this.cache` under `key`.
   */
  private writeCache(key: string, value: unknown, ttlMs: number): void {
    void key
    void value
    void ttlMs
    void this.cache
  }

  /**
   * TODO(Step 3) — Smart Refresh Proxy (Single-Flight 401 Lock):
   * Prevents N concurrent 401 responses from triggering N simultaneous `/auth/refresh` calls.
   * 1. If `this.refreshPromise` is already non-null, return `this.refreshPromise` immediately!
   * 2. Read `const refreshToken = this.authBridge.getRefreshToken()`.
   *    If missing, call `this.authBridge.clearSession()` and throw a 401 `ApiError`
   *    (code: `'SESSION_EXPIRED'`).
   * 3. Assign `this.refreshPromise = (async () => { ... })()`:
   *    - Inside `try`:
   *      Call `this.resolveTarget().post<TokenPairResponseDto>('/auth/refresh', { refresh_token: refreshToken }, { skipAuth: true })`.
   *      Call `this.authBridge.updateTokens({ accessToken: pair.access_token, refreshToken: pair.refresh_token, tokenType: pair.token_type })`.
   *      Return `pair.access_token`.
   *    - Inside `catch (error)`:
   *      Call `this.authBridge.clearSession()` and rethrow `normalizeUnknownError(error)`.
   *    - Inside `finally`:
   *      Reset `this.refreshPromise = null` so future expirations can refresh again.
   * 4. Return `this.refreshPromise`.
   */
  private handleUnauthorized(): Promise<string> {
    const _unusedTokenTypeHint: TokenPairResponseDto | null = null
    void _unusedTokenTypeHint
    void this.refreshPromise
    return Promise.reject(
      new ApiError({
        status: 401,
        code: 'REFRESH_NOT_IMPLEMENTED',
        message: 'Implement TODO(Step 3): handleUnauthorized() in ApiClientProxy.ts',
      }),
    )
  }

  /**
   * TODO(Step 4a) — Retry Resilience for Transient Errors:
   * 1. Loop `attempt` from `0` through `retries` (inclusive).
   * 2. Run `return await operation()`.
   * 3. In `catch (error)`:
   *    - Convert via `const apiError = normalizeUnknownError(error)`.
   *    - If `attempt < retries && apiError.isRetryable`:
   *      `await this.sleep(retryDelayMs * (attempt + 1))` and continue to next attempt.
   *    - Otherwise `throw apiError`.
   */
  private async executeWithRetry<T>(
    operation: () => Promise<T>,
    retries: number,
    retryDelayMs: number,
  ): Promise<T> {
    void retries
    void retryDelayMs
    void this.sleep
    try {
      return await operation()
    } catch (error: unknown) {
      throw normalizeUnknownError(error)
    }
  }

  /**
   * TODO(Step 4b) — Unified Request Pipeline (Auth + Retry + 401 Replay + Error Notification):
   * 1. Run `return await this.executeWithRetry(...)` invoking
   *    `operation(this.resolveTarget(), this.attachAuthHeader(config))`
   *    with `retries = config?.retries ?? 0` and `retryDelayMs = config?.retryDelayMs ?? DEFAULT_RETRY_DELAY_MS`.
   * 2. In `catch (error)`:
   *    - Normalize: `const apiError = normalizeUnknownError(error)`.
   *    - If `apiError.isUnauthorized && !config?.skipAuth`:
   *      Try `await this.handleUnauthorized()`, then replay ONCE:
   *      `return await operation(this.resolveTarget(), this.attachAuthHeader(config))`.
   *      If either refresh or replay fails, normalize to `refreshError`, call
   *      `this.notifier.notifyError(refreshError)` (unless `config?.silentError`), and throw `refreshError`.
   *    - For all other errors (including 401 when `config?.skipAuth` is true):
   *      If `!config?.silentError`, call `this.notifier.notifyError(apiError)`.
   *      Throw `apiError`.
   */
  private async executeRequest<T>(
    operation: (client: IApiClient, config: RequestConfig) => Promise<T>,
    config?: RequestConfig,
  ): Promise<T> {
    void this.notifier
    void this.handleUnauthorized
    const retries = config?.retries ?? 0
    const retryDelayMs = config?.retryDelayMs ?? DEFAULT_RETRY_DELAY_MS

    return this.executeWithRetry(
      () => operation(this.resolveTarget(), this.attachAuthHeader(config)),
      retries,
      retryDelayMs,
    )
  }
}
