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

interface FastApiDomainDetail {
  code?: unknown
  message?: unknown
}

interface FastApiValidationIssue {
  loc?: unknown
  msg?: unknown
}

/**
 * Parses all 3 error response shapes emitted by FastAPI:
 * 1. DomainError / auth.py: `{ detail: { code: "INVALID_TOKEN", message: "..." } }`
 * 2. Pydantic 422 validation: `{ detail: [{ loc: [...], msg: "..." }] }`
 * 3. Generic HTTPException: `{ detail: "Some message" }`
 */
export function parseFastApiError(status: number, payload: unknown): ApiError {
  if (payload && typeof payload === 'object' && 'detail' in payload) {
    const detail = (payload as { detail: unknown }).detail

    if (typeof detail === 'string' && detail.trim().length > 0) {
      return new ApiError({
        status,
        code: `HTTP_${status}`,
        message: detail,
        details: payload,
      })
    }

    if (Array.isArray(detail) && detail.length > 0) {
      const firstIssue = detail[0] as FastApiValidationIssue
      const fieldPath = Array.isArray(firstIssue.loc)
        ? firstIssue.loc.filter((part) => part !== 'body').join('.')
        : ''
      const issueMessage =
        typeof firstIssue.msg === 'string'
          ? firstIssue.msg
          : 'Invalid request payload.'
      return new ApiError({
        status,
        code: 'VALIDATION_ERROR',
        message: fieldPath ? `${fieldPath}: ${issueMessage}` : issueMessage,
        details: detail,
      })
    }

    if (detail && typeof detail === 'object') {
      const domainDetail = detail as FastApiDomainDetail
      return new ApiError({
        status,
        code:
          typeof domainDetail.code === 'string'
            ? domainDetail.code
            : `HTTP_${status}`,
        message:
          typeof domainDetail.message === 'string'
            ? domainDetail.message
            : `Request failed with status ${status}.`,
        details: detail,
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
