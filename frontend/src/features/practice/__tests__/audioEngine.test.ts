import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  HtmlAudioSegmentEngine,
  SpeechClockSegmentEngine,
  type AudioElementLike,
} from '../audioEngine'

function createFakeAudioElement(): AudioElementLike & {
  listeners: Map<string, Set<() => void>>
  emit: (event: string) => void
  playSpy: ReturnType<typeof vi.fn>
  pauseSpy: ReturnType<typeof vi.fn>
} {
  const listeners = new Map<string, Set<() => void>>()
  const playSpy = vi.fn(() => Promise.resolve())
  const pauseSpy = vi.fn()

  return {
    src: '',
    currentTime: 0,
    playbackRate: 1,
    paused: true,
    listeners,
    playSpy,
    pauseSpy,
    play() {
      this.paused = false
      return playSpy()
    },
    pause() {
      this.paused = true
      pauseSpy()
    },
    addEventListener(type: string, handler: () => void) {
      const set = listeners.get(type) ?? new Set()
      set.add(handler)
      listeners.set(type, set)
    },
    removeEventListener(type: string, handler: () => void) {
      listeners.get(type)?.delete(handler)
    },
    emit(event: string) {
      for (const handler of listeners.get(event) ?? []) {
        handler()
      }
    },
  }
}

