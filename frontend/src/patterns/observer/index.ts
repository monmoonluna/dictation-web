import { env } from '@/config/env'
import { apiClient, syncMockJobStatus } from '@/patterns/proxy'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { useJobStore } from '@/store/jobStore'
import { TOAST_VARIANTS, useToastStore } from '@/store/toastStore'
import { JOB_STATUS } from '@/types/job.types'
import { WILDCARD_JOB_ID, type IJobObserver } from './IJobObserver'
import { JobProgressSubject } from './JobProgressSubject'
import { MockJobTransport } from './MockJobTransport'
import { SseJobTransport } from './SseJobTransport'

const sseJobTransport = new SseJobTransport({
  baseUrl: env.apiBaseUrl,
  getAccessToken: () => useAuthStore.getState().accessToken,
  refreshAccessToken: (staleToken) => apiClient.refreshAccessToken(staleToken),
})

const mockJobTransport = new MockJobTransport({
  onJobUpdated: (event) => {
    syncMockJobStatus(event.jobId, event.status, event.error, event.errorKind)
  },
})

/**
 * Application-wide singleton Subject for Design Pattern #13 (Observer Pattern).
 * Global observers (jobStore sync & toast/cache invalidation) are wired here
 * so realtime progress and completion notifications persist across route changes.
 */
export const jobProgressSubject = new JobProgressSubject({
  realTransport: sseJobTransport,
  mockTransport: mockJobTransport,
  getApiMode: () => useAppConfigStore.getState().apiMode,
})

/** Concrete Observer 1: Syncs every tracked job into Zustand for GlobalJobTracker UI. */
const jobStoreSyncObserver: IJobObserver = {
  onProgress: (event) => {
    const evictedIds = useJobStore.getState().upsertJob(event)
    evictedIds.forEach((id) => {
      jobProgressSubject.evictJob(id)
    })
  },
}

/** Concrete Observer 2: Invalidates cached lessons and pushes user notifications on terminal states. */
const toastAndCacheObserver: IJobObserver = {
  onProgress: () => {
    // Intermediate progress is rendered by GlobalJobTracker and inline hooks.
  },
  onCompleted: (event) => {
    apiClient.invalidateCache('/lessons')
    useToastStore.getState().pushToast({
      title: 'Lesson ready',
      description: event.title
        ? `"${event.title}" finished processing and is ready to practice.`
        : 'Your dictation lesson finished processing.',
      variant: TOAST_VARIANTS.SUCCESS,
    })
  },
  onError: (_jobId, error, event) => {
    apiClient.invalidateCache('/lessons')
    if (event?.status === JOB_STATUS.CANCELLED) {
      useToastStore.getState().pushToast({
        title: 'Job cancelled',
        description: event.title
          ? `Stopped processing "${event.title}".`
          : 'Media processing job was cancelled.',
        variant: TOAST_VARIANTS.INFO,
      })
      return
    }
    useToastStore.getState().pushToast({
      title: 'Lesson processing failed',
      description: error,
      variant: TOAST_VARIANTS.ERROR,
    })
  },
}

jobProgressSubject.subscribe(WILDCARD_JOB_ID, jobStoreSyncObserver)
jobProgressSubject.subscribe(WILDCARD_JOB_ID, toastAndCacheObserver)

// Isolate active jobs across auth transitions (sign out, session expiry, account switch)
useAuthStore.subscribe((state, prev) => {
  const signedOut = prev.isAuthenticated && !state.isAuthenticated
  const switchedUser =
    Boolean(prev.user?.id) &&
    Boolean(state.user?.id) &&
    prev.user?.id !== state.user?.id
  if (signedOut || switchedUser) {
    jobProgressSubject.reset()
    useJobStore.getState().resetJobs()
  }
})

// Isolate active jobs when toggling Mock <-> Real API mode mid-flight
useAppConfigStore.subscribe((state, prev) => {
  if (state.apiMode !== prev.apiMode) {
    jobProgressSubject.reset()
    useJobStore.getState().resetJobs()
  }
})

export {
  WILDCARD_JOB_ID,
  mapJobProgressDtoToEvent,
  type DisconnectFn,
  type IJobObserver,
  type IJobStreamTransport,
  type IJobSubject,
  type JobStreamCallbacks,
  type JobStreamConnectOptions,
  type TrackJobMeta,
  type UnsubscribeFn,
} from './IJobObserver'
export {
  JobProgressSubject,
  type JobProgressSubjectDependencies,
} from './JobProgressSubject'
export { MockJobTransport, type MockJobTransportOptions } from './MockJobTransport'
export { SseJobTransport, type SseJobTransportOptions } from './SseJobTransport'
