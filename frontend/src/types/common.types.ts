export const ASYNC_STATUS = {
  IDLE: 'idle',
  LOADING: 'loading',
  SUCCESS: 'success',
  ERROR: 'error',
} as const

export type AsyncStatus = (typeof ASYNC_STATUS)[keyof typeof ASYNC_STATUS]

/** Matches GET /api/v1/health response from backend/app/api/endpoints/health.py */
export interface HealthStatusDto {
  status: string
  app: string
  env: string
}

export interface ApiErrorDetail {
  code: string
  message: string
  status: number
  details?: Record<string, unknown>
}

export interface PaginatedResponse<T> {
  items: T[]
  total: number
  page: number
  pageSize: number
}
