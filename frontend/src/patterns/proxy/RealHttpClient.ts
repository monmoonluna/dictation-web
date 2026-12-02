import { trimTrailingSlash } from '@/config/env'
import {
  ApiError,
  createAbortError,
  normalizeUnknownError,
  parseFastApiError,
} from './ApiError'
import {
  HTTP_METHODS,
  type HttpMethod,
  type IApiClient,
  type QueryParams,
  type RequestConfig,
} from './IApiClient'

export interface RealHttpClientOptions {
  baseUrl: string
  defaultTimeoutMs?: number
  fetchImpl?: typeof fetch
}

const DEFAULT_TIMEOUT_MS = 15_000

function hasHeader(headers: Record<string, string>, name: string): boolean {
  const lower = name.toLowerCase()
  return Object.keys(headers).some((key) => key.toLowerCase() === lower)
}

function buildUrl(baseUrl: string, path: string, query?: QueryParams): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`
  const rawUrl = `${baseUrl}${normalizedPath}`

  if (!query) {
    return rawUrl
  }

  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null) {
      params.append(key, String(value))
    }
  }

  const queryString = params.toString()
  if (!queryString) {
    return rawUrl
  }
  return `${rawUrl}${rawUrl.includes('?') ? '&' : '?'}${queryString}`
}

/**
 * RealSubject in the Proxy Pattern (#15).
 * Executes actual HTTP requests against the FastAPI backend via Fetch API.
 */
export class RealHttpClient implements IApiClient {
  private readonly baseUrl: string
  private readonly defaultTimeoutMs: number
  private readonly fetchImpl: typeof fetch

  constructor(options: RealHttpClientOptions) {
    this.baseUrl = trimTrailingSlash(options.baseUrl)
    this.defaultTimeoutMs = options.defaultTimeoutMs ?? DEFAULT_TIMEOUT_MS
    this.fetchImpl =
      options.fetchImpl ??
      ((input: RequestInfo | URL, init?: RequestInit) =>
        globalThis.fetch(input, init))
  }

  public get<T>(path: string, config?: RequestConfig): Promise<T> {
    return this.request<T>(HTTP_METHODS.GET, path, undefined, config)
  }

  public post<T>(
    path: string,
    body?: unknown,
    config?: RequestConfig,
  ): Promise<T> {
    return this.request<T>(HTTP_METHODS.POST, path, body, config)
  }

  public put<T>(
    path: string,
    body?: unknown,
    config?: RequestConfig,
  ): Promise<T> {
    return this.request<T>(HTTP_METHODS.PUT, path, body, config)
  }

  public patch<T>(
    path: string,
    body?: unknown,
    config?: RequestConfig,
  ): Promise<T> {
    return this.request<T>(HTTP_METHODS.PATCH, path, body, config)
  }

  public delete<T>(path: string, config?: RequestConfig): Promise<T> {
    return this.request<T>(HTTP_METHODS.DELETE, path, undefined, config)
  }

  private async request<T>(
    method: HttpMethod,
    path: string,
    body?: unknown,
    config?: RequestConfig,
  ): Promise<T> {
    const url = buildUrl(this.baseUrl, path, config?.query)
    const headers: Record<string, string> = { ...config?.headers }
    let serializedBody: BodyInit | undefined

    if (body instanceof FormData) {
      serializedBody = body
    } else if (body !== undefined) {
      if (!hasHeader(headers, 'Content-Type')) {
        headers['Content-Type'] = 'application/json'
      }
      serializedBody = JSON.stringify(body)
    }

    const isBlobResponse = config?.responseType === 'blob'

    if (!isBlobResponse && !hasHeader(headers, 'Accept')) {
      headers.Accept = 'application/json'
    }

    const controller = new AbortController()
    const timeoutMs = config?.timeoutMs ?? this.defaultTimeoutMs
    let timedOut = false

    const onExternalAbort = () => {
      controller.abort()
    }

    if (config?.signal) {
      if (config.signal.aborted) {
        controller.abort()
      } else {
        config.signal.addEventListener('abort', onExternalAbort, { once: true })
      }
    }

    const timeoutId =
      timeoutMs > 0
        ? globalThis.setTimeout(() => {
            timedOut = true
            controller.abort()
          }, timeoutMs)
        : undefined

    try {
      const response = await this.fetchImpl(url, {
        method,
        headers,
        body: serializedBody,
        signal: controller.signal,
      })

      if (response.status === 204) {
        return undefined as T
      }

      if (isBlobResponse && response.ok) {
        return (await response.blob()) as T
      }

      const contentType = response.headers.get('content-type') ?? ''
      let payload: unknown

      if (contentType.includes('application/json')) {
        try {
          payload = await response.json()
        } catch {
          payload = undefined
        }
      } else {
        const text = await response.text()
        payload = text.length > 0 ? text : undefined
      }

      if (!response.ok) {
        throw parseFastApiError(response.status, payload)
      }

      return payload as T
    } catch (error: unknown) {
      if (timedOut) {
        throw new ApiError({
          status: 408,
          code: 'REQUEST_TIMEOUT',
          message: 'The request timed out. Please try again.',
          isNetworkError: true,
        })
      }
      if (config?.signal?.aborted) {
        throw createAbortError()
      }
      throw normalizeUnknownError(error)
    } finally {
      if (timeoutId !== undefined) {
        globalThis.clearTimeout(timeoutId)
      }
      if (config?.signal) {
        config.signal.removeEventListener('abort', onExternalAbort)
      }
    }
  }
}
