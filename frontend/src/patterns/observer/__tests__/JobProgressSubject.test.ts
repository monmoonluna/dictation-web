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
    lessonId: 'lesson-uuid-1',
    status: JOB_STATUS.DOWNLOADING,
    progress: 30,
    message: 'Downloading...',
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

  it('disconnects immediately when transport emits terminal event synchronously during connect', () => {
    const disconnectSpy = vi.fn<DisconnectFn>()
    const syncTerminalTransport: IJobStreamTransport = {
      connect: (jobId, callbacks) => {
        callbacks.onEvent(
          makeEvent({
            jobId,
            status: JOB_STATUS.DONE,
            progress: 100,
            lessonId: 'lesson-sync',
          }),
        )
        return disconnectSpy
      },
    }

    const subject = new JobProgressSubject({
      realTransport: syncTerminalTransport,
      mockTransport: syncTerminalTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    subject.startTracking('job-sync', { title: 'Sync Done' })

    expect(disconnectSpy).toHaveBeenCalledTimes(1)
    expect(subject.getSnapshot('job-sync')?.status).toBe(JOB_STATUS.DONE)
  })

  it('preserves latest non-zero progress when onStreamError fires mid-job', () => {
    const mockTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    subject.startTracking('job-mid-err', { title: 'Midway Failure' })
    const conn = mockTransport.latestFor('job-mid-err')
    conn.callbacks.onEvent(
      makeEvent({
        jobId: 'job-mid-err',
        status: JOB_STATUS.TRANSCRIBING,
        progress: 65,
      }),
    )

    conn.callbacks.onStreamError('Network drop')

    expect(subject.getSnapshot('job-mid-err')).toEqual(
      expect.objectContaining({
        status: JOB_STATUS.FAILED,
        progress: 65,
        error: 'Network drop',
      }),
    )
  })

  it('deletes active stream entry before invoking disconnect even if disconnect throws', () => {
    let connectCount = 0
    const throwingDisconnectTransport: IJobStreamTransport = {
      connect: () => {
        connectCount += 1
        return () => {
          throw new Error('disconnect boom')
        }
      },
    }

    const subject = new JobProgressSubject({
      realTransport: throwingDisconnectTransport,
      mockTransport: throwingDisconnectTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    subject.startTracking('job-throw-stop')
    expect(() => subject.stopTracking('job-throw-stop')).toThrow('disconnect boom')

    // Since activeStreams entry was deleted before disconnect(), re-tracking opens a fresh stream
    subject.startTracking('job-throw-stop')
    expect(connectCount).toBe(2)
  })

  it('ignores cancelJob once a job has already reached DONE', () => {
    const mockTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    const observer: IJobObserver = {
      onProgress: vi.fn(),
      onCompleted: vi.fn(),
      onError: vi.fn(),
    }

    subject.subscribe('job-already-done', observer)
    subject.startTracking('job-already-done', { title: 'Finished Lesson' })
    mockTransport.latestFor('job-already-done').callbacks.onEvent(
      makeEvent({
        jobId: 'job-already-done',
        status: JOB_STATUS.DONE,
        progress: 100,
        lessonId: 'lesson-done',
      }),
    )

    subject.cancelJob('job-already-done')

    expect(subject.getSnapshot('job-already-done')?.status).toBe(JOB_STATUS.DONE)
    expect(subject.getSnapshot('job-already-done')?.lessonId).toBe('lesson-done')
    expect(observer.onError).not.toHaveBeenCalled()
  })

  it('ignores cancelJob for an unknown jobId without creating a ghost snapshot or notifying observers', () => {
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport: new FakeJobTransport(),
      getApiMode: () => API_MODES.MOCK,
    })

    const globalObserver: IJobObserver = {
      onProgress: vi.fn(),
      onError: vi.fn(),
    }

    subject.subscribe(WILDCARD_JOB_ID, globalObserver)
    subject.cancelJob('never-tracked-job')

    expect(subject.getSnapshot('never-tracked-job')).toBeUndefined()
    expect(globalObserver.onProgress).not.toHaveBeenCalled()
    expect(globalObserver.onError).not.toHaveBeenCalled()
  })

  it('evictJob disconnects stream, removes snapshot, and notifies per-job observers via onEvicted without re-firing onProgress', () => {
    const mockTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    const perJobObserver: IJobObserver = {
      onProgress: vi.fn(),
      onEvicted: vi.fn(),
    }
    subject.subscribe('job-evict', perJobObserver)
    subject.startTracking('job-evict', { title: 'Evict Me', lessonId: 'l-1' })

    const conn = mockTransport.latestFor('job-evict')
    expect(subject.getSnapshot('job-evict')).toBeDefined()

    subject.evictJob('job-evict')

    expect(conn.disconnect).toHaveBeenCalledTimes(1)
    expect(subject.getSnapshot('job-evict')).toBeUndefined()
    expect(perJobObserver.onProgress).toHaveBeenCalledTimes(1)
    expect(perJobObserver.onEvicted).toHaveBeenCalledWith('job-evict')
  })

  it('does not leak stream if an observer synchronously evicts the job during startTracking', () => {
    const disconnectSpy = vi.fn<DisconnectFn>()
    const connectSpy = vi.fn<IJobStreamTransport['connect']>(() => disconnectSpy)
    const subject = new JobProgressSubject({
      realTransport: { connect: connectSpy },
      mockTransport: { connect: connectSpy },
      getApiMode: () => API_MODES.MOCK,
    })

    subject.subscribe('job-reentrant', {
      onProgress: () => {
        subject.evictJob('job-reentrant')
      },
    })

    subject.startTracking('job-reentrant', { title: 'Reentrant', lessonId: 'l-r' })

    expect(connectSpy).not.toHaveBeenCalled()
    expect(subject.getSnapshot('job-reentrant')).toBeUndefined()
  })

  it('reset disconnects all active streams and clears all snapshots', () => {
    const mockTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    subject.startTracking('job-r1', { title: 'One', lessonId: 'l-1' })
    subject.startTracking('job-r2', { title: 'Two', lessonId: 'l-2' })

    const conn1 = mockTransport.latestFor('job-r1')
    const conn2 = mockTransport.latestFor('job-r2')

    subject.reset()

    expect(conn1.disconnect).toHaveBeenCalledTimes(1)
    expect(conn2.disconnect).toHaveBeenCalledTimes(1)
    expect(subject.getAllSnapshots()).toHaveLength(0)
  })

  it('ignores stale/late transport events after cancelJob, DONE, or reset', () => {
    const mockTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    const observer: IJobObserver = {
      onProgress: vi.fn(),
      onCompleted: vi.fn(),
      onError: vi.fn(),
    }
    subject.subscribe('job-stale', observer)
    subject.startTracking('job-stale', { title: 'Stale Guard', lessonId: 'l-s' })
    const conn = mockTransport.latestFor('job-stale')

    // Cancel the job
    subject.cancelJob('job-stale')
    const progressCallsAfterCancel = vi.mocked(observer.onProgress).mock.calls.length

    // Late transport event arrives after cancel -> must be ignored
    conn.callbacks.onEvent(
      makeEvent({
        jobId: 'job-stale',
        status: JOB_STATUS.DOWNLOADING,
        progress: 40,
      }),
    )
    conn.callbacks.onStreamError('Late network error')

    expect(subject.getSnapshot('job-stale')?.status).toBe(JOB_STATUS.CANCELLED)
    expect(observer.onProgress).toHaveBeenCalledTimes(progressCallsAfterCancel)
    expect(observer.onError).toHaveBeenCalledTimes(1)

    // After reset, late callback from old stream must not resurrect snapshot
    subject.reset()
    conn.callbacks.onEvent(
      makeEvent({
        jobId: 'job-stale',
        status: JOB_STATUS.DONE,
        progress: 100,
      }),
    )
    expect(subject.getSnapshot('job-stale')).toBeUndefined()
  })

  it('ignores duplicate DONE events and no-ops startTracking on an already-DONE job', () => {
    const mockTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    const observer: IJobObserver = {
      onProgress: vi.fn(),
      onCompleted: vi.fn(),
    }
    subject.subscribe('job-done-once', observer)
    subject.startTracking('job-done-once', { title: 'Done Once', lessonId: 'l-d' })
    const conn = mockTransport.latestFor('job-done-once')

    conn.callbacks.onEvent(
      makeEvent({
        jobId: 'job-done-once',
        status: JOB_STATUS.DONE,
        progress: 100,
        lessonId: 'l-d',
      }),
    )
    conn.callbacks.onEvent(
      makeEvent({
        jobId: 'job-done-once',
        status: JOB_STATUS.DONE,
        progress: 100,
        lessonId: 'l-d',
      }),
    )

    expect(observer.onCompleted).toHaveBeenCalledTimes(1)

    // Re-tracking an already DONE job must be a no-op
    subject.startTracking('job-done-once', { title: 'Done Once', lessonId: 'l-d' })
    expect(mockTransport.connections).toHaveLength(1)
    expect(subject.getSnapshot('job-done-once')?.status).toBe(JOB_STATUS.DONE)
  })

  it('emits FAILED instead of leaving a zombie PENDING snapshot when transport.connect throws synchronously', () => {
    const throwingTransport: IJobStreamTransport = {
      connect: () => {
        throw new Error('Transport initialization failed')
      },
    }
    const subject = new JobProgressSubject({
      realTransport: throwingTransport,
      mockTransport: throwingTransport,
      getApiMode: () => API_MODES.MOCK,
    })

    const observer: IJobObserver = {
      onProgress: vi.fn(),
      onError: vi.fn(),
    }
    subject.subscribe('job-sync-throw', observer)
    subject.startTracking('job-sync-throw', { title: 'Broken Transport' })

    expect(subject.getSnapshot('job-sync-throw')?.status).toBe(JOB_STATUS.FAILED)
    expect(observer.onError).toHaveBeenCalledWith(
      'job-sync-throw',
      'Transport initialization failed',
      expect.objectContaining({ status: JOB_STATUS.FAILED }),
    )
  })

  it('orders events by (version, seq) and drops older or duplicate pairs (contract 4.2)', () => {
    const mockTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })
    const observer: IJobObserver = { onProgress: vi.fn() }
    subject.subscribe('job-order', observer)
    subject.startTracking('job-order')
    const conn = mockTransport.latestFor('job-order')
    conn.callbacks.onConnected?.()

    conn.callbacks.onEvent(
      makeEvent({
        jobId: 'job-order',
        status: JOB_STATUS.SEGMENTING,
        progress: 80,
        version: 8,
        seq: 50,
      }),
    )
    // Older version arrives late: dropped even though its seq is unrelated
    conn.callbacks.onEvent(
      makeEvent({
        jobId: 'job-order',
        status: JOB_STATUS.TRANSCRIBING,
        progress: 43,
        version: 7,
        seq: 42,
      }),
    )
    expect(subject.getSnapshot('job-order')).toMatchObject({
      status: JOB_STATUS.SEGMENTING,
      progress: 80,
    })

    // Same version: lower or equal seq dropped, higher seq applied
    conn.callbacks.onEvent(
      makeEvent({
        jobId: 'job-order',
        status: JOB_STATUS.SEGMENTING,
        progress: 70,
        version: 8,
        seq: 50,
      }),
    )
    conn.callbacks.onEvent(
      makeEvent({
        jobId: 'job-order',
        status: JOB_STATUS.SEGMENTING,
        progress: 90,
        message: 'Almost there',
        version: 8,
        seq: 51,
      }),
    )
    expect(subject.getSnapshot('job-order')).toMatchObject({
      progress: 90,
      message: 'Almost there',
    })
    // initial PENDING + v8/s50 + v8/s51
    expect(observer.onProgress).toHaveBeenCalledTimes(3)
  })

  it('forgets the held (version, seq) pair when the transport reconnects', () => {
    const mockTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })
    subject.startTracking('job-reconnect')
    const conn = mockTransport.latestFor('job-reconnect')

    conn.callbacks.onEvent(
      makeEvent({ jobId: 'job-reconnect', progress: 40, version: 3, seq: 90 }),
    )
    // Server lost its seq key; after reconnect the snapshot has a lower seq
    conn.callbacks.onConnected?.()
    conn.callbacks.onEvent(
      makeEvent({ jobId: 'job-reconnect', progress: 45, version: 3, seq: 2 }),
    )
    expect(subject.getSnapshot('job-reconnect')?.progress).toBe(45)
  })

  it('reports stale terminal events as dropped and keeps tracking the job', () => {
    const mockTransport = new FakeJobTransport()
    const subject = new JobProgressSubject({
      realTransport: new FakeJobTransport(),
      mockTransport,
      getApiMode: () => API_MODES.MOCK,
    })
    subject.startTracking('job-stale-fail')
    const conn = mockTransport.latestFor('job-stale-fail')

    expect(
      conn.callbacks.onEvent(
        makeEvent({
          jobId: 'job-stale-fail',
          status: JOB_STATUS.PENDING,
          version: 6,
          seq: 10,
        }),
      ),
    ).toBe(true)
    expect(
      conn.callbacks.onEvent(
        makeEvent({
          jobId: 'job-stale-fail',
          status: JOB_STATUS.FAILED,
          version: 5,
          seq: 9,
        }),
      ),
    ).toBe(false)
    expect(subject.getSnapshot('job-stale-fail')?.status).toBe(JOB_STATUS.PENDING)
    expect(conn.disconnect).not.toHaveBeenCalled()

    // A version-only event (no seq) is still ordered by version
    conn.callbacks.onEvent(
      makeEvent({ jobId: 'job-stale-fail', status: JOB_STATUS.TRANSCRIBING, version: 4 }),
    )
    expect(subject.getSnapshot('job-stale-fail')?.status).toBe(JOB_STATUS.PENDING)
  })
})
