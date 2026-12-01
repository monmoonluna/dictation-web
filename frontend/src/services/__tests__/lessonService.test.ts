import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  DEFAULT_LIBRARY_FILTERS,
  filterAndSortLessons,
} from '@/features/library/filterTypes'
import {
  MOCK_DEMO_CREDENTIALS,
  MockHttpClient,
} from '@/patterns/proxy/MockHttpClient'
import {
  LESSON_LEVELS,
  LESSON_STATUS,
  LESSON_VISIBILITY,
  MEDIA_SOURCE_KINDS,
  pageToOffset,
} from '@/types'
import {
  mapLessonDtoToLessonDetail,
  mapLessonDtoToLessonSummary,
} from '../lessonService'

describe('lessonService DTO mappers & pagination', () => {
  it('maps minimal backend LessonResponse DTOs safely using level and visibility defaults', () => {
    const mapped = mapLessonDtoToLessonSummary({
      id: 'lesson-uuid-42',
      title: 'Minimal Backend Lesson',
      description: 'Short transcript preview text.',
      level: 'b2',
      visibility: 'pending_review',
    })

    expect(mapped).toEqual({
      id: 'lesson-uuid-42',
      title: 'Minimal Backend Lesson',
      description: 'Short transcript preview text.',
      sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
      sourceUrl: undefined,
      language: 'en',
      level: LESSON_LEVELS.B2,
      visibility: LESSON_VISIBILITY.PENDING_REVIEW,
      status: LESSON_STATUS.READY,
      tags: [],
      durationSeconds: 0,
      sentenceCount: 0,
      ownerId: '',
      createdAt: undefined,
      updatedAt: undefined,
    })

    const datedLesson = mapLessonDtoToLessonSummary({
      id: 'lesson-uuid-99',
      title: 'Dated Transcript Lesson',
      description: 'Transcript with date.',
      level: 'B1',
      created_at: '2026-11-30T10:00:00Z',
    })

    const filtered = filterAndSortLessons([mapped, datedLesson], {
      ...DEFAULT_LIBRARY_FILTERS,
      query: 'transcript',
    })
    expect(filtered.map((item) => item.id)).toEqual([
      'lesson-uuid-99',
      'lesson-uuid-42',
    ])
  })

  it('maps full snake_case backend lesson detail DTOs with index-keyed sentences', () => {
    const detail = mapLessonDtoToLessonDetail({
      id: 'lesson-uuid-1',
      owner_id: 'owner-uuid-1',
      title: 'Morning Coffee',
      description: 'Daily cafe listening',
      source_type: 'youtube',
      source_url: 'https://youtube.com/watch?v=demo',
      audio_url: '/api/v1/lessons/lesson-uuid-1/media',
      language: 'en',
      level: 'A2',
      visibility: 'private',
      status: 'ready',
      tags: ['daily', 'cafe'],
      duration_seconds: 95,
      created_at: '2026-11-30T10:00:00Z',
      sentences: [
        {
          index: 0,
          text: 'Could I have a flat white please?',
          start_seconds: 0,
          end_seconds: 3.4,
        },
      ],
    })

    expect(detail.id).toBe('lesson-uuid-1')
    expect(detail.sourceKind).toBe(MEDIA_SOURCE_KINDS.YOUTUBE)
    expect(detail.level).toBe(LESSON_LEVELS.A2)
    expect(detail.visibility).toBe(LESSON_VISIBILITY.PRIVATE)
    expect(detail.status).toBe(LESSON_STATUS.READY)
    expect(detail.audioUrl).toBe('/api/v1/lessons/lesson-uuid-1/media')
    expect(detail.sentenceCount).toBe(1)
    expect(detail.sentences).toEqual([
      {
        index: 0,
        text: 'Could I have a flat white please?',
        startSeconds: 0,
        endSeconds: 3.4,
      },
    ])
  })

  it('converts 1-based page/pageSize to contract limit/offset with 100 cap', () => {
    expect(pageToOffset(1, 20)).toEqual({ limit: 20, offset: 0 })
    expect(pageToOffset(3, 20)).toEqual({ limit: 20, offset: 40 })
    expect(pageToOffset(2, 250)).toEqual({ limit: 100, offset: 100 })
  })
})

