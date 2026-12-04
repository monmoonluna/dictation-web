import {
  PLAYBACK_SPEEDS,
  PRACTICE_MODES,
  SCORING_STRATEGIES,
  type PlaybackSpeed,
  type PracticeHint,
  type PracticeMode,
  type PracticeSessionSummary,
  type ScoringStrategyKind,
  type SentenceScoreResult,
} from '@/types'
import {
  PLAYER_STATES,
  type IPlayerState,
  type IPlayerStateContext,
  type PlayerSnapshot,
  type PlayerUiPermissions,
  type PracticeSentence,
} from './IPlayerState'
import { idleState, waitingInputState } from './PlayerStates'

export interface PlayerContextInit {
  sentences?: PracticeSentence[]
  mode?: PracticeMode
  strategy?: ScoringStrategyKind
  playbackSpeed?: PlaybackSpeed
}

function normalizePlaybackSpeed(speed: number | undefined): PlaybackSpeed {
  if (
    speed !== undefined &&
    (PLAYBACK_SPEEDS as readonly number[]).includes(speed)
  ) {
    return speed as PlaybackSpeed
  }
  return 1.0
}

/**
 * GoF State Pattern (#14) — Context (`PlayerContext`).
 *
 * Owns lesson/sentence state and delegates every user/player event and UI
 * permission query to `currentState: IPlayerState`. Exposes `subscribe()` and
 * referentially stable `getSnapshot()` for React 19 `useSyncExternalStore`.
 */
export class PlayerContext implements IPlayerStateContext {
  private currentState: IPlayerState
  private sentences: PracticeSentence[]
  private currentIndex: number
  private currentInput: string
  private playbackSpeed: PlaybackSpeed
  private mode: PracticeMode
  private strategy: ScoringStrategyKind
  private currentResult: SentenceScoreResult | null
  private resultsByIndex: Record<number, SentenceScoreResult>
  private hintsByIndex: Record<number, PracticeHint[]>
  private sessionSummary: PracticeSessionSummary | null
  private replayNonce: number

  private readonly listeners: Set<() => void>
  private cachedSnapshot: PlayerSnapshot | null
  private mutationDepth: number
  private dirtyDuringBatch: boolean

  constructor(init?: PlayerContextInit) {
    this.currentState = idleState
    this.sentences = (init?.sentences ?? []).map((sentence) => ({
      ...sentence,
      clozeIndexes: [...sentence.clozeIndexes],
    }))
    this.currentIndex = 0
    this.currentInput = ''
    this.playbackSpeed = normalizePlaybackSpeed(init?.playbackSpeed)
    this.mode = init?.mode ?? PRACTICE_MODES.FULL
    this.strategy = init?.strategy ?? SCORING_STRATEGIES.WORD_BY_WORD
    this.currentResult = null
    this.resultsByIndex = {}
    this.hintsByIndex = {}
    this.sessionSummary = null
    this.replayNonce = 0
    this.listeners = new Set()
    this.cachedSnapshot = null
    this.mutationDepth = 0
    this.dirtyDuringBatch = false
  }

