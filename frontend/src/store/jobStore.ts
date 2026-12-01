import { create } from 'zustand'
import { isTerminalJobStatus, type JobProgressEvent } from '@/types/job.types'

interface JobState {
  jobs: Record<string, JobProgressEvent>
  jobOrder: string[]
  isCollapsed: boolean
  upsertJob: (event: JobProgressEvent) => void
  dismissJob: (jobId: string) => void
  clearCompletedJobs: () => void
  toggleCollapsed: () => void
  resetJobs: () => void
}

const MAX_TRACKED_JOBS = 12

export const useJobStore = create<JobState>((set) => ({
  jobs: {},
  jobOrder: [],
  isCollapsed: false,
  upsertJob: (event) =>
    set((state) => {
      const exists = Boolean(state.jobs[event.jobId])
      const nextOrder = exists
        ? state.jobOrder
        : [event.jobId, ...state.jobOrder]

      const nextJobs: Record<string, JobProgressEvent> = {
        ...state.jobs,
        [event.jobId]: event,
      }

      // Cap stored history to avoid unbounded growth in long sessions
      if (nextOrder.length > MAX_TRACKED_JOBS) {
        const trimmedOrder = nextOrder.slice(0, MAX_TRACKED_JOBS)
        const evictedIds = nextOrder.slice(MAX_TRACKED_JOBS)
        evictedIds.forEach((id) => {
          delete nextJobs[id]
        })
        return { jobs: nextJobs, jobOrder: trimmedOrder }
      }

      return { jobs: nextJobs, jobOrder: nextOrder }
    }),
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
  resetJobs: () => set({ jobs: {}, jobOrder: [], isCollapsed: false }),
}))
