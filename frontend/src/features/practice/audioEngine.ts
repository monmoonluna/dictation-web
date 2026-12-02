import type { PlaybackSpeed } from '@/types'

export type AudioEngineKind = 'html_audio' | 'speech_clock'

export interface SegmentPlayRequest {
  startSeconds: number
  endSeconds: number
  text: string
  language?: string
  playbackRate: PlaybackSpeed
}

export interface SegmentPlaybackCallbacks {
  onProgress: (elapsedSeconds: number, durationSeconds: number) => void
  onEnded: () => void
  onError: (message: string) => void
}

export interface ISegmentAudioEngine {
  readonly kind: AudioEngineKind
  playSegment(
    request: SegmentPlayRequest,
    callbacks: SegmentPlaybackCallbacks,
  ): void
  pause(): void
  /**
   * Resumes a previously paused segment from its paused offset.
   * Returns `true` when resumed, or `false` if no paused segment exists.
   */
  resume(): boolean
  setPlaybackRate(rate: PlaybackSpeed): void
  dispose(): void
}

export interface AudioElementLike {
  src: string
  currentTime: number
  playbackRate: number
  paused: boolean
  play(): Promise<void> | void
  pause(): void
  addEventListener(type: string, listener: () => void): void
  removeEventListener(type: string, listener: () => void): void
}

const MIN_SEGMENT_DURATION_SECONDS = 0.25
const CLOCK_TICK_MS = 50

function computeSegmentDuration(startSeconds: number, endSeconds: number): number {
  const raw = endSeconds - startSeconds
  if (!Number.isFinite(raw) || raw < MIN_SEGMENT_DURATION_SECONDS) {
    return MIN_SEGMENT_DURATION_SECONDS
  }
  return raw
}

export interface HtmlAudioSegmentEngineOptions {
  createAudioElement?: () => AudioElementLike
}

/**
 * Plays exact `[startSeconds, endSeconds]` slices from an authenticated Blob URL
 * via an HTML5 `<audio>` element.
 */
export class HtmlAudioSegmentEngine implements ISegmentAudioEngine {
  public readonly kind: AudioEngineKind = 'html_audio'
  private readonly audio: AudioElementLike
  private activeSegment: {
    startSeconds: number
    endSeconds: number
    durationSeconds: number
    callbacks: SegmentPlaybackCallbacks
    endedFired: boolean
  } | null = null
  private currentRate: PlaybackSpeed = 1.0
  private endTimerId: ReturnType<typeof globalThis.setTimeout> | null = null
  private disposed = false

  constructor(audioUrl: string, options?: HtmlAudioSegmentEngineOptions) {
    this.audio = options?.createAudioElement
      ? options.createAudioElement()
      : new Audio(audioUrl)
    this.audio.src = audioUrl
    this.audio.addEventListener('timeupdate', this.handleTimeUpdate)
    this.audio.addEventListener('ended', this.handleAudioEnded)
    this.audio.addEventListener('error', this.handleAudioError)
  }

  public playSegment(
    request: SegmentPlayRequest,
    callbacks: SegmentPlaybackCallbacks,
  ): void {
    if (this.disposed) {
      return
    }
    this.clearEndTimer()
    const startSeconds = Math.max(0, request.startSeconds)
    const durationSeconds = computeSegmentDuration(
      startSeconds,
      request.endSeconds,
    )
    const endSeconds = startSeconds + durationSeconds

    const seg = {
      startSeconds,
      endSeconds,
      durationSeconds,
      callbacks,
      endedFired: false,
    }
    this.activeSegment = seg

    this.currentRate = request.playbackRate
    this.audio.playbackRate = request.playbackRate
    this.audio.currentTime = startSeconds
    callbacks.onProgress(0, durationSeconds)

    this.scheduleEndTimer(seg)
    this.startAudioPlayback(seg)
  }

  public pause(): void {
    if (this.disposed) {
      return
    }
    this.clearEndTimer()
    this.audio.pause()
  }

  public resume(): boolean {
    const seg = this.activeSegment
    if (this.disposed || !seg || seg.endedFired) {
      return false
    }
    if (this.audio.currentTime >= seg.endSeconds) {
      seg.callbacks.onProgress(seg.durationSeconds, seg.durationSeconds)
      this.finishSegment(seg)
      return true
    }

    this.audio.playbackRate = this.currentRate
    this.scheduleEndTimer(seg)
    this.startAudioPlayback(seg)
    return true
  }