  public subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }

  public getSnapshot = (): PlayerSnapshot => {
    if (this.cachedSnapshot === null) {
      this.cachedSnapshot = this.buildSnapshot()
    }
    return this.cachedSnapshot
  }

  public getUiPermissions(): PlayerUiPermissions {
    return this.currentState.getUiPermissions(this)
  }

  // --- Controlled read helpers for IPlayerState ---

  public getSentenceCount(): number {
    return this.sentences.length
  }

  public getCurrentIndex(): number {
    return this.currentIndex
  }

  public getCurrentInput(): string {
    return this.currentInput
  }

  public getHintsUsedForCurrent(): number {
    const sentence = this.sentences[this.currentIndex]
    if (!sentence) {
      return 0
    }
    return (this.hintsByIndex[sentence.index] ?? []).length
  }

  public hasSentences(): boolean {
    return this.sentences.length > 0
  }

  public hasPreviousSentence(): boolean {
    return this.sentences.length > 0 && this.currentIndex > 0
  }

  public hasNextSentence(): boolean {
    return (
      this.sentences.length > 0 && this.currentIndex < this.sentences.length - 1
    )
  }

  // --- Controlled mutation helpers for IPlayerState ---

  public transitionTo(nextState: IPlayerState): void {
    if (this.currentState === nextState) {
      return
    }
    this.currentState = nextState
    this.markDirty()
  }

  public incrementReplayNonce(): void {
    this.replayNonce += 1
    this.markDirty()
  }

  public updateCurrentInput(value: string): void {
    if (this.currentInput === value) {
      return
    }
    this.currentInput = value
    this.markDirty()
  }

  public recordSentenceResult(result: SentenceScoreResult): void {
    this.currentResult = result
    this.resultsByIndex = {
      ...this.resultsByIndex,
      [result.sentenceIndex]: result,
    }
    this.markDirty()
  }

  public clearCurrentResult(): void {
    if (this.currentResult === null) {
      return
    }
    this.currentResult = null
    this.markDirty()
  }

  public advanceSentenceIndex(): void {
    if (!this.hasNextSentence()) {
      return
    }
    this.currentIndex += 1
    this.currentInput = ''
    this.currentResult = null
    this.markDirty()
  }

  public retreatSentenceIndex(): void {
    if (!this.hasPreviousSentence()) {
      return
    }
    this.currentIndex -= 1
    this.currentInput = ''
    this.currentResult = null
    this.markDirty()
  }

  public setSentenceIndex(index: number): boolean {
    if (
      !Number.isInteger(index) ||
      index < 0 ||
      index >= this.sentences.length ||
      index === this.currentIndex
    ) {
      return false
    }
    this.currentIndex = index
    this.currentInput = ''
    this.currentResult = null
    this.markDirty()
    return true
  }

  public resetLessonProgress(): void {
    this.currentIndex = 0
    this.currentInput = ''
    this.currentResult = null
    this.resultsByIndex = {}
    this.hintsByIndex = {}
    this.sessionSummary = null
    this.replayNonce = 0
    this.markDirty()
  }

  // --- Public configuration & session helpers ---

  public loadSentences(
    sentences: PracticeSentence[],
    config?: {
      mode?: PracticeMode
      strategy?: ScoringStrategyKind
      playbackSpeed?: PlaybackSpeed
    },
  ): void {
    this.runBatch(() => {
      this.sentences = sentences.map((sentence) => ({
        ...sentence,
        clozeIndexes: [...sentence.clozeIndexes],
      }))
      if (config?.mode !== undefined) {
        this.mode = config.mode
      }
      if (config?.strategy !== undefined) {
        this.strategy = config.strategy
      }
      if (config?.playbackSpeed !== undefined) {
        this.playbackSpeed = normalizePlaybackSpeed(config.playbackSpeed)
      }
      this.currentState = idleState
      this.resetLessonProgress()
    })
  }

  /**
   * Reconfigures `mode` / `strategy` / `clozeIndexes` in place for the active
   * lesson without resetting `currentIndex` back to sentence 0. When
   * `preserveDraft` is true (strategy-only change), preserves `currentInput`
   * and keeps `IdleState` / `PlayingSentenceState` / `WaitingInputState`.
   */
  public reconfigureSession(
    sentences: PracticeSentence[],
    config: {
      mode: PracticeMode
      strategy: ScoringStrategyKind
      playbackSpeed?: PlaybackSpeed
      preserveDraft?: boolean
    },
  ): void {
    this.runBatch(() => {
      this.sentences = sentences.map((sentence) => ({
        ...sentence,
        clozeIndexes: [...sentence.clozeIndexes],
      }))
      this.mode = config.mode
      this.strategy = config.strategy
      if (config.playbackSpeed !== undefined) {
        this.playbackSpeed = normalizePlaybackSpeed(config.playbackSpeed)
      }

      if (this.sentences.length === 0) {
        this.currentIndex = 0
        this.currentState = idleState
        this.resetLessonProgress()
        return
      }

      this.currentIndex = Math.min(this.currentIndex, this.sentences.length - 1)
      this.currentResult = null
      this.resultsByIndex = {}
      this.hintsByIndex = {}
      this.sessionSummary = null

      if (config.preserveDraft) {
        if (this.currentState.name === PLAYER_STATES.REVIEWING) {
          this.currentState = waitingInputState
        } else if (this.currentState.name === PLAYER_STATES.FINISHED) {
          this.currentState = idleState
          this.currentInput = ''
        }
      } else {
        this.currentInput = ''
        this.currentState = idleState
      }

      this.markDirty()
    })
  }

  public setPlaybackSpeed(speed: PlaybackSpeed): void {
    const normalized = normalizePlaybackSpeed(speed)
    if (this.playbackSpeed === normalized) {
      return
    }
    this.playbackSpeed = normalized
    this.markDirty()
  }

  public recordHint(hint: PracticeHint, sentenceIndex?: number): void {
    const targetIndex =
      sentenceIndex ?? this.sentences[this.currentIndex]?.index
    if (targetIndex === undefined) {
      return
    }
    const existing = this.hintsByIndex[targetIndex] ?? []
    this.hintsByIndex = {
      ...this.hintsByIndex,
      [targetIndex]: [...existing, hint],
    }
    this.markDirty()
  }

  public setSessionSummary(summary: PracticeSessionSummary | null): void {
    this.sessionSummary = summary
    this.markDirty()
  }

  // --- State-delegated actions ---

  public play(): void {
    this.runBatch(() => this.currentState.play(this))
  }

  public pause(): void {
    this.runBatch(() => this.currentState.pause(this))
  }

  public replay(): void {
    this.runBatch(() => this.currentState.replay(this))
  }

  public onAudioEnded(): void {
    this.runBatch(() => this.currentState.onAudioEnded(this))
  }

  public typeInput(value: string): void {
    this.runBatch(() => this.currentState.typeInput(this, value))
  }

  public submitAnswer(result: SentenceScoreResult): void {
    this.runBatch(() => this.currentState.submitAnswer(this, result))
  }

  public skipSentence(result: SentenceScoreResult): void {
    this.runBatch(() => this.currentState.skipSentence(this, result))
  }

  public prevSentence(): void {
    this.runBatch(() => this.currentState.prevSentence(this))
  }

  public nextSentence(): void {
    this.runBatch(() => this.currentState.nextSentence(this))
  }

  public retrySentence(): void {
    this.runBatch(() => this.currentState.retrySentence(this))
  }

  public jumpToSentence(index: number): void {
    this.runBatch(() => this.currentState.jumpToSentence(this, index))
  }

  public restartLesson(): void {
    this.runBatch(() => this.currentState.restartLesson(this))
  }

  // --- Internal snapshot & notification plumbing ---

  private runBatch(operation: () => void): void {
    this.mutationDepth += 1
    try {
      operation()
    } finally {
      this.mutationDepth -= 1
      if (this.mutationDepth === 0 && this.dirtyDuringBatch) {
        this.dirtyDuringBatch = false
        this.cachedSnapshot = null
        for (const listener of this.listeners) {
          listener()
        }
      }
    }
  }

  private markDirty(): void {
    if (this.mutationDepth > 0) {
      this.dirtyDuringBatch = true
      return
    }
    this.cachedSnapshot = null
    for (const listener of this.listeners) {
      listener()
    }
  }

  private buildSnapshot(): PlayerSnapshot {
    const currentSentence = this.sentences[this.currentIndex] ?? null
    return {
      stateName: this.currentState.name,
      stateClassName: this.currentState.className,
      currentIndex: this.currentIndex,
      totalSentences: this.sentences.length,
      sentences: this.sentences,
      currentSentence,
      currentInput: this.currentInput,
      playbackSpeed: this.playbackSpeed,
      mode: this.mode,
      strategy: this.strategy,
      currentResult: this.currentResult,
      resultsByIndex: this.resultsByIndex,
      hintsByIndex: this.hintsByIndex,
      sessionSummary: this.sessionSummary,
      permissions: this.currentState.getUiPermissions(this),
      replayNonce: this.replayNonce,
    }
  }
}
