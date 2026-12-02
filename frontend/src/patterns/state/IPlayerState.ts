import type {
  PlaybackSpeed,
  PracticeHint,
  PracticeMode,
  PracticeSessionSummary,
  ScoringStrategyKind,
  SentenceScoreResult,
} from '@/types'

export const PLAYER_STATES = {
  IDLE: 'IDLE',
  PLAYING_SENTENCE: 'PLAYING_SENTENCE',
  WAITING_INPUT: 'WAITING_INPUT',
  REVIEWING: 'REVIEWING',
  FINISHED: 'FINISHED',
} as const

export type PlayerStateName =
  (typeof PLAYER_STATES)[keyof typeof PLAYER_STATES]

export interface PracticeSentence {
  index: number
  text: string
  startSeconds: number
  endSeconds: number
  clozeIndexes: number[]
}

/**
 * UI capability matrix computed purely by the active `IPlayerState`.
 * React components must read these flags instead of branching on state names.
 */
export interface PlayerUiPermissions {
  canPlay: boolean
  canPause: boolean
  canReplay: boolean
  canTypeInput: boolean
  canSubmit: boolean
  canUseHint: boolean
  canSkip: boolean
  canPrevSentence: boolean
  canNextSentence: boolean
  canRetrySentence: boolean
  canRestartLesson: boolean
  showFeedbackDiff: boolean
  showLessonSummary: boolean
}

export interface PlayerSnapshot {
  stateName: PlayerStateName
  stateClassName: string
  currentIndex: number
  totalSentences: number
  sentences: readonly PracticeSentence[]
  currentSentence: PracticeSentence | null
  currentInput: string
  playbackSpeed: PlaybackSpeed
  mode: PracticeMode
  strategy: ScoringStrategyKind
  currentResult: SentenceScoreResult | null
  resultsByIndex: Record<number, SentenceScoreResult>
  hintsByIndex: Record<number, PracticeHint[]>
  sessionSummary: PracticeSessionSummary | null
  permissions: PlayerUiPermissions
  replayNonce: number
}

/**
 * Controlled interface exposed by `PlayerContext` to concrete `IPlayerState` classes.
 */
export interface IPlayerStateContext {
  getSentenceCount(): number
  getCurrentIndex(): number
  getCurrentInput(): string
  getHintsUsedForCurrent(): number
  hasSentences(): boolean
  hasPreviousSentence(): boolean
  hasNextSentence(): boolean

  transitionTo(nextState: IPlayerState): void
  incrementReplayNonce(): void
  updateCurrentInput(value: string): void
  recordSentenceResult(result: SentenceScoreResult): void
  clearCurrentResult(): void
  advanceSentenceIndex(): void
  retreatSentenceIndex(): void
  setSentenceIndex(index: number): boolean
  resetLessonProgress(): void
}

/**
 * GoF State Pattern (#14) — State interface.
 * Each concrete state class is stateless and determines both valid transitions
 * and the `PlayerUiPermissions` matrix for its phase.
 */
export interface IPlayerState {
  readonly name: PlayerStateName
  readonly className: string

  getUiPermissions(ctx: IPlayerStateContext): PlayerUiPermissions

  play(ctx: IPlayerStateContext): void
  pause(ctx: IPlayerStateContext): void
  replay(ctx: IPlayerStateContext): void
  onAudioEnded(ctx: IPlayerStateContext): void
  typeInput(ctx: IPlayerStateContext, value: string): void
  submitAnswer(ctx: IPlayerStateContext, result: SentenceScoreResult): void
  skipSentence(ctx: IPlayerStateContext, result: SentenceScoreResult): void
  prevSentence(ctx: IPlayerStateContext): void
  nextSentence(ctx: IPlayerStateContext): void
  retrySentence(ctx: IPlayerStateContext): void
  jumpToSentence(ctx: IPlayerStateContext, index: number): void
  restartLesson(ctx: IPlayerStateContext): void
}
