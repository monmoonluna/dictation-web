import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  DEFAULT_LIBRARY_FILTERS,
  filterAndSortLessons,
  parseLibrarySearchQuery,
} from '@/features/library/filterTypes'
import { apiClient, resetMockHttpClient } from '@/patterns/proxy'
import {
  MOCK_ADMIN_CREDENTIALS,
  MOCK_DEMO_CREDENTIALS,
  MockHttpClient,
} from '@/patterns/proxy/MockHttpClient'
import type { RequestConfig } from '@/patterns/proxy/IApiClient'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { useToastStore } from '@/store/toastStore'
import {
  LESSON_LEVELS,
  LESSON_STATUS,
  LESSON_VISIBILITY,
  MEDIA_SOURCE_KINDS,
  pageToOffset,
} from '@/types'
import { authService } from '../authService'
import { statsService } from '../statsService'
import {
  lessonService,
  mapLessonDtoToLessonDetail,
  mapLessonDtoToLessonSummary,
} from '../lessonService'

describe('lessonService DTO mappers & pagination', () => {
  it('maps OpenAPI LessonSummaryResponse DTOs preserving nullable level and supporting #tag search', () => {
    const mapped = mapLessonDtoToLessonSummary({
      id: 'lesson-uuid-42',
      owner_id: 'owner-uuid-42',
      title: 'Minimal Backend Lesson',
      source_type: 'local_file',
      language: 'en',
      level: null,
      visibility: 'pending_review',
      status: 'ready',
      tags: ['transcript'],
      duration_seconds: 0,
      sentence_count: 0,
      created_at: '2026-11-29T10:00:00Z',
      updated_at: '2026-11-29T10:00:00Z',
    })

    expect(mapped).toEqual({
      id: 'lesson-uuid-42',
      title: 'Minimal Backend Lesson',
      sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
      language: 'en',
      level: null,
      visibility: LESSON_VISIBILITY.PENDING_REVIEW,
      status: LESSON_STATUS.READY,
      tags: ['transcript'],
      durationSeconds: 0,
      sentenceCount: 0,
      ownerId: 'owner-uuid-42',
      createdAt: '2026-11-29T10:00:00Z',
      updatedAt: '2026-11-29T10:00:00Z',
    })
    expect(mapped).not.toHaveProperty('description')
    expect(mapped).not.toHaveProperty('sourceUrl')

    const datedLesson = mapLessonDtoToLessonSummary({
      id: 'lesson-uuid-99',
      owner_id: 'owner-uuid-99',
      title: 'Dated Transcript Lesson',
      source_type: 'youtube',
      language: 'en',
      level: 'B1',
      visibility: 'private',
      status: 'ready',
      tags: [],
      duration_seconds: 120,
      sentence_count: 10,
      created_at: '2026-11-30T10:00:00Z',
      updated_at: '2026-11-30T10:00:00Z',
    })

    // Plain text searches titles only (matching backend LessonRepository.search)
    const filtered = filterAndSortLessons([mapped, datedLesson], {
      ...DEFAULT_LIBRARY_FILTERS,
      query: 'transcript',
    })
    expect(filtered.map((item) => item.id)).toEqual(['lesson-uuid-99'])

    // Searching with leading '#' matches tags (single, multi-tag AND, and bare '#')
    const hashFiltered = filterAndSortLessons([mapped, datedLesson], {
      ...DEFAULT_LIBRARY_FILTERS,
      query: '#transcript',
    })
    expect(hashFiltered.map((item) => item.id)).toEqual(['lesson-uuid-42'])

    const multiTagLesson = {
      ...mapped,
      id: 'lesson-multi-tag',
      tags: ['daily-life', 'british'],
    }
    expect(
      filterAndSortLessons([mapped, multiTagLesson], {
        ...DEFAULT_LIBRARY_FILTERS,
        query: '#daily-life #british',
      }).map((item) => item.id),
    ).toEqual(['lesson-multi-tag'])
    expect(
      filterAndSortLessons([mapped, multiTagLesson], {
        ...DEFAULT_LIBRARY_FILTERS,
        query: '#daily-life,british',
      }).map((item) => item.id),
    ).toEqual(['lesson-multi-tag'])
    expect(
      filterAndSortLessons([mapped, multiTagLesson], {
        ...DEFAULT_LIBRARY_FILTERS,
        query: '#',
      }),
    ).toHaveLength(2)
    // Exact case-sensitive tag match mirrors backend ARRAY @>
    expect(
      filterAndSortLessons([mapped, datedLesson], {
        ...DEFAULT_LIBRARY_FILTERS,
        query: '#Transcript',
      }),
    ).toEqual([])
    // Mixed title + #tag queries work in either order
    expect(
      filterAndSortLessons([mapped, multiTagLesson], {
        ...DEFAULT_LIBRARY_FILTERS,
        query: 'minimal #british',
      }).map((item) => item.id),
    ).toEqual(['lesson-multi-tag'])
    expect(
      filterAndSortLessons([mapped, multiTagLesson], {
        ...DEFAULT_LIBRARY_FILTERS,
        query: '#british minimal',
      }).map((item) => item.id),
    ).toEqual(['lesson-multi-tag'])
    // Title words separated by a tag are not glued into one phrase: the first
    // run is the server `q`, the rest are ANDed client-side (even once synced).
    expect(
      filterAndSortLessons([mapped, multiTagLesson], {
        ...DEFAULT_LIBRARY_FILTERS,
        query: 'minimal #british lesson',
      }).map((item) => item.id),
    ).toEqual(['lesson-multi-tag'])
    expect(
      filterAndSortLessons([mapped, multiTagLesson], {
        ...DEFAULT_LIBRARY_FILTERS,
        query: 'minimal #british absent',
      }),
    ).toEqual([])
    expect(
      filterAndSortLessons(
        [mapped, multiTagLesson],
        { ...DEFAULT_LIBRARY_FILTERS, query: 'minimal #british absent' },
        null,
        { serverSynced: true },
      ),
    ).toEqual([])
    expect(
      filterAndSortLessons(
        [mapped, multiTagLesson],
        {
          ...DEFAULT_LIBRARY_FILTERS,
          query: 'server-synonym #server-tag lesson',
        },
        null,
        { serverSynced: true },
      ).map((item) => item.id),
    ).toEqual(['lesson-uuid-42', 'lesson-multi-tag'])
    expect(parseLibrarySearchQuery('coffee #british london')).toEqual({
      q: 'coffee',
      tags: ['british'],
      extraTerms: ['london'],
    })
    expect(
      parseLibrarySearchQuery('#british coffee #daily-life london'),
    ).toEqual({
      q: 'coffee',
      tags: ['british', 'daily-life'],
      extraTerms: ['london'],
    })
    expect(parseLibrarySearchQuery('coffee #british #daily-life')).toEqual({
      q: 'coffee',
      tags: ['british', 'daily-life'],
      extraTerms: [],
    })

    // Filtering by B1 excludes lessons with level: null
    const b1Filtered = filterAndSortLessons([mapped, datedLesson], {
      ...DEFAULT_LIBRARY_FILTERS,
      levels: [LESSON_LEVELS.B1],
    })
    expect(b1Filtered.map((item) => item.id)).toEqual(['lesson-uuid-99'])
  })

  it('maps LessonDetailResponse DTOs without leaking server-side media_path into audioUrl', () => {
    const detailWithoutAudioUrl = mapLessonDtoToLessonDetail({
      id: 'lesson-uuid-1',
      owner_id: 'owner-uuid-1',
      title: 'Morning Coffee',
      source_type: 'youtube',
      media_path: '/var/data/dictation/lesson-uuid-1.wav',
      language: 'en',
      level: 'A2',
      visibility: 'private',
      status: 'ready',
      tags: ['daily', 'cafe'],
      duration_seconds: 95,
      sentence_count: 1,
      created_at: '2026-11-30T10:00:00Z',
      updated_at: '2026-11-30T10:00:00Z',
      error_message: null,
      sentences: [
        {
          index: 0,
          text: 'Could I have a flat white please?',
          start_seconds: 0,
          end_seconds: 3.4,
        },
      ],
    })

    expect(detailWithoutAudioUrl.id).toBe('lesson-uuid-1')
    expect(detailWithoutAudioUrl.sourceKind).toBe(MEDIA_SOURCE_KINDS.YOUTUBE)
    expect(detailWithoutAudioUrl.level).toBe(LESSON_LEVELS.A2)
    expect(detailWithoutAudioUrl.visibility).toBe(LESSON_VISIBILITY.PRIVATE)
    expect(detailWithoutAudioUrl.status).toBe(LESSON_STATUS.READY)
    // Must NEVER fall back to server-side media_path
    expect(detailWithoutAudioUrl.audioUrl).toBeNull()
    expect(detailWithoutAudioUrl.sentenceCount).toBe(1)
    expect(detailWithoutAudioUrl.sentences).toEqual([
      {
        index: 0,
        text: 'Could I have a flat white please?',
        startSeconds: 0,
        endSeconds: 3.4,
      },
    ])

    const detailWithAudioUrl = mapLessonDtoToLessonDetail({
      id: 'lesson-uuid-2',
      owner_id: 'owner-uuid-1',
      title: 'Streamable Lesson',
      source_type: 'local_file',
      media_path: '/var/data/dictation/lesson-uuid-2.wav',
      audio_url: '/api/v1/lessons/lesson-uuid-2/media',
      language: 'en',
      level: 'B2',
      visibility: 'public',
      status: 'ready',
      tags: [],
      duration_seconds: 60,
      sentence_count: 0,
      created_at: '2026-11-30T10:00:00Z',
      updated_at: '2026-11-30T10:00:00Z',
      error_message: null,
      sentences: [],
    })
    expect(detailWithAudioUrl.audioUrl).toBe(
      '/api/v1/lessons/lesson-uuid-2/media',
    )
  })

  it('converts 1-based page/pageSize to contract limit/offset with 100 cap', () => {
    expect(pageToOffset(1, 20)).toEqual({ limit: 20, offset: 0 })
    expect(pageToOffset(3, 20)).toEqual({ limit: 20, offset: 40 })
    expect(pageToOffset(2, 250)).toEqual({ limit: 100, offset: 100 })
  })
})

