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
    playbackActive: boolean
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
    this.audio.addEventListener('playing', this.handlePlaying)
    this.audio.addEventListener('waiting', this.handleWaitingOrStalled)
    this.audio.addEventListener('stalled', this.handleWaitingOrStalled)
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
      playbackActive: false,
    }
    this.activeSegment = seg

    this.currentRate = request.playbackRate
    this.audio.playbackRate = request.playbackRate
    this.audio.currentTime = startSeconds
    callbacks.onProgress(0, durationSeconds)

    this.startAudioPlayback(seg)
  }

  public pause(): void {
    if (this.disposed) {
      return
    }
    if (this.activeSegment) {
      this.activeSegment.playbackActive = false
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
      this.clearEndTimer()
      this.activeSegment = null
      return false
    }

    seg.playbackActive = false
    this.audio.playbackRate = this.currentRate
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
    if (seg && !seg.endedFired && seg.playbackActive && !this.audio.paused) {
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
    this.audio.removeEventListener('playing', this.handlePlaying)
    this.audio.removeEventListener('waiting', this.handleWaitingOrStalled)
    this.audio.removeEventListener('stalled', this.handleWaitingOrStalled)
    this.audio.removeEventListener('ended', this.handleAudioEnded)
    this.audio.removeEventListener('error', this.handleAudioError)
  }

  private readonly handlePlaying = (): void => {
    const seg = this.activeSegment
    if (!seg || seg.endedFired || this.audio.paused) {
      return
    }
    seg.playbackActive = true
    this.scheduleEndTimer(seg)
  }

  private readonly handleWaitingOrStalled = (): void => {
    if (this.activeSegment) {
      this.activeSegment.playbackActive = false
    }
    this.clearEndTimer()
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

    if (seg.playbackActive && !this.audio.paused) {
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
      if (playResult && typeof playResult.then === 'function') {
        playResult.then(
          () => {
            if (
              this.disposed ||
              this.activeSegment !== seg ||
              seg.endedFired ||
              this.audio.paused
            ) {
              return
            }
            seg.playbackActive = true
            this.scheduleEndTimer(seg)
          },
          (error: unknown) => {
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
          },
        )
      } else if (
        !this.disposed &&
        this.activeSegment === seg &&
        !seg.endedFired &&
        !this.audio.paused
      ) {
        seg.playbackActive = true
        this.scheduleEndTimer(seg)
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
    const effectiveCurrentTime = Math.max(
      seg.startSeconds,
      this.audio.currentTime,
    )
    const remainingAudioSeconds = Math.max(
      0,
      seg.endSeconds - effectiveCurrentTime,
    )
    const rate = this.currentRate > 0 ? this.currentRate : 1.0
    const delayMs = Math.ceil((remainingAudioSeconds / rate) * 1000)

    this.endTimerId = globalThis.setTimeout(() => {
      this.endTimerId = null
      if (
        this.disposed ||
        this.activeSegment !== seg ||
        seg.endedFired ||
        !seg.playbackActive ||
        this.audio.paused
      ) {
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
  /**
   * Character offset (within `activeRequest.text`) of the last word the speech
   * engine reported via `onboundary`, or `null` when no boundary has fired yet.
   */
  private spokenCharIndex: number | null = null
  /** Bumped on every cancel so late events from a cancelled utterance are ignored. */
  private utteranceGeneration = 0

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
    this.spokenCharIndex = null

    callbacks.onProgress(0, this.durationSeconds)
    this.speakText(request.text, 0, request.language, request.playbackRate)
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
      this.stopClockAndSpeech(true)
      return false
    }

    this.isPaused = false
    // `pause()` cancels the utterance (speechSynthesis.pause/resume is
    // unreliable across browsers), so speak the remaining words again and
    // align the progress clock with `resumeOffset / text.length` so repeated
    // pauses do not accumulate drift and truncate the tail of the sentence.
    const request = this.activeRequest
    const resumeOffset = this.computeResumeCharOffset(request.text)
    const startedSpeech = this.speakText(
      request.text.slice(resumeOffset),
      resumeOffset,
      request.language,
      this.currentRate,
    )
    if (startedSpeech && request.text.length > 0 && this.durationSeconds > 0) {
      const alignedElapsed =
        (resumeOffset / request.text.length) * this.durationSeconds
      if (alignedElapsed < this.elapsedSeconds) {
        this.elapsedSeconds = alignedElapsed
        this.activeCallbacks.onProgress(
          this.elapsedSeconds,
          this.durationSeconds,
        )
      }
    }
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

  /**
   * Picks where speech should restart after a pause: the start of the word the
   * browser last reported speaking, or — when no boundary events are available —
   * the word proportional to the progress clock.
   */
  private computeResumeCharOffset(text: string): number {
    if (this.spokenCharIndex !== null) {
      return Math.min(Math.max(0, this.spokenCharIndex), text.length)
    }
    const wordStarts: number[] = []
    const wordRe = /\S+/g
    let match: RegExpExecArray | null
    while ((match = wordRe.exec(text)) !== null) {
      wordStarts.push(match.index)
    }
    if (wordStarts.length === 0 || this.durationSeconds <= 0) {
      return 0
    }
    const fraction = Math.min(1, Math.max(0, this.elapsedSeconds / this.durationSeconds))
    const wordIndex = Math.min(
      wordStarts.length - 1,
      Math.floor(fraction * wordStarts.length),
    )
    return wordStarts[wordIndex] ?? 0
  }

  private stopClockAndSpeech(clearSegment: boolean): void {
    this.utteranceGeneration += 1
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
    baseCharOffset: number,
    language: string | undefined,
    rate: PlaybackSpeed,
  ): boolean {
    if (
      text.trim().length === 0 ||
      !this.enableSpeechSynthesis ||
      typeof window === 'undefined' ||
      !('speechSynthesis' in window) ||
      typeof SpeechSynthesisUtterance === 'undefined'
    ) {
      return false
    }
    try {
      const utterance = new SpeechSynthesisUtterance(text)
      utterance.lang = language || 'en-US'
      utterance.rate = rate
      const generation = this.utteranceGeneration
      utterance.onboundary = (event: SpeechSynthesisEvent) => {
        if (generation !== this.utteranceGeneration) {
          return
        }
        if (typeof event.charIndex === 'number' && event.charIndex >= 0) {
          this.spokenCharIndex = baseCharOffset + event.charIndex
        }
      }
      window.speechSynthesis.speak(utterance)
      return true
    } catch {
      // Timed clock continues cleanly even if browser blocks SpeechSynthesis
      return false
    }
  }
}