  public setPlaybackRate(rate: PlaybackSpeed): void {
    if (this.disposed) {
      return
    }
    this.currentRate = rate
    this.audio.playbackRate = rate
    const seg = this.activeSegment
    if (seg && !seg.endedFired && !this.audio.paused) {
      this.scheduleEndTimer(seg)
    }
  }

  public dispose(): void {
    if (this.disposed) {
      return
    }
    this.disposed = true
    this.clearEndTimer()
    this.activeSegment = null
    this.audio.pause()
    this.audio.removeEventListener('timeupdate', this.handleTimeUpdate)
    this.audio.removeEventListener('ended', this.handleAudioEnded)
    this.audio.removeEventListener('error', this.handleAudioError)
  }

  private readonly handleTimeUpdate = (): void => {
    const seg = this.activeSegment
    if (!seg || seg.endedFired) {
      return
    }
    const elapsed = Math.max(
      0,
      Math.min(seg.durationSeconds, this.audio.currentTime - seg.startSeconds),
    )
    seg.callbacks.onProgress(elapsed, seg.durationSeconds)

    if (this.audio.currentTime >= seg.endSeconds) {
      this.finishSegment(seg)
      return
    }

    if (!this.audio.paused) {
      this.scheduleEndTimer(seg)
    }
  }

  private readonly handleAudioEnded = (): void => {
    const seg = this.activeSegment
    if (!seg || seg.endedFired) {
      return
    }
    seg.callbacks.onProgress(seg.durationSeconds, seg.durationSeconds)
    this.finishSegment(seg)
  }

  private readonly handleAudioError = (): void => {
    const seg = this.activeSegment
    if (!seg || seg.endedFired) {
      return
    }
    this.clearEndTimer()
    this.activeSegment = null
    seg.callbacks.onError('Failed to decode lesson audio stream.')
  }

  private startAudioPlayback(
    seg: NonNullable<typeof this.activeSegment>,
  ): void {
    try {
      const playResult = this.audio.play()
      if (playResult && typeof playResult.catch === 'function') {
        playResult.catch((error: unknown) => {
          const isAbort =
            error instanceof DOMException && error.name === 'AbortError'
          if (
            this.disposed ||
            isAbort ||
            this.activeSegment !== seg ||
            seg.endedFired
          ) {
            return
          }
          this.clearEndTimer()
          this.activeSegment = null
          seg.callbacks.onError(
            'Audio playback could not start automatically. Click Play to retry.',
          )
        })
      }
    } catch {
      if (!this.disposed && this.activeSegment === seg && !seg.endedFired) {
        this.clearEndTimer()
        this.activeSegment = null
        seg.callbacks.onError('Audio playback could not start.')
      }
    }
  }

  private scheduleEndTimer(
    seg: NonNullable<typeof this.activeSegment>,
  ): void {
    this.clearEndTimer()
    const remainingAudioSeconds = Math.max(
      0,
      seg.endSeconds - this.audio.currentTime,
    )
    const rate = this.currentRate > 0 ? this.currentRate : 1.0
    const delayMs = Math.ceil((remainingAudioSeconds / rate) * 1000)

    this.endTimerId = globalThis.setTimeout(() => {
      this.endTimerId = null
      if (this.disposed || this.activeSegment !== seg || seg.endedFired) {
        return
      }
      seg.callbacks.onProgress(seg.durationSeconds, seg.durationSeconds)
      this.finishSegment(seg)
    }, delayMs)
  }

  private clearEndTimer(): void {
    if (this.endTimerId !== null) {
      globalThis.clearTimeout(this.endTimerId)
      this.endTimerId = null
    }
  }

  private finishSegment(seg: NonNullable<typeof this.activeSegment>): void {
    seg.endedFired = true
    this.clearEndTimer()
    this.activeSegment = null
    this.audio.pause()
    seg.callbacks.onEnded()
  }
}

export interface SpeechClockSegmentEngineOptions {
  enableSpeechSynthesis?: boolean
}

/**
 * Fallback & Mock Mode audio engine: drives a `playbackRate`-scaled progress
 * clock and optionally speaks the sentence via Web Speech API when supported.
 */
