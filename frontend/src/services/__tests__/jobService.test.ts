import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { API_MODES } from '@/config/env'
import { ApiError, apiClient } from '@/patterns/proxy'
import { jobProgressSubject } from '@/patterns/observer'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useJobStore } from '@/store/jobStore'
import { TOAST_VARIANTS, useToastStore } from '@/store/toastStore'
import { JOB_STATUS } from '@/types/job.types'
import { LESSON_LEVELS, MEDIA_SOURCE_KINDS } from '@/types/lesson.types'
import { jobService, LessonSubmissionError } from '../jobService'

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

    expect(postSpy).toHaveBeenCalledTimes(2)
    const [path, body, config] = postSpy.mock.calls[0]
    expect(path).toBe('/lessons')
    expect(postSpy.mock.calls[1]?.[0]).toBe(
      `/lessons/${encodeURIComponent(created.lessonId)}/jobs`,
    )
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

  it('does not submit or track a job if apiMode changes while POST /lessons is still in flight', async () => {
    const postSpy = vi.spyOn(apiClient, 'post')
    const startTrackingSpy = vi.spyOn(jobProgressSubject, 'startTracking')
    const createPromise = jobService.createIngestionJob({
      title: 'Mode Switch Mid Upload',
      sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
      sourceUrl: 'https://youtu.be/switch123',
    })
    const assertion = expect(createPromise).rejects.toMatchObject({
      retryable: false,
      message: expect.stringMatching(/session or API mode changed/i),
    })

    // User toggles Mock -> Real while POST /lessons is in flight
    useAppConfigStore.getState().setApiMode(API_MODES.REAL)

    await vi.advanceTimersByTimeAsync(250)
    await assertion

    // Only POST /lessons went out; the job was never submitted to the REAL backend
    expect(postSpy).toHaveBeenCalledTimes(1)
    expect(startTrackingSpy).not.toHaveBeenCalled()
  })

  it('short-circuits cancelJob without calling POST when the local job is already DONE', async () => {
    const createPromise = jobService.createIngestionJob({
      title: 'Already Done Job',
      sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
      sourceUrl: 'https://youtu.be/done123',
    })

    await vi.advanceTimersByTimeAsync(250)
    const created = await createPromise

    await vi.advanceTimersByTimeAsync(5000)
    expect(useJobStore.getState().jobs[created.jobId]?.status).toBe(
      JOB_STATUS.DONE,
    )

    const postSpy = vi.spyOn(apiClient, 'post')
    await jobService.cancelJob(created.jobId)

    expect(postSpy).not.toHaveBeenCalled()
    expect(useJobStore.getState().cancellingJobIds[created.jobId]).toBeUndefined()
  })

  it('scopes inFlightCancels by session and apiMode and does not clear cancelling flag after mode switch', async () => {
    const sharedJobId = 'shared-job-42'
    let resolveFirstCancel: (() => void) | null = null
    let resolveSecondCancel: (() => void) | null = null

    const postSpy = vi
      .spyOn(apiClient, 'post')
      .mockImplementationOnce(
        () =>
          new Promise<void>((resolve) => {
            resolveFirstCancel = resolve
          }),
      )
      .mockImplementationOnce(
        () =>
          new Promise<void>((resolve) => {
            resolveSecondCancel = resolve
          }),
      )

    const mockCancel = jobService.cancelJob(sharedJobId)
    expect(useJobStore.getState().cancellingJobIds[sharedJobId]).toBe(true)

    // Switch to REAL mode and start a cancel for the same jobId in the new session
    useAppConfigStore.getState().setApiMode(API_MODES.REAL)
    const realCancel = jobService.cancelJob(sharedJobId)

    expect(postSpy).toHaveBeenCalledTimes(2)
    expect(useJobStore.getState().cancellingJobIds[sharedJobId]).toBe(true)

    // First session's cancel resolves late; must NOT clear the active REAL session's cancelling flag
    resolveFirstCancel!()
    await mockCancel
    expect(useJobStore.getState().cancellingJobIds[sharedJobId]).toBe(true)

    resolveSecondCancel!()
    await realCancel
    expect(useJobStore.getState().cancellingJobIds[sharedJobId]).toBeUndefined()
  })

  it('creates the lesson then submits POST /lessons/{id}/jobs in REAL mode, without simulate_failure', async () => {
    useAppConfigStore.getState().setApiMode(API_MODES.REAL)
    const postSpy = vi
      .spyOn(apiClient, 'post')
      .mockResolvedValueOnce({ id: 'real-lesson-1', title: 'Real Mode Lesson' })
      .mockResolvedValueOnce({
        job_id: 'real-job-1',
        lesson_id: 'real-lesson-1',
        status: JOB_STATUS.PENDING,
        version: 1,
        created_at: '2026-12-02T03:00:00Z',
      })
    const startTrackingSpy = vi
      .spyOn(jobProgressSubject, 'startTracking')
      .mockImplementation(() => {})

    const created = await jobService.createIngestionJob({
      title: 'Real Mode Lesson',
      sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
      sourceUrl: ' https://youtu.be/real123 ',
      level: LESSON_LEVELS.B1,
      simulateFailure: true,
    })

    expect(postSpy).toHaveBeenCalledTimes(2)
    const [lessonPath, sentBody] = postSpy.mock.calls[0]
    expect(lessonPath).toBe('/lessons')
    // Backend CreateLessonRequest: media_path is required, no source_url
    expect(sentBody).toEqual({
      title: 'Real Mode Lesson',
      source_type: MEDIA_SOURCE_KINDS.YOUTUBE,
      media_path: 'https://youtu.be/real123',
      level: LESSON_LEVELS.B1,
      language: 'en',
    })
    expect(postSpy.mock.calls[1]?.[0]).toBe('/lessons/real-lesson-1/jobs')
    expect(created).toEqual({
      jobId: 'real-job-1',
      lessonId: 'real-lesson-1',
      title: 'Real Mode Lesson',
      status: JOB_STATUS.PENDING,
      createdAt: '2026-12-02T03:00:00Z',
    })
    expect(startTrackingSpy).toHaveBeenCalledWith('real-job-1', {
      title: 'Real Mode Lesson',
      lessonId: 'real-lesson-1',
    })
  })

  it('uploads local file via POST /lessons/upload in REAL mode with FormData (file, title, language, level, repeated tags) and submits job', async () => {
    useAppConfigStore.getState().setApiMode(API_MODES.REAL)
    const file = new File(['mp3-bytes'], 'talk.mp3', { type: 'audio/mpeg' })
    const postSpy = vi
      .spyOn(apiClient, 'post')
      .mockResolvedValueOnce({
        id: 'upload-lesson-1',
        title: 'Uploaded Talk',
      })
      .mockResolvedValueOnce({
        job_id: 'upload-job-1',
        lesson_id: 'upload-lesson-1',
        status: JOB_STATUS.PENDING,
        version: 1,
        created_at: '2026-12-09T00:00:00Z',
      })
    const startTrackingSpy = vi
      .spyOn(jobProgressSubject, 'startTracking')
      .mockImplementation(() => {})

    const created = await jobService.createIngestionJob({
      title: ' Uploaded Talk ',
      sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
      file,
      language: 'en-GB',
      level: LESSON_LEVELS.B2,
      tags: [' ielts ', '   ', 'listening'],
      simulateFailure: true,
    })

    expect(postSpy).toHaveBeenCalledTimes(2)
    const [uploadPath, uploadBody, uploadConfig] = postSpy.mock.calls[0]
    expect(uploadPath).toBe('/lessons/upload')
    expect(uploadBody).toBeInstanceOf(FormData)
    expect(uploadConfig).toEqual({
      silentError: true,
      timeoutMs: 120_000,
    })

    const formData = uploadBody as FormData
    expect(formData.get('file')).toBe(file)
    expect(formData.get('title')).toBe('Uploaded Talk')
    expect(formData.get('language')).toBe('en-GB')
    expect(formData.get('level')).toBe(LESSON_LEVELS.B2)
    expect(formData.getAll('tags')).toEqual(['ielts', 'listening'])
    expect(formData.get('source_type')).toBeNull()
    expect(formData.get('simulate_failure')).toBeNull()

    expect(postSpy.mock.calls[1]?.[0]).toBe('/lessons/upload-lesson-1/jobs')
    expect(created).toEqual({
      jobId: 'upload-job-1',
      lessonId: 'upload-lesson-1',
      title: 'Uploaded Talk',
      status: JOB_STATUS.PENDING,
      createdAt: '2026-12-09T00:00:00Z',
    })
    expect(startTrackingSpy).toHaveBeenCalledWith('upload-job-1', {
      title: 'Uploaded Talk',
      lessonId: 'upload-lesson-1',
    })
  })

  it('omits level and tags in FormData when not provided in REAL mode upload', async () => {
    useAppConfigStore.getState().setApiMode(API_MODES.REAL)
    const file = new File(['wav-bytes'], 'clip.wav', { type: 'audio/wav' })
    const postSpy = vi
      .spyOn(apiClient, 'post')
      .mockResolvedValueOnce({
        id: 'upload-lesson-2',
        title: 'Minimal Upload',
      })
      .mockResolvedValueOnce({
        job_id: 'upload-job-2',
        lesson_id: 'upload-lesson-2',
        status: JOB_STATUS.PENDING,
      })
    vi.spyOn(jobProgressSubject, 'startTracking').mockImplementation(() => {})

    await jobService.createIngestionJob({
      title: 'Minimal Upload',
      sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
      file,
    })

    const [, uploadBody] = postSpy.mock.calls[0]
    const formData = uploadBody as FormData
    expect(formData.get('file')).toBe(file)
    expect(formData.get('title')).toBe('Minimal Upload')
    expect(formData.get('language')).toBe('en')
    expect(formData.get('level')).toBeNull()
    expect(formData.getAll('tags')).toEqual([])
  })

  it('surfaces retryable LessonSubmissionError when POST /lessons/upload succeeds but POST /lessons/{id}/jobs fails, and retry does not re-upload', async () => {
    useAppConfigStore.getState().setApiMode(API_MODES.REAL)
    const postSpy = vi
      .spyOn(apiClient, 'post')
      .mockResolvedValueOnce({
        id: 'uploaded-draft-1',
        title: 'Draft Upload',
      })
      .mockRejectedValueOnce(
        new ApiError({
          status: 503,
          code: 'QUEUE_UNAVAILABLE',
          message: 'The processing queue is unavailable.',
        }),
      )
      .mockResolvedValueOnce({
        job_id: 'retry-upload-job',
        lesson_id: 'uploaded-draft-1',
        status: JOB_STATUS.PENDING,
      })
    vi.spyOn(jobProgressSubject, 'startTracking').mockImplementation(() => {})

    const uploadPromise = jobService.createIngestionJob({
      title: 'Draft Upload',
      sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
      file: new File(['mp3-bytes'], 'draft.mp3', { type: 'audio/mpeg' }),
    })

    await expect(uploadPromise).rejects.toBeInstanceOf(LessonSubmissionError)
    await expect(uploadPromise).rejects.toMatchObject({
      lessonId: 'uploaded-draft-1',
      retryable: true,
    })

    const retried = await jobService.submitLessonForProcessing(
      'uploaded-draft-1',
      'Draft Upload',
    )
    expect(retried.jobId).toBe('retry-upload-job')
    expect(postSpy).toHaveBeenCalledTimes(3)
    expect(
      postSpy.mock.calls.filter(([path]) => path === '/lessons/upload'),
    ).toHaveLength(1)
    expect(postSpy.mock.calls[2]?.[0]).toBe('/lessons/uploaded-draft-1/jobs')
  })

  it('reports a draft lesson when POST /lessons/{id}/jobs fails', async () => {
    useAppConfigStore.getState().setApiMode(API_MODES.REAL)
    const invalidateSpy = vi.spyOn(apiClient, 'invalidateCache')
    vi.spyOn(apiClient, 'post')
      .mockResolvedValueOnce({ id: 'draft-lesson-1', title: 'Queued Later' })
      .mockRejectedValueOnce(
        new ApiError({
          status: 503,
          code: 'QUEUE_UNAVAILABLE',
          message: 'The processing queue is unavailable.',
        }),
      )
    const startTrackingSpy = vi.spyOn(jobProgressSubject, 'startTracking')

    const promise = jobService.createIngestionJob({
      title: 'Queued Later',
      sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
      sourceUrl: 'https://youtu.be/queue503',
    })

    await expect(promise).rejects.toBeInstanceOf(LessonSubmissionError)
    await expect(promise).rejects.toMatchObject({
      lessonId: 'draft-lesson-1',
      retryable: true,
      message: expect.stringMatching(/was saved.*queue is unavailable/i),
    })
    expect(invalidateSpy).toHaveBeenCalledWith('/lessons')
    expect(startTrackingSpy).not.toHaveBeenCalled()
  })

  it('marks 409 JOB_ALREADY_RUNNING and 4xx job submission failures as not retryable', async () => {
    vi.spyOn(apiClient, 'post')
      .mockResolvedValueOnce({ id: 'busy-lesson', title: 'Busy' })
      .mockRejectedValueOnce(
        new ApiError({
          status: 409,
          code: 'JOB_ALREADY_RUNNING',
          message: 'A job is already running for this lesson.',
        }),
      )
      .mockResolvedValueOnce({ id: 'forbidden-lesson', title: 'Forbidden' })
      .mockRejectedValueOnce(
        new ApiError({ status: 403, code: 'FORBIDDEN', message: 'Forbidden.' }),
      )

    await expect(
      jobService.createIngestionJob({
        title: 'Busy',
        sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
        sourceUrl: 'https://youtu.be/busy',
      }),
    ).rejects.toMatchObject({
      retryable: false,
      message: expect.stringMatching(/already being processed/i),
    })

    await expect(
      jobService.createIngestionJob({
        title: 'Forbidden',
        sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
        sourceUrl: 'https://youtu.be/forbidden',
      }),
    ).rejects.toMatchObject({ retryable: false })
  })

  it('resubmits an existing draft lesson without creating a new one', async () => {
    useAppConfigStore.getState().setApiMode(API_MODES.REAL)
    const postSpy = vi.spyOn(apiClient, 'post').mockResolvedValueOnce({
      job_id: 'retry-job-1',
      lesson_id: 'draft-lesson-1',
      status: JOB_STATUS.PENDING,
    })
    const startTrackingSpy = vi
      .spyOn(jobProgressSubject, 'startTracking')
      .mockImplementation(() => {})

    const created = await jobService.submitLessonForProcessing(
      'draft-lesson-1',
      'Queued Later',
    )

    expect(postSpy).toHaveBeenCalledTimes(1)
    expect(postSpy.mock.calls[0]?.[0]).toBe('/lessons/draft-lesson-1/jobs')
    expect(created.jobId).toBe('retry-job-1')
    expect(startTrackingSpy).toHaveBeenCalledWith('retry-job-1', {
      title: 'Queued Later',
      lessonId: 'draft-lesson-1',
    })
  })

  it('throws a clear error when POST /lessons/{id}/jobs omits job_id', async () => {
    vi.spyOn(apiClient, 'post')
      .mockResolvedValueOnce({ id: 'lesson-without-job' })
      .mockResolvedValueOnce({ lesson_id: 'lesson-without-job' })

    await expect(
      jobService.createIngestionJob({
        title: 'Broken Backend Response',
        sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
        sourceUrl: 'https://youtu.be/broken123',
      }),
    ).rejects.toThrow(/job_id/i)
  })

  it('invalidates /lessons cache when a tracked job fails', async () => {
    const invalidateSpy = vi.spyOn(apiClient, 'invalidateCache')
    const file = new File(['bytes'], 'fail-cache.mp3', { type: 'audio/mpeg' })
    const promise = jobService.createIngestionJob({
      title: 'Fail Cache Invalidation',
      sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
      file,
      simulateFailure: true,
    })

    await vi.advanceTimersByTimeAsync(250)
    await promise
    invalidateSpy.mockClear()

    await vi.advanceTimersByTimeAsync(2600)
    expect(invalidateSpy).toHaveBeenCalledWith('/lessons')
  })

  it('prunes cancellingJobIds when jobs are dismissed or cleared from jobStore', () => {
    const store = useJobStore.getState()
    store.upsertJob({
      jobId: 'job-prune-1',
      lessonId: 'lesson-1',
      status: JOB_STATUS.DONE,
      progress: 100,
      updatedAt: '2026-12-01T00:00:00Z',
    })
    store.upsertJob({
      jobId: 'job-prune-2',
      lessonId: 'lesson-2',
      status: JOB_STATUS.FAILED,
      progress: 40,
      updatedAt: '2026-12-01T00:00:00Z',
    })
    store.setJobCancelling('job-prune-1', true)
    store.setJobCancelling('job-prune-2', true)
    store.setJobRetrying('job-prune-1', true)
    store.setJobRetrying('job-prune-2', true)

    store.dismissJob('job-prune-1')
    expect(useJobStore.getState().cancellingJobIds['job-prune-1']).toBeUndefined()
    expect(useJobStore.getState().cancellingJobIds['job-prune-2']).toBe(true)
    expect(useJobStore.getState().retryingJobIds['job-prune-1']).toBeUndefined()
    expect(useJobStore.getState().retryingJobIds['job-prune-2']).toBe(true)

    store.clearCompletedJobs()
    expect(useJobStore.getState().cancellingJobIds['job-prune-2']).toBeUndefined()
    expect(useJobStore.getState().retryingJobIds['job-prune-2']).toBeUndefined()
  })

  it('returns 409 JOB_ALREADY_RUNNING from MockHttpClient when resubmitting a lesson with an active job, then allows retry after cancel', async () => {
    const firstPromise = jobService.createIngestionJob({
      title: 'Concurrent Submit Guard',
      sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
      sourceUrl: 'https://youtu.be/conflict-409',
    })
    await vi.advanceTimersByTimeAsync(250)
    const firstJob = await firstPromise

    // Second submission for the same lesson while active hits real MockHttpClient 409
    const duplicatePromise = jobService.submitLessonForProcessing(
      firstJob.lessonId,
      firstJob.title,
    )
    const assertion = expect(duplicatePromise).rejects.toMatchObject({
      name: 'LessonSubmissionError',
      retryable: false,
      message: expect.stringMatching(/already being processed/i),
    })
    await vi.advanceTimersByTimeAsync(250)
    await assertion

    // Cancelling marks the mock job CANCELLED, unblocking a fresh submission
    const cancelPromise = jobService.cancelJob(firstJob.jobId)
    await vi.advanceTimersByTimeAsync(250)
    await cancelPromise

    const retryPromise = jobService.submitLessonForProcessing(
      firstJob.lessonId,
      firstJob.title,
    )
    await vi.advanceTimersByTimeAsync(250)
    const retried = await retryPromise
    expect(retried.jobId).not.toBe(firstJob.jobId)
    expect(retried.status).toBe(JOB_STATUS.PENDING)
  })

  it('syncs terminal FAILED status from MockJobTransport back to MockHttpClient so retrying the lesson succeeds', async () => {
    const file = new File(['broken-bytes'], 'broken-retry.mp3', {
      type: 'audio/mpeg',
    })
    const createPromise = jobService.createIngestionJob({
      title: 'Retryable Mock Failure',
      sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
      file,
      simulateFailure: true,
    })
    await vi.advanceTimersByTimeAsync(250)
    const failedJob = await createPromise

    // Let MockJobTransport drive the failure to FAILED (100ms + 2 * 1200ms)
    await vi.advanceTimersByTimeAsync(2600)
    expect(useJobStore.getState().jobs[failedJob.jobId]?.status).toBe(
      JOB_STATUS.FAILED,
    )

    // Retrying the same lesson must NOT hit stale 409 JOB_ALREADY_RUNNING
    const retryPromise = jobService.submitLessonForProcessing(
      failedJob.lessonId,
      failedJob.title,
    )
    await vi.advanceTimersByTimeAsync(250)
    const retriedJob = await retryPromise
    expect(retriedJob.jobId).not.toBe(failedJob.jobId)
    expect(retriedJob.status).toBe(JOB_STATUS.PENDING)
  })

  it('keeps cancelling state after 202 in REAL mode until a terminal event arrives', async () => {
    useAppConfigStore.getState().setApiMode(API_MODES.REAL)
    vi.spyOn(jobProgressSubject, 'startTracking').mockImplementation(() => {})
    const cancelLocalSpy = vi.spyOn(jobProgressSubject, 'cancelJob')
    const postSpy = vi
      .spyOn(apiClient, 'post')
      .mockResolvedValueOnce(undefined)

    // Seed an active job snapshot in REAL mode
    vi.spyOn(jobProgressSubject, 'getSnapshot').mockReturnValue({
      jobId: 'real-running-job',
      lessonId: 'lesson-real-1',
      title: 'Real Running Job',
      status: JOB_STATUS.TRANSCRIBING,
      progress: 45,
      message: 'Transcribing...',
      error: null,
      updatedAt: '2026-12-04T00:00:00.000Z',
    })
    useJobStore.getState().upsertJob({
      jobId: 'real-running-job',
      lessonId: 'lesson-real-1',
      title: 'Real Running Job',
      status: JOB_STATUS.TRANSCRIBING,
      progress: 45,
      message: 'Transcribing...',
      error: null,
      updatedAt: '2026-12-04T00:00:00.000Z',
    })

    await jobService.cancelJob('real-running-job')

    expect(postSpy).toHaveBeenCalledWith(
      '/jobs/real-running-job/cancel',
      undefined,
      expect.objectContaining({ retries: 0 }),
    )
    expect(cancelLocalSpy).not.toHaveBeenCalled()
    expect(useJobStore.getState().cancellingJobIds['real-running-job']).toBe(
      true,
    )
    expect(useJobStore.getState().jobs['real-running-job']?.status).toBe(
      JOB_STATUS.TRANSCRIBING,
    )

    // Duplicate cancel while already awaiting terminal event must short-circuit
    await jobService.cancelJob('real-running-job')
    expect(postSpy).toHaveBeenCalledTimes(1)
    expect(useJobStore.getState().cancellingJobIds['real-running-job']).toBe(
      true,
    )

    // Terminal SSE event clears the cancelling flag
    useJobStore.getState().upsertJob({
      jobId: 'real-running-job',
      lessonId: 'lesson-real-1',
      title: 'Real Running Job',
      status: JOB_STATUS.CANCELLED,
      progress: 45,
      message: 'Processing was cancelled',
      error: null,
      updatedAt: '2026-12-04T00:00:05.000Z',
    })
    expect(
      useJobStore.getState().cancellingJobIds['real-running-job'],
    ).toBeUndefined()

    // Synchronous CANCELLED payload (e.g. PENDING job) settles immediately in REAL mode
    postSpy.mockResolvedValueOnce({
      job_id: 'real-pending-job',
      lesson_id: 'lesson-real-2',
      status: JOB_STATUS.CANCELLED,
      attempt: 1,
      max_attempts: 3,
      version: 2,
      error: null,
      error_kind: null,
      cancel_requested: false,
      created_at: '2026-12-04T00:00:00.000Z',
      updated_at: '2026-12-04T00:00:01.000Z',
    })
    await jobService.cancelJob('real-pending-job')
    expect(cancelLocalSpy).toHaveBeenCalledWith('real-pending-job')
    expect(
      useJobStore.getState().cancellingJobIds['real-pending-job'],
    ).toBeUndefined()
  })

  it('retries a FAILED job in place via POST /jobs/{id}/retry and rejects CANCELLED with 409', async () => {
    const file = new File(['broken-bytes'], 'retry-in-place.mp3', {
      type: 'audio/mpeg',
    })
    const createPromise = jobService.createIngestionJob({
      title: 'In-Place Retry Job',
      sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
      file,
      simulateFailure: true,
    })
    await vi.advanceTimersByTimeAsync(250)
    const failedJob = await createPromise

    await vi.advanceTimersByTimeAsync(2600)
    expect(useJobStore.getState().jobs[failedJob.jobId]?.status).toBe(
      JOB_STATUS.FAILED,
    )

    const postSpy = vi.spyOn(apiClient, 'post')
    const retryPromise = jobService.retryJob(failedJob.jobId)
    await vi.advanceTimersByTimeAsync(250)
    await retryPromise

    expect(postSpy).toHaveBeenCalledWith(
      `/jobs/${encodeURIComponent(failedJob.jobId)}/retry`,
      undefined,
      expect.objectContaining({ retries: 0 }),
    )
    expect(useJobStore.getState().jobs[failedJob.jobId]?.status).toBe(
      JOB_STATUS.PENDING,
    )

    // Retried mock job runs to DONE on the same jobId and marks the lesson READY (S1),
    // unblocking future submissions instead of leaving the lesson stuck in PROCESSING.
    await vi.advanceTimersByTimeAsync(5200)
    expect(useJobStore.getState().jobs[failedJob.jobId]?.status).toBe(
      JOB_STATUS.DONE,
    )
    const postRetrySubmit = jobService.submitLessonForProcessing(
      failedJob.lessonId,
      failedJob.title,
    )
    await vi.advanceTimersByTimeAsync(250)
    const resubmitted = await postRetrySubmit
    expect(resubmitted.status).toBe(JOB_STATUS.PENDING)
    const cancelResubmitted = jobService.cancelJob(resubmitted.jobId)
    await vi.advanceTimersByTimeAsync(250)
    await cancelResubmitted

    // Cancelling a fresh job and attempting POST /jobs/{id}/retry returns 409
    const cancelTargetPromise = jobService.createIngestionJob({
      title: 'Cancelled Not Retryable',
      sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
      sourceUrl: 'https://youtu.be/cancel-no-retry',
    })
    await vi.advanceTimersByTimeAsync(250)
    const cancelledJob = await cancelTargetPromise
    const cancelPromise = jobService.cancelJob(cancelledJob.jobId)
    await vi.advanceTimersByTimeAsync(250)
    await cancelPromise

    await expect(
      apiClient.post(`/jobs/${encodeURIComponent(cancelledJob.jobId)}/retry`),
    ).rejects.toMatchObject({ status: 409, code: 'INVALID_JOB_TRANSITION' })

    // PERMANENT failures are rejected by MockHttpClient with 409 INVALID_JOB_TRANSITION
    const permPromise = jobService.createIngestionJob({
      title: 'Permanent Failure Job',
      sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
      file: new File(['bad'], 'corrupt.mp3', { type: 'audio/mpeg' }),
      simulateFailure: true,
    })
    await vi.advanceTimersByTimeAsync(250)
    const permJob = await permPromise
    await vi.advanceTimersByTimeAsync(2600)

    // Force PERMANENT error_kind into mock table and verify 409 INVALID_JOB_TRANSITION
    const { syncMockJobStatus } = await import('@/patterns/proxy')
    const perm2Promise = jobService.createIngestionJob({
      title: 'Permanent Error Guard',
      sourceKind: MEDIA_SOURCE_KINDS.YOUTUBE,
      sourceUrl: 'https://youtu.be/perm-guard',
    })
    await vi.advanceTimersByTimeAsync(250)
    const perm2 = await perm2Promise
    syncMockJobStatus(perm2.jobId, JOB_STATUS.FAILED, 'Corrupt media', 'PERMANENT')
    await expect(
      apiClient.post(`/jobs/${encodeURIComponent(perm2.jobId)}/retry`),
    ).rejects.toMatchObject({ status: 409, code: 'INVALID_JOB_TRANSITION' })

    // Retrying a FAILED job while another job is already running for the same lesson returns 409 JOB_ALREADY_RUNNING
    const activeReplacementPromise = jobService.submitLessonForProcessing(
      permJob.lessonId,
      permJob.title,
    )
    await vi.advanceTimersByTimeAsync(250)
    const activeReplacement = await activeReplacementPromise
    await expect(
      apiClient.post(`/jobs/${encodeURIComponent(permJob.jobId)}/retry`),
    ).rejects.toMatchObject({ status: 409, code: 'JOB_ALREADY_RUNNING' })

    // Once a newer job finishes and marks the lesson READY, retrying the old FAILED job returns 409 INVALID_JOB_TRANSITION (S5)
    syncMockJobStatus(activeReplacement.jobId, JOB_STATUS.DONE)
    await expect(
      apiClient.post(`/jobs/${encodeURIComponent(permJob.jobId)}/retry`),
    ).rejects.toMatchObject({ status: 409, code: 'INVALID_JOB_TRANSITION' })
  })
})
