import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { API_MODES } from '@/config/env'
import { CreateLessonPage } from '@/pages/CreateLessonPage'
import { jobProgressSubject } from '@/patterns/observer'
import { ApiError } from '@/patterns/proxy'
import { jobService, LessonSubmissionError } from '@/services'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { useJobStore } from '@/store/jobStore'
import { JOB_STATUS } from '@/types/job.types'
import { LESSON_LEVELS, MEDIA_SOURCE_KINDS } from '@/types/lesson.types'

function renderCreateLessonPage() {
  return render(
    <MemoryRouter initialEntries={['/lessons/create']}>
      <CreateLessonPage />
    </MemoryRouter>,
  )
}

function getFileInput(): HTMLInputElement {
  return document.getElementById('lesson-audio-file') as HTMLInputElement
}

function createSizedFile(name: string, sizeBytes: number, type: string): File {
  const file = new File(['x'], name, { type })
  Object.defineProperty(file, 'size', { value: sizeBytes })
  return file
}

describe('CreateLessonPage — Local File Upload (Real Mode)', () => {
  beforeEach(() => {
    useAppConfigStore.setState({ apiMode: API_MODES.REAL })
    useAuthStore.getState().clearSession()
    useJobStore.getState().resetJobs()
  })

  afterEach(() => {
    jobProgressSubject.reset()
    useAppConfigStore.getState().resetConfig()
    useJobStore.getState().resetJobs()
    vi.restoreAllMocks()
  })

  it('enables Audio File upload in REAL mode without an unsupported notice', async () => {
    const user = userEvent.setup()
    renderCreateLessonPage()

    await user.click(screen.getByRole('tab', { name: /audio file/i }))

    expect(
      screen.queryByText(/does not accept file uploads yet/i),
    ).not.toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /start processing/i }),
    ).toBeEnabled()
  })

  it('validates blank title, empty file, unsupported extension, and >50 MB file before calling jobService', async () => {
    const user = userEvent.setup()
    const createSpy = vi.spyOn(jobService, 'createIngestionJob')
    renderCreateLessonPage()

    await user.click(screen.getByRole('tab', { name: /audio file/i }))

    // 1. Blank/whitespace title
    await user.type(screen.getByLabelText(/lesson title/i), '   ')
    await user.click(screen.getByRole('button', { name: /start processing/i }))
    expect(screen.getByRole('alert')).toHaveTextContent(
      /please enter a lesson title/i,
    )
    expect(createSpy).not.toHaveBeenCalled()

    // 2. Empty file (0 bytes)
    const emptyFile = new File([], 'empty.mp3', { type: 'audio/mpeg' })
    fireEvent.change(getFileInput(), { target: { files: [emptyFile] } })
    expect(screen.getByRole('alert')).toHaveTextContent(/empty/i)

    // 3. Unsupported extension (.txt)
    const textFile = new File(['hello'], 'notes.txt', { type: 'text/plain' })
    fireEvent.change(getFileInput(), { target: { files: [textFile] } })
    expect(screen.getByRole('alert')).toHaveTextContent(
      /unsupported file format/i,
    )

    // 4. Exceeds 50 MB limit
    const oversizedFile = createSizedFile(
      'huge.mp3',
      50 * 1024 * 1024 + 1,
      'audio/mpeg',
    )
    fireEvent.change(getFileInput(), { target: { files: [oversizedFile] } })
    expect(screen.getByRole('alert')).toHaveTextContent(/50 mb/i)

    expect(createSpy).not.toHaveBeenCalled()
  })

  it('submits a valid local audio file in REAL mode and clears the form on success', async () => {
    const user = userEvent.setup()
    const file = new File(['mp3-bytes'], 'coffee-talk.mp3', {
      type: 'audio/mpeg',
    })
    const createSpy = vi
      .spyOn(jobService, 'createIngestionJob')
      .mockResolvedValueOnce({
        jobId: 'job-upload-1',
        lessonId: 'lesson-upload-1',
        title: 'Coffee Talk',
        status: JOB_STATUS.PENDING,
        createdAt: '2026-12-09T00:00:00Z',
      })

    renderCreateLessonPage()

    await user.click(screen.getByRole('tab', { name: /audio file/i }))
    fireEvent.change(getFileInput(), { target: { files: [file] } })

    const titleInput = screen.getByLabelText(/lesson title/i)
    await user.clear(titleInput)
    await user.type(titleInput, 'Coffee Talk')
    await user.selectOptions(screen.getByLabelText(/level/i), LESSON_LEVELS.B2)
    await user.selectOptions(screen.getByLabelText(/language/i), 'en-GB')
    await user.click(screen.getByRole('button', { name: /start processing/i }))

    await waitFor(() => {
      expect(createSpy).toHaveBeenCalledWith({
        title: 'Coffee Talk',
        sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
        sourceUrl: undefined,
        file,
        level: LESSON_LEVELS.B2,
        language: 'en-GB',
        simulateFailure: false,
      })
    })
    expect(titleInput).toHaveValue('')
    expect(screen.queryByText('coffee-talk.mp3')).not.toBeInTheDocument()
  })

  it.each([
    {
      label: '400 INVALID_MEDIA',
      error: new ApiError({
        status: 400,
        code: 'INVALID_MEDIA',
        message: 'Media file cannot be empty',
      }),
      expected: /uploaded file is empty or invalid/i,
    },
    {
      label: '400 INVALID_LESSON (preserves backend detail)',
      error: new ApiError({
        status: 400,
        code: 'INVALID_LESSON',
        message: 'A lesson needs a title',
      }),
      expected: 'A lesson needs a title',
    },
    {
      label: '400 INVALID_LESSON (fallback when message is blank)',
      error: new ApiError({
        status: 400,
        code: 'INVALID_LESSON',
        message: '   ',
      }),
      expected: /invalid lesson metadata/i,
    },
    {
      label: '413 MEDIA_TOO_LARGE',
      error: new ApiError({
        status: 413,
        code: 'MEDIA_TOO_LARGE',
        message: 'Media file size exceeds limit',
      }),
      expected: /exceeds the 50 MB upload limit/i,
    },
    {
      label: '413 HTTP_413 non-JSON fallback',
      error: new ApiError({
        status: 413,
        code: 'HTTP_413',
        message: 'Request failed with status 413.',
      }),
      expected: /exceeds the 50 MB upload limit/i,
    },
    {
      label: '415 UNSUPPORTED_MEDIA_FORMAT (magic bytes)',
      error: new ApiError({
        status: 415,
        code: 'UNSUPPORTED_MEDIA_FORMAT',
        message: 'File content does not match declared mp3 format',
      }),
      expected: /unsupported file format or invalid file content/i,
    },
    {
      label: '422 VALIDATION_ERROR (preserves field detail)',
      error: new ApiError({
        status: 422,
        code: 'VALIDATION_ERROR',
        message: 'title: String should have at most 200 characters',
      }),
      expected: 'title: String should have at most 200 characters',
    },
    {
      label: '422 VALIDATION_ERROR (fallback when message is blank)',
      error: new ApiError({
        status: 422,
        code: 'VALIDATION_ERROR',
        message: '',
      }),
      expected: /submitted lesson data is invalid/i,
    },
  ])(
    'maps backend $label error on local upload and keeps form state',
    async ({ error, expected }) => {
      const user = userEvent.setup()
      const file = new File(['spoofed'], 'spoofed.mp3', { type: 'audio/mpeg' })
      vi.spyOn(jobService, 'createIngestionJob').mockRejectedValueOnce(error)

      renderCreateLessonPage()

      await user.click(screen.getByRole('tab', { name: /audio file/i }))
      fireEvent.change(getFileInput(), { target: { files: [file] } })

      const titleInput = screen.getByLabelText(/lesson title/i)
      await user.clear(titleInput)
      await user.type(titleInput, 'Spoofed Lesson')
      await user.click(
        screen.getByRole('button', { name: /start processing/i }),
      )

      const alert = await screen.findByRole('alert')
      expect(alert).toHaveTextContent(expected)
      expect(titleInput).toHaveValue('Spoofed Lesson')
      expect(screen.getByText('spoofed.mp3')).toBeInTheDocument()
    },
  )

  it('preserves original error.message for 422 errors on YouTube tab', async () => {
    const user = userEvent.setup()
    vi.spyOn(jobService, 'createIngestionJob').mockRejectedValueOnce(
      new ApiError({
        status: 422,
        code: 'VALIDATION_ERROR',
        message: 'media_path: The media URL is not allowed',
      }),
    )

    renderCreateLessonPage()

    await user.type(screen.getByLabelText(/lesson title/i), 'YouTube Lesson')
    await user.type(
      screen.getByLabelText(/youtube url/i),
      'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
    )
    await user.click(screen.getByRole('button', { name: /start processing/i }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(
      'media_path: The media URL is not allowed',
    )
  })

  it('retries only job submission without re-calling createIngestionJob when Step 2 fails after upload', async () => {
    const user = userEvent.setup()
    const file = new File(['mp3-bytes'], 'draft-retry.mp3', {
      type: 'audio/mpeg',
    })
    const createSpy = vi
      .spyOn(jobService, 'createIngestionJob')
      .mockRejectedValueOnce(
        new LessonSubmissionError(
          'lesson-draft-99',
          'Draft Retry Lesson',
          new ApiError({
            status: 503,
            code: 'QUEUE_UNAVAILABLE',
            message: 'The processing queue is unavailable.',
          }),
          true,
        ),
      )
    const resubmitSpy = vi
      .spyOn(jobService, 'submitLessonForProcessing')
      .mockResolvedValueOnce({
        jobId: 'job-resubmitted-99',
        lessonId: 'lesson-draft-99',
        title: 'Draft Retry Lesson',
        status: JOB_STATUS.PENDING,
        createdAt: '2026-12-09T00:00:00Z',
      })

    renderCreateLessonPage()

    await user.click(screen.getByRole('tab', { name: /audio file/i }))
    fireEvent.change(getFileInput(), { target: { files: [file] } })

    const titleInput = screen.getByLabelText(/lesson title/i)
    await user.clear(titleInput)
    await user.type(titleInput, 'Draft Retry Lesson')
    await user.click(screen.getByRole('button', { name: /start processing/i }))

    const retryButton = await screen.findByRole('button', {
      name: /retry processing this draft/i,
    })
    await user.click(retryButton)

    await waitFor(() => {
      expect(resubmitSpy).toHaveBeenCalledWith(
        'lesson-draft-99',
        'Draft Retry Lesson',
      )
    })
    expect(createSpy).toHaveBeenCalledTimes(1)
  })
})