describe('MockHttpClient auth validation and AbortSignal parity', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it('rejects unknown emails and wrong passwords while allowing seeded demo and registered accounts', async () => {
    const mock = new MockHttpClient({ latencyMs: 0 })

    await expect(
      mock.post('/auth/login', {
        email: 'nobody@example.com',
        password: 'password123',
      }),
    ).rejects.toMatchObject({
      status: 401,
      code: 'INVALID_CREDENTIALS',
    })

    await expect(
      mock.post('/auth/login', {
        email: MOCK_DEMO_CREDENTIALS.email,
        password: 'not-the-right-password',
      }),
    ).rejects.toMatchObject({
      status: 401,
      code: 'INVALID_CREDENTIALS',
    })

    const demoTokens = await mock.post<{ access_token: string }>(
      '/auth/login',
      {
        email: MOCK_DEMO_CREDENTIALS.email,
        password: MOCK_DEMO_CREDENTIALS.password,
      },
    )
    expect(demoTokens.access_token).toContain(MOCK_DEMO_CREDENTIALS.email)

    await mock.post('/auth/register', {
      email: 'newuser@example.com',
      password: 'password123',
      full_name: 'New User',
    })
    const newTokens = await mock.post<{ access_token: string }>('/auth/login', {
      email: 'newuser@example.com',
      password: 'password123',
    })
    expect(newTokens.access_token).toContain('newuser@example.com')
  })

  it('accepts snake_case lesson write bodies using level and visibility', async () => {
    const mock = new MockHttpClient({ latencyMs: 0 })

    const created = await mock.post<Record<string, unknown>>('/lessons', {
      title: 'BBC News Digest',
      source_type: MEDIA_SOURCE_KINDS.YOUTUBE,
      source_url: 'https://youtube.com/watch?v=abc',
      level: LESSON_LEVELS.C1,
      tags: ['news'],
      duration_seconds: 300,
    })

    expect(created).toMatchObject({
      title: 'BBC News Digest',
      source_type: MEDIA_SOURCE_KINDS.YOUTUBE,
      source_url: 'https://youtube.com/watch?v=abc',
      level: LESSON_LEVELS.C1,
      visibility: LESSON_VISIBILITY.PRIVATE,
      tags: ['news'],
      duration_seconds: 300,
    })

    const patched = await mock.patch<Record<string, unknown>>(
      `/lessons/${String(created.id)}`,
      { visibility: LESSON_VISIBILITY.PENDING_REVIEW, source_url: null },
    )
    expect(patched).toMatchObject({
      id: created.id,
      title: 'BBC News Digest',
      visibility: LESSON_VISIBILITY.PENDING_REVIEW,
      source_url: null,
    })
  })

  it('returns PaginatedResponse { items, total, limit, offset } from MockHttpClient GET /lessons', async () => {
    const mock = new MockHttpClient({ latencyMs: 0 })
    const page1 = await mock.get<{
      items: unknown[]
      total: number
      limit: number
      offset: number
    }>('/lessons', { query: { limit: 3, offset: 2 } })

    expect(page1.limit).toBe(3)
    expect(page1.offset).toBe(2)
    expect(page1.total).toBeGreaterThanOrEqual(9)
    expect(page1.items).toHaveLength(3)
  })

  it('cancels pending requests when AbortSignal fires', async () => {
    vi.useFakeTimers()
    const mock = new MockHttpClient({ latencyMs: 200 })
    const controller = new AbortController()

    const pending = mock.get('/lessons', { signal: controller.signal })
    controller.abort()

    await expect(pending).rejects.toMatchObject({
      status: 0,
      code: 'REQUEST_ABORTED',
      isAborted: true,
      isRetryable: false,
    })
  })

  it('rejects malformed job cancel paths and only accepts /jobs/:id/cancel', async () => {
    const mock = new MockHttpClient({ latencyMs: 0 })

    await expect(mock.post('/jobs/cancel')).rejects.toMatchObject({
      status: 404,
      code: 'MOCK_ROUTE_NOT_FOUND',
    })
    await expect(mock.post('/jobs/a/b/cancel')).rejects.toMatchObject({
      status: 404,
      code: 'MOCK_ROUTE_NOT_FOUND',
    })
    await expect(mock.post('/jobs/job-123/cancel')).resolves.toBeUndefined()
  })

  it('marks simulate_failure lessons as failed and preserves lowercase LessonStatus on POST /lessons', async () => {
    const mock = new MockHttpClient({ latencyMs: 0 })

    const okResponse = await mock.post<Record<string, unknown>>('/lessons', {
      title: 'Healthy Lesson',
      source_type: MEDIA_SOURCE_KINDS.YOUTUBE,
      source_url: 'https://youtu.be/healthy',
    })
    expect(okResponse.status).toBe(LESSON_STATUS.READY)
    expect(okResponse.job_id).toBeTruthy()

    const failedResponse = await mock.post<Record<string, unknown>>('/lessons', {
      title: 'Simulated Failure Lesson',
      source_type: MEDIA_SOURCE_KINDS.YOUTUBE,
      source_url: 'https://youtu.be/fail',
      simulate_failure: true,
    })
    expect(failedResponse.status).toBe(LESSON_STATUS.FAILED)

    const listed = await mock.get<{
      items: Array<{ id: string; status: string }>
    }>('/lessons')
    const failedInLibrary = listed.items.find(
      (item) => item.id === failedResponse.lesson_id,
    )
    expect(failedInLibrary?.status).toBe(LESSON_STATUS.FAILED)
  })
})
