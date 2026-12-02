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

  it('HtmlAudioSegmentEngine stops precisely at endSeconds via boundary timer even without timeupdate and resumes losslessly after pause', () => {
    vi.useFakeTimers()
    const fakeAudio = createFakeAudioElement()
    const onProgress = vi.fn()
    const onEnded = vi.fn()
    const onError = vi.fn()

    const engine = new HtmlAudioSegmentEngine('blob:mock-audio', {
      createAudioElement: () => fakeAudio,
    })

    // 4.5s segment at 1.5x -> 3000ms wall clock
    engine.playSegment(
      {
        startSeconds: 0,
        endSeconds: 4.5,
        text: 'Boundary test',
        playbackRate: 1.5,
      },
      { onProgress, onEnded, onError },
    )

    vi.advanceTimersByTime(2900)
    expect(onEnded).not.toHaveBeenCalled()

    vi.advanceTimersByTime(150)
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

    // Advance partway, pause at 7.0s
    fakeAudio.currentTime = 7.0
    fakeAudio.emit('timeupdate')
    engine.pause()
    vi.advanceTimersByTime(5000)
    expect(onEnded2).not.toHaveBeenCalled()

    // Resume must keep currentTime at 7.0s and finish after remaining 2.0s
    expect(engine.resume()).toBe(true)
    expect(fakeAudio.currentTime).toBe(7.0)

    vi.advanceTimersByTime(1900)
    expect(onEnded2).not.toHaveBeenCalled()
    vi.advanceTimersByTime(150)
    expect(onEnded2).toHaveBeenCalledTimes(1)

    engine.dispose()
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
    } finally {
      vi.unstubAllGlobals()
      Reflect.deleteProperty(window, 'speechSynthesis')
    }
  })
})
