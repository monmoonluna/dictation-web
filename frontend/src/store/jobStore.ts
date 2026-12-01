import { create } from 'zustand'
import { isTerminalJobStatus, type JobProgressEvent } from '@/types/job.types'

interface JobState {
  jobs: Record<string, JobProgressEvent>
  jobOrder: string[]
  cancellingJobIds: Record<string, true>
  isCollapsed: boolean
  upsertJob: (event: JobProgressEvent) => string[]
  setJobCancelling: (jobId: string, cancelling: boolean) => void
  dismissJob: (jobId: string) => void
  clearCompletedJobs: () => void
  toggleCollapsed: () => void
  resetJobs: () => void
}

const MAX_TRACKED_JOBS = 12

export const useJobStore = create<JobState>((set) => ({
  jobs: {},
  jobOrder: [],
  cancellingJobIds: {},
  isCollapsed: false,
  setJobCancelling: (jobId, cancelling) =>
    set((state) => {
      if (cancelling) {
        if (state.cancellingJobIds[jobId]) {
          return state
        }
        return {
          cancellingJobIds: { ...state.cancellingJobIds, [jobId]: true },
        }
      }
      if (!state.cancellingJobIds[jobId]) {
        return state
      }
      const next = { ...state.cancellingJobIds }
      delete next[jobId]
      return { cancellingJobIds: next }
    }),
  upsertJob: (event) => {
    let evictedIds: string[] = []
    set((state) => {
      const exists = Boolean(state.jobs[event.jobId])
      const nextOrder = exists
        ? [...state.jobOrder]
        : [event.jobId, ...state.jobOrder]

      const nextJobs: Record<string, JobProgressEvent> = {
        ...state.jobs,
        [event.jobId]: event,
      }

      // Evict oldest terminal jobs first; only fall back to oldest active job if all are active
      const dropped: string[] = []
      while (nextOrder.length > MAX_TRACKED_JOBS) {
        let evictIndex = -1
        for (let i = nextOrder.length - 1; i >= 0; i -= 1) {
          const candidate = nextJobs[nextOrder[i]]
          if (candidate && isTerminalJobStatus(candidate.status)) {
            evictIndex = i
            break
          }
        }
        if (evictIndex === -1) {
          evictIndex = nextOrder.length - 1
        }
        const [evictedId] = nextOrder.splice(evictIndex, 1)
        if (evictedId !== undefined) {
          delete nextJobs[evictedId]
          dropped.push(evictedId)
        }
      }

      evictedIds = dropped
      return { jobs: nextJobs, jobOrder: nextOrder }
    })
    return evictedIds
  },
  dismissJob: (jobId) =>
    set((state) => {
      if (!state.jobs[jobId]) {
        return state
      }
      const nextJobs = { ...state.jobs }
      delete nextJobs[jobId]
      return {
        jobs: nextJobs,
        jobOrder: state.jobOrder.filter((id) => id !== jobId),
      }
    }),
  clearCompletedJobs: () =>
    set((state) => {
      const nextJobs: Record<string, JobProgressEvent> = {}
      const nextOrder: string[] = []
      state.jobOrder.forEach((id) => {
        const job = state.jobs[id]
        if (job && !isTerminalJobStatus(job.status)) {
          nextJobs[id] = job
          nextOrder.push(id)
        }
      })
      return { jobs: nextJobs, jobOrder: nextOrder }
    }),
  toggleCollapsed: () =>
    set((state) => ({ isCollapsed: !state.isCollapsed })),
  resetJobs: () =>
    set({ jobs: {}, jobOrder: [], cancellingJobIds: {}, isCollapsed: false }),
}))
