import { env } from '@/config/env'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { TOAST_VARIANTS, useToastStore } from '@/store/toastStore'
import type { JobStatus } from '@/types'
import { ApiClientProxy } from './ApiClientProxy'
import { MockHttpClient } from './MockHttpClient'
import { RealHttpClient } from './RealHttpClient'

const realHttpClient = new RealHttpClient({
  baseUrl: env.apiBaseUrl,
})

const mockHttpClient = new MockHttpClient()

/**
 * Syncs simulated MockJobTransport progress into the singleton MockHttpClient
 * so completed/failed mock jobs unblock subsequent lesson job retries.
 */
export function syncMockJobStatus(
  jobId: string,
  status: JobStatus,
  error?: string | null,
  errorKind?: string | null,
): void {
  mockHttpClient.syncJobStatus(jobId, status, error, errorKind)
}

/**
 * Resets the singleton MockHttpClient back to its seeded initial state.
 */
export function resetMockHttpClient(): void {
  mockHttpClient.resetState()
}

/**
 * Application-wide singleton API client backed by Design Pattern #15 (Proxy Pattern).
 * All domain services must call `apiClient` rather than invoking `fetch` directly.
 */
export const apiClient = new ApiClientProxy({
  realClient: realHttpClient,
  mockClient: mockHttpClient,
  getApiMode: () => useAppConfigStore.getState().apiMode,
  authBridge: {
    getAccessToken: () => useAuthStore.getState().accessToken,
    getRefreshToken: () => useAuthStore.getState().refreshToken,
    updateTokens: (tokens) => useAuthStore.getState().updateTokens(tokens),
    clearSession: () => useAuthStore.getState().clearSession(),
  },
  notifier: {
    notifyError: (error) => {
      const title =
        error.code === 'SESSION_EXPIRED'
          ? 'Session expired'
          : error.status === 401
            ? 'Authentication required'
            : 'Request failed'
      useToastStore.getState().pushToast({
        title,
        description: error.message,
        variant: TOAST_VARIANTS.ERROR,
      })
    },
  },
})

export { ApiClientProxy } from './ApiClientProxy'
export {
  ApiError,
  createAbortError,
  normalizeUnknownError,
  parseFastApiError,
} from './ApiError'
export {
  HTTP_METHODS,
  type ApiClientProxyDependencies,
  type HttpMethod,
  type IApiClient,
  type ProxyAuthBridge,
  type ProxyNotifier,
  type QueryParams,
  type RequestConfig,
} from './IApiClient'
export {
  MOCK_ADMIN_CREDENTIALS,
  MOCK_DEMO_CREDENTIALS,
  MockHttpClient,
  type MockHttpClientOptions,
} from './MockHttpClient'
export { RealHttpClient, type RealHttpClientOptions } from './RealHttpClient'
