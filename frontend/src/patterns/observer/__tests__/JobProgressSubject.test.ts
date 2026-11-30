import { describe, expect, it, vi } from 'vitest'
import { API_MODES, type ApiMode } from '@/config/env'
import { JOB_STATUS, type JobProgressEvent } from '@/types/job.types'
import {
  WILDCARD_JOB_ID,
  type DisconnectFn,
  type IJobObserver,
  type IJobStreamTransport,
  type JobStreamCallbacks,
} from '../IJobObserver'
import { JobProgressSubject } from '../JobProgressSubject'

interface ActiveConnection {
  jobId: string
  callbacks: JobStreamCallbacks
  disconnect: ReturnType<typeof vi.fn<DisconnectFn>>
}

class FakeJobTransport implements IJobStreamTransport {
  public readonly connections: ActiveConnection[] = []

  public connect(jobId: string, callbacks: JobStreamCallbacks): DisconnectFn {
    const disconnect = vi.fn<DisconnectFn>()
    this.connections.push({ jobId, callbacks, disconnect })
    return disconnect
  }

  public latestFor(jobId: string): ActiveConnection {
    const found = [...this.connections]
      .reverse()
      .find((conn) => conn.jobId === jobId)
    if (!found) {
      throw new Error(`No active connection found for jobId="${jobId}"`)
    }
    return found
  }
}

function makeEvent(
  overrides: Partial<JobProgressEvent> & { jobId: string },
): JobProgressEvent {
  return {
    status: JOB_STATUS.DOWNLOADING,
    progress: 30,
    message: 'Downloading...',
    lessonId: null,
    error: null,
    updatedAt: '2026-11-30T10:00:00.000Z',
    ...overrides,
  }
}