async function signInMock(
  mock: MockHttpClient,
  credentials: { email: string; password: string },
): Promise<RequestConfig> {
  const tokens = await mock.post<{ access_token: string }>('/auth/login', {
    email: credentials.email,
    password: credentials.password,
  })
  return { headers: { Authorization: `Bearer ${tokens.access_token}` } }
}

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

  it('supports OpenAPI lesson mutations: PATCH title/level/tags (including level: null) and PUT /lessons/:id/visibility', async () => {
    const mock = new MockHttpClient({ latencyMs: 0 })
    const auth = await signInMock(mock, MOCK_DEMO_CREDENTIALS)

    const created = await mock.post<Record<string, unknown>>(
      '/lessons',
      {
        title: 'BBC News Digest',
        source_type: MEDIA_SOURCE_KINDS.YOUTUBE,
        level: LESSON_LEVELS.C1,
        tags: ['news'],
        duration_seconds: 300,
      },
      auth,
    )

    expect(created).toMatchObject({
      title: 'BBC News Digest',
      source_type: MEDIA_SOURCE_KINDS.YOUTUBE,
      level: LESSON_LEVELS.C1,
      visibility: LESSON_VISIBILITY.PRIVATE,
      tags: ['news'],
      duration_seconds: 300,
    })

    // PATCH updates title/level/tags (including clearing level to null) and does not mutate visibility
    const patched = await mock.patch<Record<string, unknown>>(
      `/lessons/${String(created.id)}`,
      {
        level: null,
        tags: ['news', 'updated'],
        visibility: LESSON_VISIBILITY.PUBLIC,
      },
      auth,
    )
    expect(patched).toMatchObject({
      id: created.id,
      title: 'BBC News Digest',
      level: null,
      tags: ['news', 'updated'],
      visibility: LESSON_VISIBILITY.PRIVATE,
    })

    // Visibility transitions go through PUT /lessons/:id/visibility
    const shared = await mock.put<Record<string, unknown>>(
      `/lessons/${String(created.id)}/visibility`,
      { visibility: LESSON_VISIBILITY.PENDING_REVIEW },
      auth,
    )
    expect(shared).toMatchObject({
      id: created.id,
      owner_id: 'mock-user-demo',
      visibility: LESSON_VISIBILITY.PENDING_REVIEW,
    })
  })

  it('locks an account out of every authenticated route at once, like the backend', async () => {
    const mock = new MockHttpClient({ latencyMs: 0 })
    const admin = await signInMock(mock, MOCK_ADMIN_CREDENTIALS)
    const mayaTokens = await mock.post<{
      access_token: string
      refresh_token: string
    }>('/auth/login', { email: 'maya@example.com', password: 'password123' })
    const maya: RequestConfig = {
      headers: { Authorization: `Bearer ${mayaTokens.access_token}` },
    }
    await expect(mock.get('/users/me', maya)).resolves.toMatchObject({
      email: 'maya@example.com',
    })

    await mock.patch('/admin/users/mock-user-maya', { is_active: false }, admin)

    // Existing access tokens fail with 401 INVALID_TOKEN (get_current_user wraps DomainError).
    await expect(mock.get('/users/me', maya)).rejects.toMatchObject({
      status: 401,
      code: 'INVALID_TOKEN',
    })
    await expect(mock.get('/lessons', maya)).rejects.toMatchObject({
      status: 401,
      code: 'INVALID_TOKEN',
    })
    // RefreshTokens raises InactiveUserError directly -> 403 USER_INACTIVE.
    await expect(
      mock.post('/auth/refresh', { refresh_token: mayaTokens.refresh_token }),
    ).rejects.toMatchObject({ status: 403, code: 'USER_INACTIVE' })

    // A fresh login still reports the dedicated 403 USER_INACTIVE.
    await expect(
      mock.post('/auth/login', {
        email: 'maya@example.com',
        password: 'password123',
      }),
    ).rejects.toMatchObject({ status: 403, code: 'USER_INACTIVE' })
  })

  it('only lets admins set a lesson straight to public, like backend SetVisibility', async () => {
    const mock = new MockHttpClient({ latencyMs: 0 })
    const demo = await signInMock(mock, MOCK_DEMO_CREDENTIALS)
    const admin = await signInMock(mock, MOCK_ADMIN_CREDENTIALS)

    await expect(
      mock.put(
        '/lessons/my-standup-notes/visibility',
        { visibility: LESSON_VISIBILITY.PUBLIC },
        demo,
      ),
    ).rejects.toMatchObject({
      status: 400,
      code: 'INVALID_LESSON',
      message: 'A lesson must be reviewed before it becomes public',
    })
    await expect(
      mock.put(
        '/lessons/my-standup-notes/visibility',
        { visibility: LESSON_VISIBILITY.PUBLIC },
        admin,
      ),
    ).resolves.toMatchObject({ visibility: LESSON_VISIBILITY.PUBLIC })
  })

  it('enforces lesson ownership on PATCH, PUT visibility and DELETE like the backend', async () => {
    const mock = new MockHttpClient({ latencyMs: 0 })
    const admin = await signInMock(mock, MOCK_ADMIN_CREDENTIALS)
    const maya = await signInMock(mock, {
      email: 'maya@example.com',
      password: 'password123',
    })

    // No token: 401 on every mutation.
    await expect(
      mock.patch('/lessons/my-standup-notes', { title: 'Hijacked' }),
    ).rejects.toMatchObject({ status: 401, code: 'INVALID_TOKEN' })
    await expect(
      mock.delete('/lessons/my-standup-notes'),
    ).rejects.toMatchObject({ status: 401, code: 'INVALID_TOKEN' })

    // Another learner: 403 everywhere.
    await expect(
      mock.patch('/lessons/my-standup-notes', { title: 'Hijacked' }, maya),
    ).rejects.toMatchObject({ status: 403, code: 'FORBIDDEN' })
    await expect(
      mock.put(
        '/lessons/my-standup-notes/visibility',
        { visibility: LESSON_VISIBILITY.PENDING_REVIEW },
        maya,
      ),
    ).rejects.toMatchObject({ status: 403, code: 'FORBIDDEN' })
    await expect(
      mock.delete('/lessons/my-standup-notes', maya),
    ).rejects.toMatchObject({ status: 403, code: 'FORBIDDEN' })

    // Admin: PATCH stays owner-only, visibility and delete are allowed.
    await expect(
      mock.patch('/lessons/my-standup-notes', { title: 'Renamed' }, admin),
    ).rejects.toMatchObject({ status: 403, code: 'FORBIDDEN' })
    await expect(
      mock.put(
        '/lessons/my-standup-notes/visibility',
        { visibility: LESSON_VISIBILITY.PENDING_REVIEW },
        admin,
      ),
    ).resolves.toMatchObject({ visibility: LESSON_VISIBILITY.PENDING_REVIEW })
    await expect(
      mock.delete('/lessons/my-standup-notes', admin),
    ).resolves.toBeUndefined()
  })

  it('scopes MockHttpClient GET /lessons to the caller and paginates it like the backend', async () => {
    const mock = new MockHttpClient({ latencyMs: 0 })
    await expect(mock.get('/lessons')).rejects.toMatchObject({
      status: 401,
      code: 'INVALID_TOKEN',
    })
    await expect(mock.get('/lessons/public')).rejects.toMatchObject({
      status: 401,
      code: 'INVALID_TOKEN',
    })

    const auth = await signInMock(mock, MOCK_DEMO_CREDENTIALS)
    const page1 = await mock.get<{
      items: Array<{ owner_id: string }>
      total: number
      limit: number
      offset: number
    }>('/lessons', { ...auth, query: { limit: 2, offset: 1 } })

    expect(page1.limit).toBe(2)
    expect(page1.offset).toBe(1)
    expect(page1.total).toBe(3)
    expect(page1.items).toHaveLength(2)
    expect(page1.items.every((item) => item.owner_id === 'mock-user-demo')).toBe(
      true,
    )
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
    const auth = await signInMock(mock, MOCK_DEMO_CREDENTIALS)

    const okResponse = await mock.post<Record<string, unknown>>('/lessons', {
      title: 'Healthy Lesson',
      source_type: MEDIA_SOURCE_KINDS.YOUTUBE,
      media_path: 'https://youtu.be/healthy',
    })
    expect(okResponse.status).toBe(LESSON_STATUS.READY)
    // Backend 201 LessonDetail carries no job; jobs come from POST /lessons/{id}/jobs
    expect(okResponse).not.toHaveProperty('job_id')
    const okJob = await mock.post<Record<string, unknown>>(
      `/lessons/${String(okResponse.id)}/jobs`,
    )
    expect(okJob).toMatchObject({
      lesson_id: okResponse.id,
      status: 'PENDING',
      version: 1,
    })
    expect(String(okJob.job_id)).not.toContain('fail')

    const failedResponse = await mock.post<Record<string, unknown>>('/lessons', {
      title: 'Simulated Failure Lesson',
      source_type: MEDIA_SOURCE_KINDS.YOUTUBE,
      media_path: 'https://youtu.be/fail',
      simulate_failure: true,
    })
    expect(failedResponse.status).toBe(LESSON_STATUS.FAILED)
    const failedJob = await mock.post<Record<string, unknown>>(
      `/lessons/${String(failedResponse.id)}/jobs`,
    )
    expect(String(failedJob.job_id)).toContain('fail')
    await expect(mock.post('/lessons/missing-lesson/jobs')).rejects.toMatchObject({
      status: 404,
    })

    const listed = await mock.get<{
      items: Array<{ id: string; status: string }>
    }>('/lessons', auth)
    const failedInLibrary = listed.items.find(
      (item) => item.id === failedResponse.id,
    )
    expect(failedInLibrary?.status).toBe(LESSON_STATUS.FAILED)

    // Detail for failed mock lesson exposes empty sentences, sentence_count: 0, and non-null error_message
    const failedDetail = await mock.get<{
      sentences: unknown[]
      sentence_count: number
      error_message: string | null
    }>(`/lessons/${String(failedResponse.id)}`)
    expect(failedDetail.sentences).toEqual([])
    expect(failedDetail.sentence_count).toBe(0)
    expect(failedDetail.error_message).toBeTruthy()
  })

  it('serves paginated public lessons on GET /lessons/public and guards blank titles on POST /lessons', async () => {
    const mock = new MockHttpClient({ latencyMs: 0 })
    const auth = await signInMock(mock, MOCK_DEMO_CREDENTIALS)

    const publicPage = await mock.get<{
      items: Array<{ visibility: string }>
      total: number
      limit: number
      offset: number
    }>('/lessons/public', { ...auth, query: { limit: 5, offset: 0 } })

    expect(publicPage.total).toBeGreaterThan(0)
    expect(publicPage.items.length).toBeGreaterThan(0)
    expect(
      publicPage.items.every(
        (item) => item.visibility === LESSON_VISIBILITY.PUBLIC,
      ),
    ).toBe(true)

    const blankTitleLesson = await mock.post<Record<string, unknown>>(
      '/lessons',
      {
        title: '   ',
        source_type: MEDIA_SOURCE_KINDS.YOUTUBE,
      },
    )
    expect(blankTitleLesson.title).toBe('Untitled Dictation Lesson')
  })

  it('fetches protected lesson audio as a Blob through apiClient without emitting error toasts', async () => {
    const mockBlob = new Blob([new Uint8Array([1, 2, 3])], {
      type: 'audio/wav',
    })
    const getSpy = vi.spyOn(apiClient, 'get').mockResolvedValueOnce(mockBlob)
    const controller = new AbortController()

    try {
      const blob = await lessonService.fetchLessonAudioBlob('lesson/1', {
        signal: controller.signal,
      })

      expect(getSpy).toHaveBeenCalledWith('/lessons/lesson%2F1/media', {
        responseType: 'blob',
        silentError: true,
        signal: controller.signal,
      })
      expect(blob).toBe(mockBlob)
    } finally {
      getSpy.mockRestore()
    }
  })
})

