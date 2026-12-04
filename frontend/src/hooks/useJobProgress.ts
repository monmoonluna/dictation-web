import { useCallback, useSyncExternalStore } from 'react'
import { jobProgressSubject } from '@/patterns/observer'
import { jobService } from '@/services/jobService'
import {
  isTerminalJobStatus,
  JOB_STATUS,
  type JobProgressEvent,
} from '@/types/job.types'

export interface UseJobProgressResult {
  event: JobProgressEvent | null
  isActive: boolean
  isDone: boolean
  isFailed: boolean
  isCancelled: boolean
  error: string | null
  cancel: () => Promise<void>
  retry: () => Promise<void>
}

const NOOP_UNSUBSCRIBE = () => {}

/**
 * Concrete React Observer hook for Design Pattern #13 (Observer Pattern).
 * Subscribes a component-scoped `IJobObserver` to `jobProgressSubject` via
 * `useSyncExternalStore` so teardown is StrictMode-safe and leak-free.
 */
export function useJobProgress(jobId: string | null): UseJobProgressResult {
  const subscribe = useCallback(
    (onStoreChange: () => void) => {
      if (!jobId) {
        return NOOP_UNSUBSCRIBE
      }
      return jobProgressSubject.subscribe(jobId, {
        onProgress: onStoreChange,
        onEvicted: onStoreChange,
      })
    },
    [jobId],
  )

  const getSnapshot = useCallback((): JobProgressEvent | null => {
    if (!jobId) {
      return null
    }
    return jobProgressSubject.getSnapshot(jobId) ?? null
  }, [jobId])

  const event = useSyncExternalStore(subscribe, getSnapshot, () => null)

  const cancel = useCallback(async () => {
    if (!jobId) {
      return
    }
    await jobService.cancelJob(jobId)
  }, [jobId])

  const retry = useCallback(async () => {
    if (!jobId) {
      return
    }
    await jobService.retryJob(jobId)
  }, [jobId])

  const isDone = event?.status === JOB_STATUS.DONE
  const isFailed = event?.status === JOB_STATUS.FAILED
  const isCancelled = event?.status === JOB_STATUS.CANCELLED
  const isActive = event !== null && !isTerminalJobStatus(event.status)

  return {
    event,
    isActive,
    isDone,
    isFailed,
    isCancelled,
    error: event?.error ?? null,
    cancel,
    retry,
  }
}
