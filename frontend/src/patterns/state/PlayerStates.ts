import type { SentenceScoreResult } from '@/types'
import {
  PLAYER_STATES,
  type IPlayerState,
  type IPlayerStateContext,
  type PlayerStateName,
  type PlayerUiPermissions,
} from './IPlayerState'

/**
 * Baseline all-false permissions helper.
 * Each concrete state class only needs to override the permissions it enables.
 */
export const DEFAULT_PERMISSIONS: Readonly<PlayerUiPermissions> = {
  canPlay: false,
  canPause: false,
  canReplay: false,
  canTypeInput: false,
  canSubmit: false,
  canUseHint: false,
  canSkip: false,
  canPrevSentence: false,
  canNextSentence: false,
  canRetrySentence: false,
  canRestartLesson: false,
  showFeedbackDiff: false,
  showLessonSummary: false,
}

/** Maximum number of progressive hints allowed per sentence (levels 1, 2, 3). */
export const MAX_HINTS_PER_SENTENCE = 3

/**
 * Base class with default no-op handlers so each concrete GoF State class
 * overrides only the transitions valid in its phase.
 */
abstract class BasePlayerState implements IPlayerState {
  public abstract readonly name: PlayerStateName
  public abstract readonly className: string

  public abstract getUiPermissions(
    ctx: IPlayerStateContext,
  ): PlayerUiPermissions

  public play(_ctx: IPlayerStateContext): void {
    void _ctx
  }
  public pause(_ctx: IPlayerStateContext): void {
    void _ctx
  }
  public replay(_ctx: IPlayerStateContext): void {
    void _ctx
  }
  public onAudioEnded(_ctx: IPlayerStateContext): void {
    void _ctx
  }
  public typeInput(_ctx: IPlayerStateContext, _value: string): void {
    void _ctx
    void _value
  }
  public submitAnswer(
    _ctx: IPlayerStateContext,
    _result: SentenceScoreResult,
  ): void {
    void _ctx
    void _result
  }
  public skipSentence(
    _ctx: IPlayerStateContext,
    _result: SentenceScoreResult,
  ): void {
    void _ctx
    void _result
  }
  public prevSentence(_ctx: IPlayerStateContext): void {
    void _ctx
  }
  public nextSentence(_ctx: IPlayerStateContext): void {
    void _ctx
  }
  public retrySentence(_ctx: IPlayerStateContext): void {
    void _ctx
  }
  public jumpToSentence(_ctx: IPlayerStateContext, _index: number): void {
    void _ctx
    void _index
  }
  public restartLesson(_ctx: IPlayerStateContext): void {
    void _ctx
  }
}

/**
 * Concrete GoF State classes for Design Pattern #14 (`PlayerStateMachine`).
 * Each class is stateless and determines valid transitions and `PlayerUiPermissions`.
 */

export class IdleState extends BasePlayerState {
  public readonly name = PLAYER_STATES.IDLE
  public readonly className = 'IdleState'

  public getUiPermissions(ctx: IPlayerStateContext): PlayerUiPermissions {
    const permissions: PlayerUiPermissions = { ...DEFAULT_PERMISSIONS }

    permissions.canPlay = ctx.hasSentences()
    permissions.canPrevSentence = ctx.hasPreviousSentence()

    return permissions
  }
  public play(ctx: IPlayerStateContext): void {
    if (ctx.hasSentences()) {
      ctx.transitionTo(playingSentenceState)
    }
  }
  public prevSentence(ctx: IPlayerStateContext): void {
    if (ctx.hasPreviousSentence()) {
      ctx.retreatSentenceIndex()
    }
  }
  public jumpToSentence(ctx: IPlayerStateContext, index: number): void {
    ctx.setSentenceIndex(index)
  }
}

export class PlayingSentenceState extends BasePlayerState {
  public readonly name = PLAYER_STATES.PLAYING_SENTENCE
  public readonly className = 'PlayingSentenceState'

  public getUiPermissions(ctx: IPlayerStateContext): PlayerUiPermissions {
    const permissions: PlayerUiPermissions = { ...DEFAULT_PERMISSIONS }

    permissions.canPause = true
    permissions.canReplay = true
    permissions.canTypeInput = true
    permissions.canPrevSentence = ctx.hasPreviousSentence()

    return permissions
  }
  public pause(ctx: IPlayerStateContext): void {
    ctx.transitionTo(waitingInputState)
  }
  public onAudioEnded(ctx: IPlayerStateContext): void {
    ctx.transitionTo(waitingInputState)
  }
  public replay(ctx: IPlayerStateContext): void {
    ctx.incrementReplayNonce()
  }
  public typeInput(ctx: IPlayerStateContext, value: string): void {
    ctx.updateCurrentInput(value)
  }
  public prevSentence(ctx: IPlayerStateContext): void {
    if (ctx.hasPreviousSentence()) {
      ctx.retreatSentenceIndex()
      ctx.incrementReplayNonce()
    }
  }
  public jumpToSentence(ctx: IPlayerStateContext, index: number): void {
    if (ctx.setSentenceIndex(index)) {
      ctx.transitionTo(idleState)
    }
  }
}

