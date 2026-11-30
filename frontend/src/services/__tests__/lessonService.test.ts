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
  DIFFICULTY_LEVELS,
  LESSON_VISIBILITY,
  MEDIA_SOURCE_KINDS,
} from '@/types'
import {
  mapLessonDtoToLessonDetail,
  mapLessonDtoToLessonSummary,
} from '../lessonService'

describe('lessonService DTO mappers', () => {
  it('maps minimal backend LessonResponse DTOs safely without crashing library filtering', () => {
    const mapped = mapLessonDtoToLessonSummary({
      id: 42,
      title: 'Minimal Backend Lesson',
      content: 'Short transcript preview text.',
      difficulty: 'b2',
    })

    expect(mapped).toEqual({
      id: '42',
      title: 'Minimal Backend Lesson',
      description: 'Short transcript preview text.',
      sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
      sourceUrl: undefined,
      language: 'en',
      difficulty: DIFFICULTY_LEVELS.B2,
      visibility: LESSON_VISIBILITY.PRIVATE,
      tags: [],
      durationSeconds: 0,
      sentenceCount: 0,
      ownerId: '',
      createdAt: undefined,
    })

    const datedLesson = mapLessonDtoToLessonSummary({
      id: 99,
      title: 'Dated Transcript Lesson',
      content: 'Transcript with date.',
      difficulty: 'B1',
      created_at: '2026-11-30T10:00:00Z',
    })

    const filtered = filterAndSortLessons([mapped, datedLesson], {
      ...DEFAULT_LIBRARY_FILTERS,
      query: 'transcript',
    })
    expect(filtered.map((item) => item.id)).toEqual(['99', '42'])
  })

  it('maps full snake_case backend lesson detail DTOs including sentences', () => {
    const detail = mapLessonDtoToLessonDetail({
      id: 'lesson-uuid-1',
      owner_id: 'owner-uuid-1',
      title: 'Morning Coffee',
      description: 'Daily cafe listening',
      source_type: 'youtube',
      source_url: 'https://youtube.com/watch?v=demo',
      media_path: '/media/lesson-uuid-1.mp3',
      language: 'en',
      difficulty: 'A2',
      visibility: 'private',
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
    expect(detail.visibility).toBe(LESSON_VISIBILITY.PRIVATE)
    expect(detail.audioUrl).toBe('/media/lesson-uuid-1.mp3')
    expect(detail.sentenceCount).toBe(1)
    expect(detail.sentences).toEqual([
      {
        id: 'lesson-uuid-1-s0',
        index: 0,
        text: 'Could I have a flat white please?',
        startSeconds: 0,
        endSeconds: 3.4,
        clozeIndexes: undefined,
      },
    ])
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

  it('accepts snake_case lesson write bodies, matching its snake_case responses', async () => {
    const mock = new MockHttpClient({ latencyMs: 0 })

    const created = await mock.post<Record<string, unknown>>('/lessons', {
      title: 'BBC News Digest',
      source_type: MEDIA_SOURCE_KINDS.YOUTUBE,
      source_url: 'https://youtube.com/watch?v=abc',
      difficulty: DIFFICULTY_LEVELS.C1,
      tags: ['news'],
      duration_seconds: 300,
    })

    expect(created).toMatchObject({
      title: 'BBC News Digest',
      source_type: MEDIA_SOURCE_KINDS.YOUTUBE,
      source_url: 'https://youtube.com/watch?v=abc',
      difficulty: DIFFICULTY_LEVELS.C1,
      visibility: LESSON_VISIBILITY.PRIVATE,
      tags: ['news'],
      duration_seconds: 300,
    })

    const patched = await mock.patch<Record<string, unknown>>(
      `/lessons/${String(created.id)}`,
      { visibility: LESSON_VISIBILITY.PUBLIC, source_url: null },
    )
    expect(patched).toMatchObject({
      id: created.id,
      title: 'BBC News Digest',
      visibility: LESSON_VISIBILITY.PUBLIC,
      source_url: null,
    })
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
})