export class SpeechClockSegmentEngine implements ISegmentAudioEngine {
  public readonly kind: AudioEngineKind = 'speech_clock'
  private readonly enableSpeechSynthesis: boolean
  private timerId: ReturnType<typeof globalThis.setInterval> | null = null
  private currentRate: PlaybackSpeed = 1.0
  private elapsedSeconds = 0
  private durationSeconds = MIN_SEGMENT_DURATION_SECONDS
  private activeCallbacks: SegmentPlaybackCallbacks | null = null
  private activeRequest: SegmentPlayRequest | null = null
  private isPaused = false
  private endedFired = false
  private disposed = false

  constructor(options?: SpeechClockSegmentEngineOptions) {
    this.enableSpeechSynthesis = options?.enableSpeechSynthesis ?? true
  }

  public playSegment(
    request: SegmentPlayRequest,
    callbacks: SegmentPlaybackCallbacks,
  ): void {
    if (this.disposed) {
      return
    }
    this.stopClockAndSpeech(true)

    this.currentRate = request.playbackRate
    this.elapsedSeconds = 0
    this.durationSeconds = computeSegmentDuration(
      request.startSeconds,
      request.endSeconds,
    )
    this.activeCallbacks = callbacks
    this.activeRequest = request
    this.isPaused = false
    this.endedFired = false

    callbacks.onProgress(0, this.durationSeconds)
    this.speakText(request.text, request.language, request.playbackRate)
    this.startClock()
  }

  public pause(): void {
    if (this.disposed) {
      return
    }
    if (!this.endedFired && this.activeCallbacks && this.activeRequest) {
      this.isPaused = true
    }
    this.stopClockAndSpeech(false)
  }

  public resume(): boolean {
    if (
      this.disposed ||
      this.endedFired ||
      !this.isPaused ||
      !this.activeCallbacks ||
      !this.activeRequest
    ) {
      return false
    }
    if (this.elapsedSeconds >= this.durationSeconds) {
      const cb = this.activeCallbacks
      this.endedFired = true
      this.stopClockAndSpeech(true)
      cb.onEnded()
      return true
    }

    this.isPaused = false
    this.startClock()
    return true
  }

  public setPlaybackRate(rate: PlaybackSpeed): void {
    this.currentRate = rate
  }

  public dispose(): void {
    this.disposed = true
    this.stopClockAndSpeech(true)
  }

  private startClock(): void {
    if (this.timerId !== null) {
      globalThis.clearInterval(this.timerId)
    }
    this.timerId = globalThis.setInterval(() => {
      if (this.disposed || this.endedFired || !this.activeCallbacks) {
        return
      }
      const stepSeconds = (CLOCK_TICK_MS / 1000) * this.currentRate
      this.elapsedSeconds = Math.min(
        this.durationSeconds,
        this.elapsedSeconds + stepSeconds,
      )
      this.activeCallbacks.onProgress(this.elapsedSeconds, this.durationSeconds)

      if (this.elapsedSeconds >= this.durationSeconds) {
        const cb = this.activeCallbacks
        this.endedFired = true
        this.stopClockAndSpeech(true)
        cb.onEnded()
      }
    }, CLOCK_TICK_MS)
  }

  private stopClockAndSpeech(clearSegment: boolean): void {
    if (this.timerId !== null) {
      globalThis.clearInterval(this.timerId)
      this.timerId = null
    }
    if (clearSegment) {
      this.activeCallbacks = null
      this.activeRequest = null
      this.isPaused = false
    }
    if (
      this.enableSpeechSynthesis &&
      typeof window !== 'undefined' &&
      'speechSynthesis' in window &&
      typeof window.speechSynthesis?.cancel === 'function'
    ) {
      try {
        window.speechSynthesis.cancel()
      } catch {
        // Ignore browser speechSynthesis cancellation quirks
      }
    }
  }

  private speakText(
    text: string,
    language: string | undefined,
    rate: PlaybackSpeed,
  ): void {
    if (
      !this.enableSpeechSynthesis ||
      typeof window === 'undefined' ||
      !('speechSynthesis' in window) ||
      typeof SpeechSynthesisUtterance === 'undefined'
    ) {
      return
    }
    try {
      const utterance = new SpeechSynthesisUtterance(text)
      utterance.lang = language || 'en-US'
      utterance.rate = rate
      window.speechSynthesis.speak(utterance)
    } catch {
      // Timed clock continues cleanly even if browser blocks SpeechSynthesis
    }
  }
}
