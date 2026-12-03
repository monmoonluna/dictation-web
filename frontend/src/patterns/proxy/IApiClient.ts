import type { ApiMode } from '@/config/env'
import type { AuthTokens } from '@/types'
import type { ApiError } from './ApiError'

export const HTTP_METHODS = {
  GET: 'GET',
  POST: 'POST',
  PUT: 'PUT',
  PATCH: 'PATCH',
  DELETE: 'DELETE',
} as const

export type HttpMethod = (typeof HTTP_METHODS)[keyof typeof HTTP_METHODS]

export type QueryParams = Record<
  string,
  string | number | boolean | null | undefined
>

export interface RequestConfig {
  headers?: Record<string, string>
  query?: QueryParams
  signal?: AbortSignal
  timeoutMs?: number
  /** Skip attaching Bearer token and skip 401 refresh flow (e.g., /auth/login, /auth/refresh). */
  skipAuth?: boolean
  /** Cache GET responses in memory for the given duration in milliseconds. */
  cacheTtlMs?: number
  /** Number of retry attempts for transient network or 5xx errors. */
  retries?: number
  /** Base delay between retries in milliseconds (default: 250ms). */
  retryDelayMs?: number
  /** Suppress automatic error toast notification in ApiClientProxy. */
  silentError?: boolean
  /** Override cache prefix invalidated after a mutating request (POST/PUT/PATCH/DELETE). */
  invalidatePrefix?: string
  /** Expected response body format (defaults to `'json'`; use `'blob'` for protected media streams). */
  responseType?: 'json' | 'blob'
}

/**
 * Subject interface in the Proxy Pattern (#15).
 * Implemented identically by RealHttpClient, MockHttpClient, and ApiClientProxy.
 */
export interface IApiClient {
  get<T>(path: string, config?: RequestConfig): Promise<T>
  post<T>(path: string, body?: unknown, config?: RequestConfig): Promise<T>
  put<T>(path: string, body?: unknown, config?: RequestConfig): Promise<T>
  patch<T>(path: string, body?: unknown, config?: RequestConfig): Promise<T>
  delete<T>(path: string, config?: RequestConfig): Promise<T>
}

export interface ProxyAuthBridge {
  getAccessToken: () => string | null
  getRefreshToken: () => string | null
  updateTokens: (tokens: AuthTokens) => void
  clearSession: () => void
}

export interface ProxyNotifier {
  notifyError: (error: ApiError) => void
}

export interface ApiClientProxyDependencies {
  realClient: IApiClient
  mockClient: IApiClient
  getApiMode: () => ApiMode
  authBridge: ProxyAuthBridge
  notifier: ProxyNotifier
  /** Maximum number of GET responses retained in memory (LRU eviction, defaults to 100). */
  maxCacheEntries?: number
}