describe('Segment Audio Engines', () => {
  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('SpeechClockSegmentEngine scales progress by playbackRate, fires onEnded once, and cleans up on pause/dispose', () => {
    vi.useFakeTimers()
    const onProgress = vi.fn()
    const onEnded = vi.fn()
    const onError = vi.fn()

    const engine = new SpeechClockSegmentEngine({ enableSpeechSynthesis: false })
    engine.playSegment(
      {
        startSeconds: 0,
        endSeconds: 3.0,
        text: 'Hello world',
        playbackRate: 1.5,
      },
      { onProgress, onEnded, onError },
    )

    // 3.0s at 1.5x should finish at ~2000ms wall-clock time
    vi.advanceTimersByTime(1000)
    expect(onEnded).not.toHaveBeenCalled()
    expect(onProgress).toHaveBeenCalled()

    vi.advanceTimersByTime(1200)
    expect(onEnded).toHaveBeenCalledTimes(1)

    // Advancing further must not double-fire onEnded
    vi.advanceTimersByTime(1000)
    expect(onEnded).toHaveBeenCalledTimes(1)

    // Pause before end stops timers cleanly
    const onEnded2 = vi.fn()
    engine.playSegment(
      {
        startSeconds: 0,
        endSeconds: 2.0,
        text: 'Second clip',
        playbackRate: 1.0,
      },
      { onProgress: vi.fn(), onEnded: onEnded2, onError },
    )
    vi.advanceTimersByTime(500)
    engine.pause()
    vi.advanceTimersByTime(3000)
    expect(onEnded2).not.toHaveBeenCalled()

    engine.dispose()
  })

  it('HtmlAudioSegmentEngine seeks to startSeconds, clamps at endSeconds, fires onEnded once, and cleans up listeners', () => {
    const fakeAudio = createFakeAudioElement()
    const onProgress = vi.fn()
    const onEnded = vi.fn()
    const onError = vi.fn()

    const engine = new HtmlAudioSegmentEngine('blob:mock-audio', {
      createAudioElement: () => fakeAudio,
    })

    engine.playSegment(
      {
        startSeconds: 4.5,
        endSeconds: 9.0,
        text: 'Would you like an extra shot?',
        playbackRate: 0.75,
      },
      { onProgress, onEnded, onError },
    )

    expect(fakeAudio.currentTime).toBe(4.5)
    expect(fakeAudio.playbackRate).toBe(0.75)
    expect(fakeAudio.playSpy).toHaveBeenCalledTimes(1)

    fakeAudio.currentTime = 6.5
    fakeAudio.emit('timeupdate')
    expect(onProgress).toHaveBeenLastCalledWith(2.0, 4.5)
    expect(onEnded).not.toHaveBeenCalled()

    // Reach endSeconds -> pause and fire onEnded once
    fakeAudio.currentTime = 9.05
    fakeAudio.emit('timeupdate')
    expect(fakeAudio.pauseSpy).toHaveBeenCalledTimes(1)
    expect(onEnded).toHaveBeenCalledTimes(1)

    // Duplicate timeupdate/ended must not fire onEnded a second time
    fakeAudio.emit('timeupdate')
    fakeAudio.emit('ended')
    expect(onEnded).toHaveBeenCalledTimes(1)

    engine.dispose()
    expect(fakeAudio.listeners.get('timeupdate')?.size ?? 0).toBe(0)
  })

  it('HtmlAudioSegmentEngine ignores rejection from an interrupted previous play() promise', async () => {
    const fakeAudio = createFakeAudioElement()
    let rejectFirstPlay: ((reason?: unknown) => void) | undefined
    fakeAudio.playSpy
      .mockImplementationOnce(
        () =>
          new Promise<void>((_resolve, reject) => {
            rejectFirstPlay = reject
          }),
      )
      .mockImplementationOnce(() => Promise.resolve())

    const onError = vi.fn()
    const engine = new HtmlAudioSegmentEngine('blob:mock-audio', {
      createAudioElement: () => fakeAudio,
    })

    engine.playSegment(
      {
        startSeconds: 0,
        endSeconds: 4,
        text: 'First play',
        playbackRate: 1.0,
      },
      { onProgress: vi.fn(), onEnded: vi.fn(), onError },
    )

    // Interrupt immediately with a replay on the same engine
    engine.playSegment(
      {
        startSeconds: 0,
        endSeconds: 4,
        text: 'Replay',
        playbackRate: 1.0,
      },
      { onProgress: vi.fn(), onEnded: vi.fn(), onError },
    )

    const abortErr = new DOMException('The play() request was interrupted', 'AbortError')
    rejectFirstPlay?.(abortErr)
    await Promise.resolve()
    await Promise.resolve()

    expect(onError).not.toHaveBeenCalled()
    engine.dispose()
  })

  it('HtmlAudioSegmentEngine stops precisely at endSeconds via boundary timer even without timeupdate and resumes losslessly after pause', async () => {
    vi.useFakeTimers()
    const fakeAudio = createFakeAudioElement()
    const onProgress = vi.fn()
    const onEnded = vi.fn()
    const onError = vi.fn()

    const engine = new HtmlAudioSegmentEngine('blob:mock-audio', {
      createAudioElement: () => fakeAudio,
    })

    // 4.5s segment at 1.5x -> 3000ms wall clock after play() resolves
    engine.playSegment(
      {
        startSeconds: 0,
        endSeconds: 4.5,
        text: 'Boundary test',
        playbackRate: 1.5,
      },
      { onProgress, onEnded, onError },
    )

    await vi.advanceTimersByTimeAsync(2900)
    expect(onEnded).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(150)
    expect(onEnded).toHaveBeenCalledTimes(1)
    expect(fakeAudio.pauseSpy).toHaveBeenCalledTimes(1)
    // Ended segment cannot be resumed
    expect(engine.resume()).toBe(false)

    // Now test lossless pause -> resume without seeking back to startSeconds
    const onProgress2 = vi.fn()
    const onEnded2 = vi.fn()
    engine.playSegment(
      {
        startSeconds: 4.5,
        endSeconds: 9.0,
        text: 'Pause and resume',
        playbackRate: 1.0,
      },
      { onProgress: onProgress2, onEnded: onEnded2, onError },
    )
    await vi.advanceTimersByTimeAsync(0)

    // Advance partway, pause at 7.0s
    fakeAudio.currentTime = 7.0
    fakeAudio.emit('timeupdate')
    engine.pause()
    await vi.advanceTimersByTimeAsync(5000)
    expect(onEnded2).not.toHaveBeenCalled()

    // Resume must keep currentTime at 7.0s and finish after remaining 2.0s
    expect(engine.resume()).toBe(true)
    expect(fakeAudio.currentTime).toBe(7.0)

    await vi.advanceTimersByTimeAsync(1900)
    expect(onEnded2).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(150)
    expect(onEnded2).toHaveBeenCalledTimes(1)

    engine.dispose()
    expect(fakeAudio.listeners.get('playing')?.size ?? 0).toBe(0)
    expect(fakeAudio.listeners.get('waiting')?.size ?? 0).toBe(0)
    expect(fakeAudio.listeners.get('stalled')?.size ?? 0).toBe(0)
  })

  it('HtmlAudioSegmentEngine waits for play() to resolve and suspends the end timer while waiting', async () => {
    vi.useFakeTimers()
    const fakeAudio = createFakeAudioElement()
    let resolvePlay: (() => void) | undefined
    fakeAudio.playSpy.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          resolvePlay = resolve
        }),
    )

    const onEnded = vi.fn()
    const engine = new HtmlAudioSegmentEngine('blob:mock-audio', {
      createAudioElement: () => fakeAudio,
    })

    // Minimum-duration 0.25s clip while initial decode/play() is still pending
    engine.playSegment(
      {
        startSeconds: 0,
        endSeconds: 0.25,
        text: 'Hi',
        playbackRate: 1.0,
      },
      { onProgress: vi.fn(), onEnded, onError: vi.fn() },
    )

    // Wall-clock time passes during slow first decode -> must NOT finish prematurely
    // even if a seek timeupdate or playbackRate change arrives before play() resolves.
    fakeAudio.emit('timeupdate')
    engine.setPlaybackRate(1.25)
    await vi.advanceTimersByTimeAsync(1000)
    expect(onEnded).not.toHaveBeenCalled()

    // Once play() resolves, the boundary timer arms; if audio stalls midway,
    // timeupdate/setPlaybackRate during waiting must NOT re-arm it.
    resolvePlay?.()
    await vi.advanceTimersByTimeAsync(100)
    expect(onEnded).not.toHaveBeenCalled()

    fakeAudio.emit('waiting')
    fakeAudio.emit('timeupdate')
    engine.setPlaybackRate(1.0)
    await vi.advanceTimersByTimeAsync(1000)
    expect(onEnded).not.toHaveBeenCalled()

    // Resuming playback via 'playing' re-arms from currentTime
    fakeAudio.currentTime = 0.1
    fakeAudio.emit('playing')
    await vi.advanceTimersByTimeAsync(100)
    expect(onEnded).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(60)
    expect(onEnded).toHaveBeenCalledTimes(1)

    // Pausing at/past endSeconds causes resume() to return false so caller restarts cleanly
    const onEnded2 = vi.fn()
    engine.playSegment(
      {
        startSeconds: 1.0,
        endSeconds: 2.0,
        text: 'Boundary resume',
        playbackRate: 1.0,
      },
      { onProgress: vi.fn(), onEnded: onEnded2, onError: vi.fn() },
    )
    await vi.advanceTimersByTimeAsync(0)
    engine.pause()
    fakeAudio.currentTime = 2.0
    expect(engine.resume()).toBe(false)
    expect(onEnded2).not.toHaveBeenCalled()

    engine.dispose()
  })

  it('HtmlAudioSegmentEngine keeps playbackActive and precision end timer intact when stalled fires mid-sentence', async () => {
    vi.useFakeTimers()
    const fakeAudio = createFakeAudioElement()
    const onEnded = vi.fn()
    const engine = new HtmlAudioSegmentEngine('blob:mock-audio', {
      createAudioElement: () => fakeAudio,
    })

    expect(fakeAudio.listeners.get('stalled')?.size ?? 0).toBe(0)

    engine.playSegment(
      {
        startSeconds: 0,
        endSeconds: 4.5,
        text: 'Stalled stream',
        playbackRate: 1.0,
      },
      { onProgress: vi.fn(), onEnded, onError: vi.fn() },
    )
    await vi.advanceTimersByTimeAsync(2000)

    // Media fetch hiccup emits 'stalled' while buffered playback continues (no 'playing' follows)
    fakeAudio.emit('stalled')
    await vi.advanceTimersByTimeAsync(2400)
    expect(onEnded).not.toHaveBeenCalled()

    // Precision boundary timer must still fire at 4.5s without waiting for timeupdate
    await vi.advanceTimersByTimeAsync(150)
    expect(onEnded).toHaveBeenCalledTimes(1)

    engine.dispose()
    expect(fakeAudio.listeners.get('waiting')?.size ?? 0).toBe(0)
  })

  it('SpeechClockSegmentEngine pauses and resumes losslessly from elapsed offset', () => {
    vi.useFakeTimers()
    const onProgress = vi.fn()
    const onEnded = vi.fn()
    const onError = vi.fn()

    const engine = new SpeechClockSegmentEngine({ enableSpeechSynthesis: false })
    engine.playSegment(
      {
        startSeconds: 0,
        endSeconds: 2.0,
        text: 'Clock resume',
        playbackRate: 1.0,
      },
      { onProgress, onEnded, onError },
    )

    // Advance 1.0s then pause
    vi.advanceTimersByTime(1000)
    engine.pause()
    vi.advanceTimersByTime(3000)
    expect(onEnded).not.toHaveBeenCalled()

    // Resume should finish the remaining ~1.0s without resetting to 0
    expect(engine.resume()).toBe(true)
    vi.advanceTimersByTime(1100)
    expect(onEnded).toHaveBeenCalledTimes(1)
    expect(engine.resume()).toBe(false)

    engine.dispose()
  })
  it('SpeechClockSegmentEngine re-speaks the remaining words after pause/resume', () => {
    vi.useFakeTimers()
    const spoken: Array<{
      text: string
      onboundary: ((event: { charIndex: number }) => void) | null
    }> = []
    class FakeUtterance {
      public lang = ''
      public rate = 1
      public onboundary: ((event: { charIndex: number }) => void) | null = null
      public text: string
      constructor(text: string) {
        this.text = text
      }
    }
    const fakeSynth = {
      speak: vi.fn((utterance: FakeUtterance) => {
        spoken.push(utterance)
      }),
      cancel: vi.fn(),
    }
    vi.stubGlobal('SpeechSynthesisUtterance', FakeUtterance)
    Object.defineProperty(window, 'speechSynthesis', {
      value: fakeSynth,
      configurable: true,
    })

    try {
      const callbacks = { onProgress: vi.fn(), onEnded: vi.fn(), onError: vi.fn() }
      const text = 'one two three four'

      // With boundary events: resume from the last reported word
      const engine = new SpeechClockSegmentEngine()
      engine.playSegment(
        { startSeconds: 0, endSeconds: 4, text, playbackRate: 1.0 },
        callbacks,
      )
      expect(spoken.at(-1)?.text).toBe(text)
      spoken.at(-1)?.onboundary?.({ charIndex: 8 }) // "three"
      vi.advanceTimersByTime(1000)
      engine.pause()
      expect(fakeSynth.cancel).toHaveBeenCalled()
      expect(engine.resume()).toBe(true)
      expect(spoken.at(-1)?.text).toBe('three four')

      // Boundary offsets from a resumed utterance are relative to its slice
      spoken.at(-1)?.onboundary?.({ charIndex: 6 }) // "four"
      engine.pause()
      expect(engine.resume()).toBe(true)
      expect(spoken.at(-1)?.text).toBe('four')
      engine.dispose()

      // Without boundary events: fall back to the progress clock
      const clockEngine = new SpeechClockSegmentEngine()
      clockEngine.playSegment(
        { startSeconds: 0, endSeconds: 4, text, playbackRate: 1.0 },
        callbacks,
      )
      vi.advanceTimersByTime(2000)
      clockEngine.pause()
      expect(clockEngine.resume()).toBe(true)
      expect(spoken.at(-1)?.text).toBe('three four')
      clockEngine.dispose()

      // Rewinding speech to an earlier boundary also rewinds elapsedSeconds so
      // repeated pauses do not accumulate drift and cut off trailing words.
      const driftOnProgress = vi.fn()
      const driftOnEnded = vi.fn()
      const driftText = 'alpha bravo charlie delta echo foxtrot' // 38 chars; "charlie" starts at 12
      const driftEngine = new SpeechClockSegmentEngine()
      driftEngine.playSegment(
        { startSeconds: 0, endSeconds: 6.0, text: driftText, playbackRate: 1.0 },
        { onProgress: driftOnProgress, onEnded: driftOnEnded, onError: vi.fn() },
      )
      // Speech reports "charlie" (charIndex 12 -> ~1.89s of 6s), but clock advances to 4.0s
      spoken.at(-1)?.onboundary?.({ charIndex: 12 })
      vi.advanceTimersByTime(4000)
      driftEngine.pause()
      expect(driftEngine.resume()).toBe(true)
      expect(spoken.at(-1)?.text).toBe('charlie delta echo foxtrot')

      // Clock must have rewound to ~(12 / 38) * 6s (~1.89s), so advancing 2.5s must NOT end early
      const lastProgress = driftOnProgress.mock.calls.at(-1)?.[0] as number
      expect(lastProgress).toBeCloseTo((12 / driftText.length) * 6.0, 2)
      vi.advanceTimersByTime(2500)
      expect(driftOnEnded).not.toHaveBeenCalled()
      vi.advanceTimersByTime(2000)
      expect(driftOnEnded).toHaveBeenCalledTimes(1)
      driftEngine.dispose()
    } finally {
      vi.unstubAllGlobals()
      Reflect.deleteProperty(window, 'speechSynthesis')
    }
  })
})
