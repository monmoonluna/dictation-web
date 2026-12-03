export interface ApiErrorOptions {
  status: number
  code: string
  message: string
  details?: unknown
  isNetworkError?: boolean
}

const RETRYABLE_HTTP_STATUSES = new Set([408, 429, 502, 503, 504])

/**
 * Normalized API error returned across RealHttpClient, MockHttpClient, and ApiClientProxy.
 */
export class ApiError extends Error {
  public readonly status: number
  public readonly code: string
  public readonly details?: unknown
  public readonly isNetworkError: boolean

  constructor(options: ApiErrorOptions) {
    super(options.message)
    this.name = 'ApiError'
    this.status = options.status
    this.code = options.code
    this.details = options.details
    this.isNetworkError = Boolean(options.isNetworkError)
  }

  public get isUnauthorized(): boolean {
    return this.status === 401
  }

  public get isAborted(): boolean {
    return this.code === 'REQUEST_ABORTED'
  }

  public get isRetryable(): boolean {
    if (this.isAborted) {
      return false
    }
    return this.isNetworkError || RETRYABLE_HTTP_STATUSES.has(this.status)
  }
}

/**
 * Builds the shared `REQUEST_ABORTED` error raised when a caller's AbortSignal fires.
 */
export function createAbortError(): ApiError {
  return new ApiError({
    status: 0,
    code: 'REQUEST_ABORTED',
    message: 'The request was cancelled.',
    isNetworkError: false,
  })
}

interface FastApiDomainDetail {
  code?: unknown
  message?: unknown
  fields?: unknown
}

interface FastApiFieldIssue {
  field?: unknown
  message?: unknown
}

/**
 * Formats the first entry of `detail.fields` emitted by backend
 * `error_handlers.py` for 422 responses, e.g. `password: String should have ...`.
 */
function formatFirstFieldIssue(fields: unknown): string | null {
  if (!Array.isArray(fields) || fields.length === 0) {
    return null
  }
  const first = fields[0] as FastApiFieldIssue
  if (typeof first?.message !== 'string' || first.message.length === 0) {
    return null
  }
  return typeof first.field === 'string' && first.field.length > 0
    ? `${first.field}: ${first.message}`
    : first.message
}

/**
 * Parses both the unified backend error envelope defined in `docs/api-contract.md`:
 * `{ detail: { code: "INVALID_TOKEN", message: "...", fields?: [{ field, message }] } }`
 * and the flat Practice API error envelope (`docs/design/practice-scoring.md`):
 * `{ detail: "Cloze mode not supported", code: "MODE_NOT_SUPPORTED" }`.
 */
export function parseFastApiError(status: number, payload: unknown): ApiError {
  if (payload && typeof payload === 'object' && 'detail' in payload) {
    const record = payload as { detail: unknown; code?: unknown }
    const detail = record.detail

    if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
      const domainDetail = detail as FastApiDomainDetail
      const fieldMessage = formatFirstFieldIssue(domainDetail.fields)
      return new ApiError({
        status,
        code:
          typeof domainDetail.code === 'string'
            ? domainDetail.code
            : `HTTP_${status}`,
        message:
          fieldMessage ??
          (typeof domainDetail.message === 'string'
            ? domainDetail.message
            : `Request failed with status ${status}.`),
        details: detail,
      })
    }

    if (typeof detail === 'string' && detail.trim().length > 0) {
      return new ApiError({
        status,
        code:
          typeof record.code === 'string' && record.code.trim().length > 0
            ? record.code
            : `HTTP_${status}`,
        message: detail,
        details: payload,
      })
    }
  }

  return new ApiError({
    status,
    code: `HTTP_${status}`,
    message: `Request failed with status ${status}.`,
    details: payload,
  })
}

export function normalizeUnknownError(error: unknown): ApiError {
  if (error instanceof ApiError) {
    return error
  }

  if (error instanceof DOMException && error.name === 'AbortError') {
    return new ApiError({
      status: 408,
      code: 'REQUEST_TIMEOUT',
      message: 'The request timed out. Please try again.',
      isNetworkError: true,
    })
  }

  if (error instanceof Error) {
    return new ApiError({
      status: 0,
      code: 'NETWORK_ERROR',
      message: error.message || 'Unable to reach the server.',
      isNetworkError: true,
    })
  }

  return new ApiError({
    status: 0,
    code: 'UNKNOWN_ERROR',
    message: 'An unexpected network error occurred.',
    isNetworkError: true,
  })
}
