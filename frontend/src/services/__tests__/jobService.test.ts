import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { API_MODES } from '@/config/env'
import { apiClient } from '@/patterns/proxy'
import { jobProgressSubject } from '@/patterns/observer'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useJobStore } from '@/store/jobStore'
import { TOAST_VARIANTS, useToastStore } from '@/store/toastStore'
import { JOB_STATUS } from '@/types/job.types'
import { DIFFICULTY_LEVELS, MEDIA_SOURCE_KINDS } from '@/types/lesson.types'
import { jobService } from '../jobService'

describe('jobService & Global Observer Integration', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    useAppConfigStore.setState({ apiMode: API_MODES.MOCK })
    useJobStore.getState().resetJobs()
    useToastStore.getState().clearToasts()
  })

  afterEach(() => {
    // Ensure any active mock streams are stopped so timers don't leak across tests
    Object.keys(useJobStore.getState().jobs).forEach((jobId) => {
      jobProgressSubject.stopTracking(jobId)
    })
    useJobStore.getState().resetJobs()
    useToastStore.getState().clearToasts()
    vi.restoreAllMocks()
    vi.useRealTimers()
  })

  it('submits POST /jobs/ingest via apiClient, tracks progress in jobStore, invalidates /lessons cache and pushes SUCCESS toast on DONE', async () => {
    const invalidateSpy = vi.spyOn(apiClient, 'invalidateCache')

    const promise = jobService.createIngestionJob({
      title: 'BBC 6 Minute English',
      sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
      sourceUrl: 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
      difficulty: DIFFICULTY_LEVELS.B1,
      language: 'en',
    })

    // Advance mock HTTP latency
    await vi.advanceTimersByTimeAsync(250)
    const created = await promise

    expect(created.jobId).toBeTruthy()
    expect(created.title).toBe('BBC 6 Minute English')
    expect(useJobStore.getState().jobs[created.jobId]).toEqual(
      expect.objectContaining({
        jobId: created.jobId,
        title: 'BBC 6 Minute English',
        status: JOB_STATUS.PENDING,
      }),
    )

    // Advance mock job pipeline to DONE (100ms + 4 * 1200ms = 4900ms) before toast auto-dismiss (4500ms)
    await vi.advanceTimersByTimeAsync(5000)

    const finalJob = useJobStore.getState().jobs[created.jobId]
    expect(finalJob?.status).toBe(JOB_STATUS.DONE)
    expect(finalJob?.progress).toBe(100)
    expect(finalJob?.lessonId).toBeTruthy()

    expect(invalidateSpy).toHaveBeenCalledWith('/lessons')
    expect(useToastStore.getState().toasts).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          variant: TOAST_VARIANTS.SUCCESS,
          title: 'Lesson ready',
        }),
      ]),
    )
  })

  it('pushes ERROR toast when a tracked job fails', async () => {
    const promise = jobService.createIngestionJob({
      title: 'Corrupted Audio Clip',
      sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
      fileName: 'broken.mp3',
      simulateFailure: true,
    })

    await vi.advanceTimersByTimeAsync(250)
    const created = await promise

    // Failure pipeline finishes at 100ms + 2 * 1200ms = 2500ms
    await vi.advanceTimersByTimeAsync(2600)

    expect(useJobStore.getState().jobs[created.jobId]?.status).toBe(
      JOB_STATUS.FAILED,
    )
    expect(useToastStore.getState().toasts).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          variant: TOAST_VARIANTS.ERROR,
          title: 'Lesson processing failed',
        }),
      ]),
    )
  })

  it('cancels an active job and updates jobStore to CANCELLED', async () => {
    const promise = jobService.createIngestionJob({
      title: 'Long Podcast',
      sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
      sourceUrl: 'https://youtu.be/abc123',
    })

    await vi.advanceTimersByTimeAsync(250)
    const created = await promise

    const cancelPromise = jobService.cancelJob(created.jobId)
    await vi.advanceTimersByTimeAsync(250)
    await cancelPromise

    expect(useJobStore.getState().jobs[created.jobId]?.status).toBe(
      JOB_STATUS.CANCELLED,
    )
  })
})
