import { API_MODES, type ApiMode } from '@/config/env'
import type { RefreshRequestDto, TokenPairResponseDto } from '@/types'
import { ApiError, createAbortError, normalizeUnknownError } from './ApiError'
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

/** Result of the Protection Proxy step for a single outgoing attempt. */
interface AuthAttachment {
  config: RequestConfig
  /** Access token the proxy attached from the auth store, or null when none was attached. */
  attachedToken: string | null
  /** True when the caller supplied its own Authorization header. */
  callerSuppliedAuth: boolean
}

type ProxyOperation<T> = (
  client: IApiClient,
  config: RequestConfig,
) => Promise<T>

/** Refresh rejections that prove the session is no longer valid. */
const SESSION_REJECTED_STATUSES = new Set([401, 403])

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
 *   3. Smart Refresh Proxy: Single-flight `refreshPromise` lock coalescing concurrent 401 errors into one `/auth/refresh` call;
 *      late 401s for requests sent with an already-rotated token replay with the current token instead of refreshing again.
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
  private refreshSessionCleared = false
  private refreshFailureNotified = false
  /**
   * Bumped on every invalidation so a GET that started before a mutation
   * cannot write its (now stale) response back into the cache.
   */
  private cacheGeneration: number

  constructor(deps: ApiClientProxyDependencies) {
    this.realClient = deps.realClient
    this.mockClient = deps.mockClient
    this.getApiMode = deps.getApiMode
    this.authBridge = deps.authBridge
    this.notifier = deps.notifier
    this.cache = new Map<string, CacheEntry>()
    this.maxCacheEntries = deps.maxCacheEntries ?? DEFAULT_MAX_CACHE_ENTRIES
    this.refreshPromise = null
    this.cacheGeneration = 0
  }

  public async get<T>(path: string, config?: RequestConfig): Promise<T> {
    const isBlobRequest = config?.responseType === 'blob'
    const cacheKey = isBlobRequest ? null : this.buildCacheKey(path, config)
    if (cacheKey !== null) {
      const cached = this.readCache<T>(cacheKey)
      if (cached !== undefined) {
        return cached
      }
    }

    const modeAtStart = this.getApiMode()
    const generationAtStart = this.cacheGeneration
    const data = await this.executeRequest<T>(
      (client, reqConfig) => client.get<T>(path, reqConfig),
      config,
    )

    const isStillFresh =
      generationAtStart === this.cacheGeneration &&
      modeAtStart === this.getApiMode()
    if (
      cacheKey !== null &&
      config?.cacheTtlMs &&
      config.cacheTtlMs > 0 &&
      isStillFresh
    ) {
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
    this.cacheGeneration += 1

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
   * Triggers a single-flight access token refresh (sharing the same lock as REST 401
   * handling) for streaming consumers such as `SseJobTransport`.
   *
   * Returns `null` when there is no usable session or the server rejects the refresh
   * token with 401/403 (notifying `SESSION_EXPIRED` once when clearing an active session).
   * Rethrows transient errors (network/timeout/5xx) so streaming callers can reconnect.
   */
  public async refreshAccessToken(
    staleToken?: string | null,
  ): Promise<string | null> {
    const currentToken = this.authBridge.getAccessToken()
    if (
      staleToken !== undefined &&
      currentToken &&
      currentToken !== staleToken
    ) {
      return currentToken
    }
    if (!currentToken && !this.authBridge.getRefreshToken()) {
      return null
    }
    try {
      return await this.handleUnauthorized()
    } catch (error: unknown) {
      const normalized = normalizeUnknownError(error)
      if (SESSION_REJECTED_STATUSES.has(normalized.status)) {
        if (this.refreshSessionCleared && !this.refreshFailureNotified) {
          this.refreshFailureNotified = true
          this.notifier.notifyError(
            new ApiError({
              status: normalized.status,
              code: 'SESSION_EXPIRED',
              message: 'Your session expired. Please sign in again.',
              details: normalized.details,
            }),
          )
        }
        return null
      }
      throw normalized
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
      .map(
        ([key, value]) =>
          `${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`,
      )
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
      return Promise.reject(createAbortError())
    }

    if (delayMs <= 0) {
      return Promise.resolve()
    }

    return new Promise((resolve, reject) => {
      const onAbort = () => {
        globalThis.clearTimeout(timerId)
        reject(createAbortError())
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
  private attachAuthHeader(config?: RequestConfig): AuthAttachment {
    if (config?.skipAuth) {
      return {
        config: { ...config },
        attachedToken: null,
        callerSuppliedAuth: false,
      }
    }

    const headers = config?.headers ? { ...config.headers } : {}
    if (hasHeader(headers, 'authorization')) {
      return {
        config: { ...config, headers },
        attachedToken: null,
        callerSuppliedAuth: true,
      }
    }

    const accessToken = this.authBridge.getAccessToken()
    if (!accessToken) {
      return {
        config: { ...config, headers },
        attachedToken: null,
        callerSuppliedAuth: false,
      }
    }

    return {
      config: {
        ...config,
        headers: {
          ...headers,
          Authorization: `Bearer ${accessToken}`,
        },
      },
      attachedToken: accessToken,
      callerSuppliedAuth: false,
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
    this.refreshSessionCleared = false
    this.refreshFailureNotified = false
    if (!refreshToken) {
      if (this.authBridge.getAccessToken()) {
        this.refreshSessionCleared = true
      }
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
        // Guard against logout or account switch while /auth/refresh was in flight
        if (this.authBridge.getRefreshToken() !== refreshToken) {
          throw new ApiError({
            status: 401,
            code: 'SESSION_EXPIRED',
            message: 'Your session changed while refreshing. Please sign in again.',
          })
        }
        this.authBridge.updateTokens({
          accessToken: pair.access_token,
          refreshToken: pair.refresh_token,
          tokenType: pair.token_type,
        })
        return pair.access_token
      } catch (error: unknown) {
        const normalized = normalizeUnknownError(error)
        // Only an auth rejection for the still-active session proves it is dead.
        // Network/5xx errors keep the session, and a newer session is never clobbered.
        if (
          SESSION_REJECTED_STATUSES.has(normalized.status) &&
          this.authBridge.getRefreshToken() === refreshToken
        ) {
          this.refreshSessionCleared = true
          this.authBridge.clearSession()
          this.invalidateCache()
        }
        throw normalized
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
   * Decides how to recover from a 401 on a request that went out with `attachment`.
   * Returns the access token to replay with, or `null` when the 401 must surface
   * unchanged (guest request with no session to refresh).
   */
  private resolveReplayToken(
    attachment: AuthAttachment | null,
  ): Promise<string | null> {
    const currentToken = this.authBridge.getAccessToken()
    const sentToken = attachment?.attachedToken ?? null

    // The token changed after this request left (a concurrent refresh or a login
    // finished first): replay with it instead of starting another refresh.
    if (
      !attachment?.callerSuppliedAuth &&
      currentToken &&
      currentToken !== sentToken
    ) {
      return Promise.resolve(currentToken)
    }

    if (!currentToken && !this.authBridge.getRefreshToken()) {
      return Promise.resolve(null)
    }

    return this.handleUnauthorized()
  }

  private reportError(error: ApiError, config?: RequestConfig): void {
    if (!config?.silentError && !error.isAborted) {
      this.notifier.notifyError(error)
    }
  }

  private reportRefreshError(error: ApiError, config?: RequestConfig): void {
    if (config?.silentError || error.isAborted) {
      return
    }
    if (
      SESSION_REJECTED_STATUSES.has(error.status) &&
      this.refreshSessionCleared
    ) {
      if (this.refreshFailureNotified) {
        return
      }
      this.refreshFailureNotified = true
    }
    this.notifier.notifyError(error)
  }

  /**
   * Central request pipeline orchestrating auth injection, retry resilience,
   * single-flight 401 refresh + one-time replay, and unified error notifications.
   */
  private async executeRequest<T>(
    operation: ProxyOperation<T>,
    config?: RequestConfig,
  ): Promise<T> {
    const retries = config?.retries ?? 0
    const retryDelayMs = config?.retryDelayMs ?? DEFAULT_RETRY_DELAY_MS
    const sent: { attachment: AuthAttachment | null } = { attachment: null }

    try {
      return await this.executeWithRetry(
        () => {
          sent.attachment = this.attachAuthHeader(config)
          return operation(this.resolveTarget(), sent.attachment.config)
        },
        retries,
        retryDelayMs,
        config?.signal,
      )
    } catch (error: unknown) {
      const apiError = normalizeUnknownError(error)

      if (apiError.isUnauthorized && !config?.skipAuth) {
        let replayToken: string | null
        try {
          replayToken = await this.resolveReplayToken(sent.attachment)
        } catch (refreshError: unknown) {
          const normalized = normalizeUnknownError(refreshError)
          this.reportRefreshError(normalized, config)
          throw normalized
        }

        if (replayToken) {
          return this.replayWithToken(
            operation,
            config,
            replayToken,
            retries,
            retryDelayMs,
          )
        }
      }

      this.reportError(apiError, config)
      throw apiError
    }
  }

  /**
   * Replays a request once with a fresh access token. A second 401 means the
   * session is unusable, so it is cleared.
   */
  private async replayWithToken<T>(
    operation: ProxyOperation<T>,
    config: RequestConfig | undefined,
    accessToken: string,
    retries: number,
    retryDelayMs: number,
  ): Promise<T> {
    try {
      const replayConfig = this.withBearerToken(config, accessToken)
      return await this.executeWithRetry(
        () => operation(this.resolveTarget(), replayConfig),
        retries,
        retryDelayMs,
        config?.signal,
      )
    } catch (replayError: unknown) {
      const normalized = normalizeUnknownError(replayError)
      if (
        normalized.isUnauthorized &&
        this.authBridge.getAccessToken() === accessToken
      ) {
        this.authBridge.clearSession()
        this.invalidateCache()
      }
      this.reportError(normalized, config)
      throw normalized
    }
  }
}