describe('lessonService CRUD & visibility mutations', () => {
  beforeEach(async () => {
    useAppConfigStore.getState().resetConfig()
    useAuthStore.getState().clearSession()
    useToastStore.getState().clearToasts()
    resetMockHttpClient()
    apiClient.invalidateCache()
    await authService.login(
      MOCK_DEMO_CREDENTIALS.email,
      MOCK_DEMO_CREDENTIALS.password,
    )
  })

  afterEach(() => {
    vi.restoreAllMocks()
    resetMockHttpClient()
    apiClient.invalidateCache()
  })

  it('updateLesson calls PATCH /lessons/{id} with { title, level, tags } and invalidates /lessons', async () => {
    const patchSpy = vi.spyOn(apiClient, 'patch')
    const invalidateSpy = vi.spyOn(apiClient, 'invalidateCache')
    const controller = new AbortController()

    const before = await lessonService.listLessons()
    expect(before.some((item) => item.id === 'my-standup-notes')).toBe(true)

    const updated = await lessonService.updateLesson(
      'my-standup-notes',
      {
        title: 'Daily Standup Phrases',
        level: LESSON_LEVELS.B2,
        tags: ['workplace', 'agile'],
      },
      { signal: controller.signal },
    )

    expect(patchSpy).toHaveBeenCalledWith(
      '/lessons/my-standup-notes',
      {
        title: 'Daily Standup Phrases',
        level: LESSON_LEVELS.B2,
        tags: ['workplace', 'agile'],
      },
      expect.objectContaining({
        signal: controller.signal,
      }),
    )
    expect(invalidateSpy).toHaveBeenCalledWith('/lessons')
    expect(updated.title).toBe('Daily Standup Phrases')
    expect(updated.level).toBe(LESSON_LEVELS.B2)
    expect(updated.tags).toEqual(['workplace', 'agile'])

    const refreshed = await lessonService.listLessons()
    const reloaded = refreshed.find((item) => item.id === 'my-standup-notes')
    expect(reloaded?.title).toBe('Daily Standup Phrases')
    expect(reloaded?.level).toBe(LESSON_LEVELS.B2)
    expect(reloaded?.tags).toEqual(['workplace', 'agile'])
  })

  it('setLessonVisibility calls PUT /lessons/{id}/visibility and rejects non-ready lessons with 400 INVALID_LESSON in Mock Mode', async () => {
    const putSpy = vi.spyOn(apiClient, 'put')
    const invalidateSpy = vi.spyOn(apiClient, 'invalidateCache')

    const updated = await lessonService.setLessonVisibility(
      'my-standup-notes',
      LESSON_VISIBILITY.PENDING_REVIEW,
    )

    expect(putSpy).toHaveBeenCalledWith(
      '/lessons/my-standup-notes/visibility',
      { visibility: LESSON_VISIBILITY.PENDING_REVIEW },
      expect.any(Object),
    )
    expect(invalidateSpy).toHaveBeenCalledWith('/lessons')
    expect(invalidateSpy).toHaveBeenCalledWith('/admin')
    expect(updated.visibility).toBe(LESSON_VISIBILITY.PENDING_REVIEW)

    const failedLesson = await apiClient.post<{ id: string }>('/lessons', {
      title: 'Broken Audio Clip',
      source_type: MEDIA_SOURCE_KINDS.YOUTUBE,
      simulate_failure: true,
    })

    await expect(
      lessonService.setLessonVisibility(
        failedLesson.id,
        LESSON_VISIBILITY.PENDING_REVIEW,
      ),
    ).rejects.toMatchObject({
      status: 400,
      code: 'INVALID_LESSON',
    })
  })

  it('listLibraryLessons walks every page instead of stopping at the first 100 rows', async () => {
    const makeDto = (index: number) => ({
      id: `public-${index}`,
      owner_id: 'someone-else',
      title: `Public ${index}`,
      source_type: 'youtube',
      language: 'en',
      level: null,
      visibility: 'public',
      status: 'ready',
      tags: [],
      duration_seconds: 60,
      sentence_count: 3,
      created_at: '2026-11-29T10:00:00Z',
      updated_at: '2026-11-29T10:00:00Z',
    })
    const getSpy = vi
      .spyOn(apiClient, 'get')
      .mockImplementation(async (path, config) => {
        const query = (config?.query ?? {}) as { limit: number; offset: number }
        if (path === '/lessons') {
          return { items: [], total: 0, limit: query.limit, offset: 0 }
        }
        const total = 150
        const items = Array.from(
          { length: Math.max(0, Math.min(query.limit, total - query.offset)) },
          (_, i) => makeDto(query.offset + i),
        )
        return { items, total, limit: query.limit, offset: query.offset }
      })

    const { lessons, truncated } = await lessonService.listLibraryLessons()

    expect(lessons).toHaveLength(150)
    expect(truncated).toBe(false)
    const publicOffsets = getSpy.mock.calls
      .filter(([path]) => path === '/lessons/public')
      .map(([, config]) => (config?.query as { offset: number }).offset)
    expect(publicOffsets).toEqual([0, 100])
  })

  it('bounds listLibraryLessons at maxPages and reports truncated: true when more rows remain', async () => {
    const makeDto = (id: string) => ({
      id,
      owner_id: 'other',
      title: `Public ${id}`,
      source_type: MEDIA_SOURCE_KINDS.YOUTUBE,
      language: 'en',
      level: LESSON_LEVELS.B1,
      visibility: LESSON_VISIBILITY.PUBLIC,
      status: LESSON_STATUS.READY,
      tags: [],
      duration_seconds: 60,
      sentence_count: 5,
      created_at: '2026-12-01T00:00:00Z',
      updated_at: '2026-12-01T00:00:00Z',
    })
    const getSpy = vi.spyOn(apiClient, 'get').mockImplementation(async (path, config) => {
      const offset = Number(config?.query?.offset ?? 0)
      if (path === '/lessons') {
        return { items: [], total: 0, limit: 100, offset: 0 }
      }
      return {
        items: Array.from({ length: 100 }, (_, i) => makeDto(`pub-${offset + i}`)),
        total: 350,
        limit: 100,
        offset,
      }
    })

    const result = await lessonService.listLibraryLessons({ maxPages: 2 })

    expect(result.lessons).toHaveLength(200)
    expect(result.truncated).toBe(true)
    expect(result.truncatedOwn).toBe(false)
    expect(result.truncatedPublic).toBe(true)
    const publicCalls = getSpy.mock.calls.filter(([path]) => path === '/lessons/public')
    expect(publicCalls).toHaveLength(2)
  })

  it('skips /lessons/public entirely when includePublic is false', async () => {
    const getSpy = vi.spyOn(apiClient, 'get')
    const { lessons, truncated } = await lessonService.listLibraryLessons({
      includePublic: false,
    })

    expect(truncated).toBe(false)
    expect(lessons.length).toBeGreaterThan(0)
    expect(lessons.every((lesson) => lesson.ownerId === 'mock-user-demo')).toBe(
      true,
    )
    expect(getSpy.mock.calls.some(([path]) => path === '/lessons/public')).toBe(
      false,
    )
  })

  it('forwards trimmed q search query (capped at 200 chars) to both endpoints and MockHttpClient filters by it', async () => {
    const getSpy = vi.spyOn(apiClient, 'get')
    const { lessons } = await lessonService.listLibraryLessons({
      q: '  coffee  ',
    })

    expect(getSpy).toHaveBeenCalledWith(
      '/lessons',
      expect.objectContaining({ query: { limit: 100, offset: 0, q: 'coffee' } }),
    )
    expect(getSpy).toHaveBeenCalledWith(
      '/lessons/public',
      expect.objectContaining({ query: { limit: 100, offset: 0, q: 'coffee' } }),
    )
    expect(lessons.some((lesson) => lesson.id === 'daily-coffee-talk')).toBe(true)
    expect(lessons.every((lesson) => lesson.id !== 'my-standup-notes')).toBe(true)

    getSpy.mockClear()
    const longQuery = 'a'.repeat(250)
    await lessonService.listLibraryLessons({ q: longQuery, includePublic: false })
    expect(getSpy).toHaveBeenCalledWith(
      '/lessons',
      expect.objectContaining({
        query: { limit: 100, offset: 0, q: 'a'.repeat(200) },
      }),
    )

    // Backend parity: `q` is title-only, while `tags` filters by exact tag match.
    getSpy.mockClear()
    const { lessons: tagMatched } = await lessonService.listLibraryLessons({
      tags: ['#workplace'],
      includePublic: false,
    })
    expect(getSpy).toHaveBeenCalledWith(
      '/lessons',
      expect.objectContaining({
        query: { limit: 100, offset: 0, tags: 'workplace' },
      }),
    )
    expect(tagMatched.some((lesson) => lesson.id === 'my-standup-notes')).toBe(
      true,
    )
  })

  it('listLibraryLessons merges own and public lessons without duplicates', async () => {
    const getSpy = vi.spyOn(apiClient, 'get')
    const { lessons, truncated } = await lessonService.listLibraryLessons()

    expect(truncated).toBe(false)
    expect(getSpy).toHaveBeenCalledWith(
      '/lessons',
      expect.objectContaining({ query: { limit: 100, offset: 0 } }),
    )
    expect(getSpy).toHaveBeenCalledWith(
      '/lessons/public',
      expect.objectContaining({ query: { limit: 100, offset: 0 } }),
    )
    const ids = lessons.map((lesson) => lesson.id)
    expect(new Set(ids).size).toBe(ids.length)
    expect(ids).toContain('my-standup-notes')
    expect(ids).toContain('daily-coffee-talk')

    // A lesson the learner owns AND published appears once, with own data.
    await lessonService.setLessonVisibility(
      'my-standup-notes',
      LESSON_VISIBILITY.PENDING_REVIEW,
    )
    const { lessons: refreshed } = await lessonService.listLibraryLessons({
      forceRefresh: true,
    })
    expect(
      refreshed.filter((lesson) => lesson.id === 'my-standup-notes'),
    ).toHaveLength(1)
  })

  it('keeps practice totals after deleting a lesson but detaches it from lesson_id stats (ON DELETE SET NULL)', async () => {
    await authService.login(
      MOCK_ADMIN_CREDENTIALS.email,
      MOCK_ADMIN_CREDENTIALS.password,
    )
    const overviewBefore = await statsService.getMe({ forceRefresh: true })
    const lessonHistoryBefore = await statsService.getHistory({
      lessonId: 'daily-coffee-talk',
    })
    expect(lessonHistoryBefore.length).toBeGreaterThan(0)

    await lessonService.deleteLesson('daily-coffee-talk')

    expect(await statsService.getMe()).toEqual(overviewBefore)
    expect(
      await statsService.getHistory({ lessonId: 'daily-coffee-talk' }),
    ).toEqual([])
  })

  it('deleteLesson calls DELETE /lessons/{id} and removes the lesson from listLessons()', async () => {
    const deleteSpy = vi.spyOn(apiClient, 'delete')
    const invalidateSpy = vi.spyOn(apiClient, 'invalidateCache')

    const before = await lessonService.listLessons()
    expect(before.some((item) => item.id === 'my-standup-notes')).toBe(true)

    await lessonService.deleteLesson('my-standup-notes')

    expect(deleteSpy).toHaveBeenCalledWith(
      '/lessons/my-standup-notes',
      expect.any(Object),
    )
    expect(invalidateSpy).toHaveBeenCalledWith('/lessons')
    expect(invalidateSpy).toHaveBeenCalledWith('/admin')
    expect(invalidateSpy).toHaveBeenCalledWith('/stats')

    const after = await lessonService.listLessons()
    expect(after.some((item) => item.id === 'my-standup-notes')).toBe(false)
  })
})
