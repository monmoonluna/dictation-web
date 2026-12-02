import type { components } from './api.generated'

export const ASYNC_STATUS = {
  IDLE: 'idle',
  LOADING: 'loading',
  SUCCESS: 'success',
  ERROR: 'error',
} as const

export type AsyncStatus = (typeof ASYNC_STATUS)[keyof typeof ASYNC_STATUS]

/** Generated from docs/openapi.json (`HealthResponse`). */
export type HealthStatusDto = components['schemas']['HealthResponse']

export interface ApiErrorDetail {
  code: string
  message: string
  status: number
  details?: Record<string, unknown>
}

/** Matches docs/api-contract.md section 1 pagination (`limit`/`offset`). */
export interface PaginatedResponse<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

export interface PaginationQuery {
  limit: number
  offset: number
}

/** Converts 1-based UI page/pageSize into contract `limit`/`offset` query params. */
export function pageToOffset(page: number, pageSize: number): PaginationQuery {
  const safeLimit = Math.max(1, Math.min(100, Math.floor(pageSize)))
  const safePage = Math.max(1, Math.floor(page))
  return {
    limit: safeLimit,
    offset: (safePage - 1) * safeLimit,
  }
}