export class WaitingInputState extends BasePlayerState {
  public readonly name = PLAYER_STATES.WAITING_INPUT
  public readonly className = 'WaitingInputState'

  public getUiPermissions(ctx: IPlayerStateContext): PlayerUiPermissions {
    const permissions: PlayerUiPermissions = { ...DEFAULT_PERMISSIONS }

    permissions.canPlay = true
    permissions.canReplay = true
    permissions.canTypeInput = true
    permissions.canSubmit = ctx.getCurrentInput().trim().length > 0
    permissions.canUseHint = ctx.getHintsUsedForCurrent() < MAX_HINTS_PER_SENTENCE
    permissions.canSkip = true
    permissions.canPrevSentence = ctx.hasPreviousSentence()

    return permissions
  }
  public play(ctx: IPlayerStateContext): void {
    ctx.incrementReplayNonce()
    ctx.transitionTo(playingSentenceState)
  }
  public replay(ctx: IPlayerStateContext): void {
    ctx.incrementReplayNonce()
    ctx.transitionTo(playingSentenceState)
  }
  public typeInput(ctx: IPlayerStateContext, value: string): void {
    ctx.updateCurrentInput(value)
  }
  public submitAnswer(ctx: IPlayerStateContext, result: SentenceScoreResult): void {
    if (ctx.getCurrentInput().trim().length === 0) {
      return
    }
    ctx.recordSentenceResult(result)
    ctx.transitionTo(reviewingState)
  }
  public skipSentence(ctx: IPlayerStateContext, result: SentenceScoreResult): void {
    ctx.recordSentenceResult(result)
    ctx.transitionTo(reviewingState)
  }
  public prevSentence(ctx: IPlayerStateContext): void {
    if (ctx.hasPreviousSentence()) {
      ctx.retreatSentenceIndex()
      ctx.incrementReplayNonce()
      ctx.transitionTo(playingSentenceState)
    }
  }
  public jumpToSentence(ctx: IPlayerStateContext, index: number): void {
    if (ctx.setSentenceIndex(index)) {
      ctx.transitionTo(idleState)
    }
  }
}

export class ReviewingState extends BasePlayerState {
  public readonly name = PLAYER_STATES.REVIEWING
  public readonly className = 'ReviewingState'

  public getUiPermissions(ctx: IPlayerStateContext): PlayerUiPermissions {
    const permissions: PlayerUiPermissions = { ...DEFAULT_PERMISSIONS }

    permissions.canReplay = false
    permissions.canPrevSentence = ctx.hasPreviousSentence()
    permissions.canNextSentence = true
    permissions.canRetrySentence = true
    permissions.showFeedbackDiff = true

    return permissions
  }

  public nextSentence(ctx: IPlayerStateContext): void {
    if (ctx.hasNextSentence()) {
      ctx.advanceSentenceIndex()
      ctx.incrementReplayNonce()
      ctx.transitionTo(playingSentenceState)
    } else {
      ctx.transitionTo(finishedState)
    }
  }
  public retrySentence(ctx: IPlayerStateContext): void {
    ctx.clearCurrentResult()
    ctx.transitionTo(waitingInputState)
  }
  public prevSentence(ctx: IPlayerStateContext): void {
    if (ctx.hasPreviousSentence()) {
      ctx.retreatSentenceIndex()
      ctx.incrementReplayNonce()
      ctx.transitionTo(playingSentenceState)
    }
  }
  public jumpToSentence(ctx: IPlayerStateContext, index: number): void {
    if (ctx.setSentenceIndex(index)) {
      ctx.transitionTo(idleState)
    }
  }
}

export class FinishedState extends BasePlayerState {
  public readonly name = PLAYER_STATES.FINISHED
  public readonly className = 'FinishedState'

  public getUiPermissions(ctx: IPlayerStateContext): PlayerUiPermissions {
    const permissions: PlayerUiPermissions = { ...DEFAULT_PERMISSIONS }

    permissions.canRestartLesson = ctx.hasSentences()
    permissions.showLessonSummary = true

    return permissions
  }

  public restartLesson(ctx: IPlayerStateContext): void {
    if (ctx.hasSentences()) {
      ctx.resetLessonProgress()
      ctx.transitionTo(idleState)
    }
  }
}

export const idleState: IPlayerState = new IdleState()
export const playingSentenceState: IPlayerState = new PlayingSentenceState()
export const waitingInputState: IPlayerState = new WaitingInputState()
export const reviewingState: IPlayerState = new ReviewingState()
export const finishedState: IPlayerState = new FinishedState()
