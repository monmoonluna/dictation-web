import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { API_MODES } from '@/config/env'
import { ApiError, apiClient } from '@/patterns/proxy'
import { jobProgressSubject } from '@/patterns/observer'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useJobStore } from '@/store/jobStore'
import { TOAST_VARIANTS, useToastStore } from '@/store/toastStore'
import { JOB_STATUS } from '@/types/job.types'
import { LESSON_LEVELS, MEDIA_SOURCE_KINDS } from '@/types/lesson.types'
import { jobService } from '../jobService'

describe('jobService & Global Observer Integration', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    useAppConfigStore.setState({ apiMode: API_MODES.MOCK })
    useJobStore.getState().resetJobs()
    useToastStore.getState().clearToasts()
  })

  afterEach(() => {
    jobProgressSubject.reset()
    useJobStore.getState().resetJobs()
    useToastStore.getState().clearToasts()
    vi.restoreAllMocks()
    vi.useRealTimers()
  })

  it('submits POST /lessons via apiClient, tracks progress in jobStore, invalidates /lessons cache and pushes SUCCESS toast on DONE', async () => {
    const invalidateSpy = vi.spyOn(apiClient, 'invalidateCache')

    const promise = jobService.createIngestionJob({
      title: 'BBC 6 Minute English',
      sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
      sourceUrl: 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
      level: LESSON_LEVELS.B1,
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
    expect(finalJob?.lessonId).toBe(created.lessonId)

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
    const file = new File(['fake-audio-bytes'], 'broken.mp3', {
      type: 'audio/mpeg',
    })
    const promise = jobService.createIngestionJob({
      title: 'Corrupted Audio Clip',
      sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
      file,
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

  it('keeps the job active and surfaces error when POST /jobs/{id}/cancel fails', async () => {
    const createPromise = jobService.createIngestionJob({
      title: 'Uncancellable Job',
      sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
      sourceUrl: 'https://youtu.be/xyz789',
    })

    await vi.advanceTimersByTimeAsync(250)
    const created = await createPromise

    vi.spyOn(apiClient, 'post').mockRejectedValueOnce(
      new ApiError({
        status: 409,
        code: 'JOB_NOT_CANCELLABLE',
        message: 'Job already left a cancellable state.',
      }),
    )

    await expect(jobService.cancelJob(created.jobId)).rejects.toMatchObject({
      status: 409,
      code: 'JOB_NOT_CANCELLABLE',
    })

    // Stream must stay alive and reach DONE instead of freezing at CANCELLED
    expect(useJobStore.getState().jobs[created.jobId]?.status).not.toBe(
      JOB_STATUS.CANCELLED,
    )

    await vi.advanceTimersByTimeAsync(5000)
    expect(useJobStore.getState().jobs[created.jobId]?.status).toBe(
      JOB_STATUS.DONE,
    )
  })

  it('uploads local audio files as multipart FormData containing the File bytes', async () => {
    const postSpy = vi.spyOn(apiClient, 'post')
    const file = new File(['mp3-binary-content'], 'lecture.mp3', {
      type: 'audio/mpeg',
    })

    const promise = jobService.createIngestionJob({
      title: 'Recorded Lecture',
      sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
      file,
      level: LESSON_LEVELS.B2,
      language: 'en-US',
    })

    await vi.advanceTimersByTimeAsync(250)
    const created = await promise

    expect(postSpy).toHaveBeenCalledTimes(1)
    const [path, body, config] = postSpy.mock.calls[0]
    expect(path).toBe('/lessons')
    expect(body).toBeInstanceOf(FormData)
    expect(config).toEqual(
      expect.objectContaining({
        timeoutMs: 120_000,
        silentError: true,
      }),
    )
    const formData = body as FormData
    expect(formData.get('file')).toBe(file)
    expect(formData.get('title')).toBe('Recorded Lecture')
    expect(formData.get('source_type')).toBe(MEDIA_SOURCE_KINDS.LOCAL_FILE)
    expect(formData.get('level')).toBe(LESSON_LEVELS.B2)
    expect(created.title).toBe('Recorded Lecture')
  })

  it('coalesces concurrent cancelJob calls for the same jobId into a single POST request', async () => {
    const createPromise = jobService.createIngestionJob({
      title: 'Double Cancel Test',
      sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
      sourceUrl: 'https://youtu.be/dbl123',
    })

    await vi.advanceTimersByTimeAsync(250)
    const created = await createPromise

    const postSpy = vi.spyOn(apiClient, 'post')
    const p1 = jobService.cancelJob(created.jobId)
    const p2 = jobService.cancelJob(created.jobId)

    await vi.advanceTimersByTimeAsync(250)
    await Promise.all([p1, p2])

    expect(postSpy).toHaveBeenCalledTimes(1)
    expect(useJobStore.getState().jobs[created.jobId]?.status).toBe(
      JOB_STATUS.CANCELLED,
    )
  })

  it('skips startTracking if apiMode changes while POST /lessons is still in flight', async () => {
    const createPromise = jobService.createIngestionJob({
      title: 'Mode Switch Mid Upload',
      sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
      sourceUrl: 'https://youtu.be/switch123',
    })

    // User toggles Mock -> Real while POST /lessons is in flight
    useAppConfigStore.getState().setApiMode(API_MODES.REAL)

    await vi.advanceTimersByTimeAsync(250)
    const created = await createPromise

    expect(jobProgressSubject.getSnapshot(created.jobId)).toBeUndefined()
    expect(useJobStore.getState().jobs[created.jobId]).toBeUndefined()
  })
})
