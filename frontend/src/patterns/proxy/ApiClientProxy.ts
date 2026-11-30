import { API_MODES, type ApiMode } from '@/config/env'
import type { RefreshRequestDto, TokenPairResponseDto } from '@/types'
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
const DEFAULT_MAX_CACHE_ENTRIES = 100

function hasHeader(headers: Record<string, string>, name: string): boolean {
  const lower = name.toLowerCase()
  return Object.keys(headers).some((key) => key.toLowerCase() === lower)
}

function stripHeader(
  headers: Record<string, string> | undefined,
  name: string,
): Record<string, string> {
  if (!headers) {
    return {}
  }
  const lower = name.toLowerCase()
  const cleaned: Record<string, string> = {}
  for (const [key, value] of Object.entries(headers)) {
    if (key.toLowerCase() !== lower) {
      cleaned[key] = value
    }
  }
  return cleaned
}

function matchesCachePrefix(
  cacheKey: string,
  mode: ApiMode,
  prefix: string,
): boolean {
  const modePrefix = `${mode}:`
  if (!cacheKey.startsWith(modePrefix)) {
    return false
  }

  const pathPart = cacheKey.slice(modePrefix.length)
  const normalizedPrefix = prefix.startsWith('/') ? prefix : `/${prefix}`
  const trimmedPrefix =
    normalizedPrefix.length > 1
      ? normalizedPrefix.replace(/\/+$/, '')
      : normalizedPrefix

  if (trimmedPrefix === '/') {
    return true
  }

  return (
    pathPart === trimmedPrefix ||
    pathPart.startsWith(`${trimmedPrefix}/`) ||
    pathPart.startsWith(`${trimmedPrefix}?`)
  )
}

/**
 * Design Pattern #15 — Proxy Pattern (`ApiClientProxy`).
 *
 * Wraps `RealHttpClient` and `MockHttpClient` behind the shared `IApiClient`
 * Subject interface, adding 4 cross-cutting responsibilities:
 *   1. Protection Proxy: Automatically attaches `Authorization: Bearer <token>`.
 *   2. Caching Proxy: Bounded LRU + TTL cache for GET requests with segment-safe invalidation on mutations.
 *   3. Smart Refresh Proxy: Single-flight `refreshPromise` lock coalescing concurrent 401 errors into one `/auth/refresh` call.
 *   4. Resilience & Unified Error Proxy: Exponential-backoff retry for transient errors, abort awareness, and unified error notifications.
 */
export class ApiClientProxy implements IApiClient {
  private readonly realClient: IApiClient
  private readonly mockClient: IApiClient
  private readonly getApiMode: () => ApiMode
  private readonly authBridge: ProxyAuthBridge
  private readonly notifier: ProxyNotifier
  private readonly cache: Map<string, CacheEntry>
  private readonly maxCacheEntries: number
  private refreshPromise: Promise<string> | null