describe('JobProgressSubject (Design Pattern #13 — Observer Pattern)', () => {
  it('notifies multiple observers subscribed to the same jobId on progress and completion', () => {
    const mockTransport = new FakeJobTransport()
    const realTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport,
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    const observerA: IJobObserver = {
      onProgress: vi.fn(),
      onCompleted: vi.fn(),
      onError: vi.fn(),
    }
    const observerB: IJobObserver = {
      onProgress: vi.fn(),
      onCompleted: vi.fn(),
    }

    subject.subscribe('job-1', observerA)
    subject.subscribe('job-1', observerB)
    subject.startTracking('job-1', { title: 'Daily News #1' })

    const conn = mockTransport.latestFor('job-1')

    // Initial PENDING event was seeded by startTracking
    expect(observerA.onProgress).toHaveBeenCalledWith(
      expect.objectContaining({
        jobId: 'job-1',
        title: 'Daily News #1',
        status: JOB_STATUS.PENDING,
        progress: 0,
      }),
    )

    conn.callbacks.onEvent(
      makeEvent({
        jobId: 'job-1',
        status: JOB_STATUS.TRANSCRIBING,
        progress: 65,
      }),
    )
    conn.callbacks.onEvent(
      makeEvent({
        jobId: 'job-1',
        status: JOB_STATUS.DONE,
        progress: 100,
        lessonId: 'lesson-01',
      }),
    )

    expect(observerA.onProgress).toHaveBeenCalledTimes(3)
    expect(observerB.onProgress).toHaveBeenCalledTimes(3)
    expect(observerA.onCompleted).toHaveBeenCalledWith(
      expect.objectContaining({
        jobId: 'job-1',
        title: 'Daily News #1',
        status: JOB_STATUS.DONE,
        lessonId: 'lesson-01',
      }),
    )
    expect(observerB.onCompleted).toHaveBeenCalledTimes(1)
    expect(observerA.onError).not.toHaveBeenCalled()
    expect(conn.disconnect).toHaveBeenCalledTimes(1)
  })

  it('notifies wildcard (*) observers for every tracked job', () => {
    const mockTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    const globalObserver: IJobObserver = {
      onProgress: vi.fn(),
      onCompleted: vi.fn(),
    }

    subject.subscribe(WILDCARD_JOB_ID, globalObserver)
    subject.startTracking('job-a', { title: 'Lesson A' })
    subject.startTracking('job-b', { title: 'Lesson B' })

    mockTransport.latestFor('job-a').callbacks.onEvent(
      makeEvent({ jobId: 'job-a', status: JOB_STATUS.DOWNLOADING, progress: 30 }),
    )
    mockTransport.latestFor('job-b').callbacks.onEvent(
      makeEvent({ jobId: 'job-b', status: JOB_STATUS.DONE, progress: 100 }),
    )

    expect(globalObserver.onProgress).toHaveBeenCalledTimes(4)
    expect(globalObserver.onCompleted).toHaveBeenCalledWith(
      expect.objectContaining({ jobId: 'job-b', title: 'Lesson B' }),
    )
  })

  it('stops notifying an observer after unsubscribe is called', () => {
    const mockTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    const observer: IJobObserver = { onProgress: vi.fn() }
    const unsubscribe = subject.subscribe('job-unsub', observer)
    subject.startTracking('job-unsub')

    expect(observer.onProgress).toHaveBeenCalledTimes(1)

    unsubscribe()

    mockTransport.latestFor('job-unsub').callbacks.onEvent(
      makeEvent({
        jobId: 'job-unsub',
        status: JOB_STATUS.DOWNLOADING,
        progress: 40,
      }),
    )

    expect(observer.onProgress).toHaveBeenCalledTimes(1)
  })

  it('isolates throwing observers and safely handles self-unsubscription during notify', () => {
    const mockTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    let unsubSelf: (() => void) | null = null
    const selfRemovingObserver: IJobObserver = {
      onProgress: vi.fn(() => {
        unsubSelf?.()
      }),
    }
    const throwingObserver: IJobObserver = {
      onProgress: vi.fn(() => {
        throw new Error('Observer render crash')
      }),
    }
    const healthyObserver: IJobObserver = {
      onProgress: vi.fn(),
    }

    unsubSelf = subject.subscribe('job-safe', selfRemovingObserver)
    subject.subscribe('job-safe', throwingObserver)
    subject.subscribe('job-safe', healthyObserver)

    subject.startTracking('job-safe')
    mockTransport.latestFor('job-safe').callbacks.onEvent(
      makeEvent({ jobId: 'job-safe', status: JOB_STATUS.DOWNLOADING, progress: 25 }),
    )

    // selfRemovingObserver ran on initial PENDING, unsubscribed itself, so did not run again
    expect(selfRemovingObserver.onProgress).toHaveBeenCalledTimes(1)
    // healthyObserver received both events despite throwingObserver throwing
    expect(healthyObserver.onProgress).toHaveBeenCalledTimes(2)
  })

  it('does not open duplicate streams when startTracking is called twice for an active job', () => {
    const mockTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    subject.startTracking('job-dup', { title: 'Podcast Episode' })
    subject.startTracking('job-dup', { title: 'Podcast Episode' })

    expect(mockTransport.connections).toHaveLength(1)
  })

  it('preserves job title across transport events that omit title and exposes snapshots', () => {
    const mockTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    subject.startTracking('job-title', { title: 'TED Talk: Architecture' })
    mockTransport.latestFor('job-title').callbacks.onEvent(
      makeEvent({
        jobId: 'job-title',
        title: undefined,
        status: JOB_STATUS.SEGMENTING,
        progress: 90,
      }),
    )

    const snapshot = subject.getSnapshot('job-title')
    expect(snapshot?.title).toBe('TED Talk: Architecture')
    expect(snapshot?.progress).toBe(90)
    expect(subject.getAllSnapshots()).toHaveLength(1)
  })

  it('notifies onError and disconnects stream on FAILED event or transport stream error', () => {
    const mockTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    const observer: IJobObserver = {
      onProgress: vi.fn(),
      onError: vi.fn(),
    }

    subject.subscribe('job-err', observer)
    subject.startTracking('job-err', { title: 'Broken Link' })

    const conn = mockTransport.latestFor('job-err')
    conn.callbacks.onStreamError('SSE disconnected unexpectedly')

    expect(observer.onError).toHaveBeenCalledWith(
      'job-err',
      'SSE disconnected unexpectedly',
      expect.objectContaining({
        jobId: 'job-err',
        title: 'Broken Link',
        status: JOB_STATUS.FAILED,
        error: 'SSE disconnected unexpectedly',
      }),
    )
    expect(conn.disconnect).toHaveBeenCalledTimes(1)
    expect(subject.getSnapshot('job-err')?.status).toBe(JOB_STATUS.FAILED)
  })

  it('emits CANCELLED status, calls onError, and closes active stream on cancelJob', () => {
    const mockTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    const observer: IJobObserver = {
      onProgress: vi.fn(),
      onError: vi.fn(),
    }

    subject.subscribe('job-cancel', observer)
    subject.startTracking('job-cancel', { title: 'Long Video' })

    const conn = mockTransport.latestFor('job-cancel')
    subject.cancelJob('job-cancel')

    expect(conn.disconnect).toHaveBeenCalledTimes(1)
    expect(subject.getSnapshot('job-cancel')?.status).toBe(JOB_STATUS.CANCELLED)
    expect(observer.onProgress).toHaveBeenLastCalledWith(
      expect.objectContaining({
        jobId: 'job-cancel',
        status: JOB_STATUS.CANCELLED,
      }),
    )
    expect(observer.onError).toHaveBeenCalledWith(
      'job-cancel',
      expect.stringMatching(/cancel/i),
      expect.objectContaining({ status: JOB_STATUS.CANCELLED }),
    )
  })

  it('selects realTransport vs mockTransport based on getApiMode', () => {
    const realTransport = new FakeJobTransport()
    const mockTransport = new FakeJobTransport()
    let mode: ApiMode = API_MODES.REAL

    const subject = new JobProgressSubject({
      realTransport,
      mockTransport,
      getApiMode: () => mode,
    })

    subject.startTracking('job-real')
    expect(realTransport.connections).toHaveLength(1)
    expect(mockTransport.connections).toHaveLength(0)

    mode = API_MODES.MOCK
    subject.startTracking('job-mock')
    expect(realTransport.connections).toHaveLength(1)
    expect(mockTransport.connections).toHaveLength(1)
  })
})