  constructor(deps: ApiClientProxyDependencies) {
    this.realClient = deps.realClient
    this.mockClient = deps.mockClient
    this.getApiMode = deps.getApiMode
    this.authBridge = deps.authBridge
    this.notifier = deps.notifier
    this.cache = new Map<string, CacheEntry>()
    this.maxCacheEntries = deps.maxCacheEntries ?? DEFAULT_MAX_CACHE_ENTRIES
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

  public async patch<T>(
    path: string,
    body?: unknown,
    config?: RequestConfig,
  ): Promise<T> {
    const data = await this.executeRequest<T>(
      (client, reqConfig) => client.patch<T>(path, body, reqConfig),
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
   * Clears the entire cache when `prefix` is omitted, or evicts only entries
   * matching the segment boundary of `prefix` in the active API mode.
   */
  public invalidateCache(prefix?: string): void {
    if (!prefix) {
      this.cache.clear()
      return
    }

    const mode = this.getApiMode()
    for (const key of this.cache.keys()) {
      if (matchesCachePrefix(key, mode, prefix)) {
        this.cache.delete(key)
      }
    }
  }

  /**
   * Routes transparently between RealHttpClient and MockHttpClient based on active mode.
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

  private sleep(delayMs: number, signal?: AbortSignal): Promise<void> {
    if (signal?.aborted) {
      return Promise.reject(
        new ApiError({
          status: 0,
          code: 'REQUEST_ABORTED',
          message: 'The request was cancelled.',
          isNetworkError: false,
        }),
      )
    }

    if (delayMs <= 0) {
      return Promise.resolve()
    }

    return new Promise((resolve, reject) => {
      const onAbort = () => {
        globalThis.clearTimeout(timerId)
        reject(
          new ApiError({
            status: 0,
            code: 'REQUEST_ABORTED',
            message: 'The request was cancelled.',
            isNetworkError: false,
          }),
        )
      }

      const timerId = globalThis.setTimeout(() => {
        signal?.removeEventListener('abort', onAbort)
        resolve()
      }, delayMs)

      signal?.addEventListener('abort', onAbort, { once: true })
    })
  }

  /**
   * Protection Proxy: attaches `Authorization: Bearer <token>` without mutating
   * caller config, respecting `skipAuth` and existing case-insensitive headers.
   */
  private attachAuthHeader(config?: RequestConfig): RequestConfig {
    if (config?.skipAuth) {
      return { ...config }
    }

    const headers = config?.headers ? { ...config.headers } : {}
    if (hasHeader(headers, 'authorization')) {
      return { ...config, headers }
    }

    const accessToken = this.authBridge.getAccessToken()
    if (!accessToken) {
      return { ...config, headers }
    }

    return {
      ...config,
      headers: {
        ...headers,
        Authorization: `Bearer ${accessToken}`,
      },
    }
  }

  /**
   * Forces a fresh Bearer token on replay requests after a 401 refresh,
   * replacing any stale Authorization header (case-insensitive).
   */
  private withBearerToken(
    config: RequestConfig | undefined,
    accessToken: string,
  ): RequestConfig {
    const cleanedHeaders = stripHeader(config?.headers, 'authorization')
    return {
      ...config,
      headers: {
        ...cleanedHeaders,
        Authorization: `Bearer ${accessToken}`,
      },
    }
  }

  /**
   * Caching Proxy (Read): verifies TTL and refreshes LRU recency on hit.
   */
  private readCache<T>(key: string): T | undefined {
    const entry = this.cache.get(key)
    if (!entry) {
      return undefined
    }

    if (Date.now() >= entry.expiresAt) {
      this.cache.delete(key)
      return undefined
    }

    // Refresh insertion order for LRU eviction
    this.cache.delete(key)
    this.cache.set(key, entry)
    return entry.value as T
  }

  /**
   * Caching Proxy (Write): stores entry with TTL and enforces bounded LRU capacity.
   */
  private writeCache(key: string, value: unknown, ttlMs: number): void {
    if (this.cache.has(key)) {
      this.cache.delete(key)
    }

    this.cache.set(key, { value, expiresAt: Date.now() + ttlMs })

    while (this.cache.size > this.maxCacheEntries) {
      const oldestKey = this.cache.keys().next().value
      if (oldestKey === undefined) {
        break
      }
      this.cache.delete(oldestKey)
    }
  }

  /**
   * Smart Refresh Proxy (Single-Flight 401 Lock):
   * Coalesces concurrent 401 failures onto a single in-flight `/auth/refresh` call.
   */
  private handleUnauthorized(): Promise<string> {
    if (this.refreshPromise) {
      return this.refreshPromise
    }

    const refreshToken = this.authBridge.getRefreshToken()
    if (!refreshToken) {
      this.authBridge.clearSession()
      this.invalidateCache()
      return Promise.reject(
        new ApiError({
          status: 401,
          code: 'SESSION_EXPIRED',
          message: 'Your session has expired. Please sign in again.',
        }),
      )
    }

    const payload: RefreshRequestDto = { refresh_token: refreshToken }
    this.refreshPromise = (async () => {
      try {
        const pair = await this.resolveTarget().post<TokenPairResponseDto>(
          '/auth/refresh',
          payload,
          { skipAuth: true },
        )
        this.authBridge.updateTokens({
          accessToken: pair.access_token,
          refreshToken: pair.refresh_token,
          tokenType: pair.token_type,
        })
        return pair.access_token
      } catch (error: unknown) {
        this.authBridge.clearSession()
        this.invalidateCache()
        throw normalizeUnknownError(error)
      } finally {
        this.refreshPromise = null
      }
    })()

    return this.refreshPromise
  }

  /**
   * Resilience Proxy: retries retryable transient errors using exponential backoff
   * and aborts immediately if the caller's AbortSignal fires.
   */
  private async executeWithRetry<T>(
    operation: () => Promise<T>,
    retries: number,
    retryDelayMs: number,
    signal?: AbortSignal,
  ): Promise<T> {
    const maxRetries = Math.max(0, retries)

    for (let attempt = 0; attempt <= maxRetries; attempt += 1) {
      try {
        return await operation()
      } catch (error: unknown) {
        const apiError = normalizeUnknownError(error)
        const canRetry =
          attempt < maxRetries && apiError.isRetryable && !signal?.aborted

        if (!canRetry) {
          throw apiError
        }

        const backoffMs = retryDelayMs * 2 ** attempt
        await this.sleep(backoffMs, signal)
      }
    }

    throw new ApiError({
      status: 0,
      code: 'UNKNOWN_ERROR',
      message: 'Retry loop exited unexpectedly.',
      isNetworkError: true,
    })
  }

  /**
   * Central request pipeline orchestrating auth injection, retry resilience,
   * single-flight 401 refresh + one-time replay, and unified error notifications.
   */
  private async executeRequest<T>(
    operation: (client: IApiClient, config: RequestConfig) => Promise<T>,
    config?: RequestConfig,
  ): Promise<T> {
    const retries = config?.retries ?? 0
    const retryDelayMs = config?.retryDelayMs ?? DEFAULT_RETRY_DELAY_MS

    try {
      return await this.executeWithRetry(
        () => operation(this.resolveTarget(), this.attachAuthHeader(config)),
        retries,
        retryDelayMs,
        config?.signal,
      )
    } catch (error: unknown) {
      const apiError = normalizeUnknownError(error)

      const hadSession = Boolean(
        this.authBridge.getAccessToken() || this.authBridge.getRefreshToken(),
      )

      if (apiError.isUnauthorized && !config?.skipAuth && hadSession) {
        let newAccessToken: string
        try {
          newAccessToken = await this.handleUnauthorized()
        } catch (refreshError: unknown) {
          const normalized = normalizeUnknownError(refreshError)
          if (!config?.silentError && !normalized.isAborted) {
            this.notifier.notifyError(normalized)
          }
          throw normalized
        }

        try {
          const replayConfig = this.withBearerToken(config, newAccessToken)
          return await this.executeWithRetry(
            () => operation(this.resolveTarget(), replayConfig),
            retries,
            retryDelayMs,
            config?.signal,
          )
        } catch (replayError: unknown) {
          const normalized = normalizeUnknownError(replayError)
          if (normalized.isUnauthorized) {
            this.authBridge.clearSession()
            this.invalidateCache()
          }
          if (!config?.silentError && !normalized.isAborted) {
            this.notifier.notifyError(normalized)
          }
          throw normalized
        }
      }

      if (!config?.silentError && !apiError.isAborted) {
        this.notifier.notifyError(apiError)
      }
      throw apiError
    }
  }
}
