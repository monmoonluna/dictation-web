import {
  Headphones,
  Pause,
  Play,
  RotateCcw,
  SkipBack,
  Volume2,
} from 'lucide-react'
import { Button } from '@/components/common/Button'
import type { AudioEngineKind } from '@/features/practice/audioEngine'
import type { PlayerUiPermissions, PracticeSentence } from '@/patterns/state'
import { PLAYBACK_SPEEDS, type PlaybackSpeed } from '@/types'
import { cn } from '@/utils/cn'
import { formatTimestamp } from '@/utils/format'

export interface AudioSegmentControllerProps {
  sentence: PracticeSentence | null
  currentIndex: number
  totalSentences: number
  elapsedSeconds: number
  segmentDurationSeconds: number
  playbackSpeed: PlaybackSpeed
  audioKind: AudioEngineKind
  permissions: PlayerUiPermissions
  isSessionSyncing?: boolean
  onPlay: () => void
  onPause: () => void
  onReplay: () => void
  onPrevSentence: () => void
  onSpeedChange: (speed: PlaybackSpeed) => void
}

function formatSpeedLabel(speed: PlaybackSpeed): string {
  const decimals = speed === 0.75 || speed === 1.25 ? 2 : 1
  return `${speed.toFixed(decimals)}x`
}

export function AudioSegmentController({
  sentence,
  currentIndex,
  totalSentences,
  elapsedSeconds,
  segmentDurationSeconds,
  playbackSpeed,
  audioKind,
  permissions,
  isSessionSyncing = false,
  onPlay,
  onPause,
  onReplay,
  onPrevSentence,
  onSpeedChange,
}: AudioSegmentControllerProps) {
  const safeDuration = Math.max(0.25, segmentDurationSeconds)
  const clampedElapsed = Math.max(0, Math.min(safeDuration, elapsedSeconds))
  const progressPercent = Math.round((clampedElapsed / safeDuration) * 100)

  const startLabel = sentence ? formatTimestamp(sentence.startSeconds) : '00:00'
  const endLabel = sentence ? formatTimestamp(sentence.endSeconds) : '00:00'
  const isPauseAction = permissions.canPause
  const canTogglePlayback = isPauseAction || permissions.canPlay

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col items-center gap-3">
      {/* Frameless centered audio timeline */}
      <div
        data-testid="practice-audio-section"
        className="w-full max-w-xl space-y-1.5 text-center"
      >
        <div className="flex items-center justify-between font-mono text-[11px] text-ink-muted">
          <span>{startLabel}</span>
          <span className="inline-flex items-center gap-1.5 font-semibold text-ink">
            {audioKind === 'html_audio' ? (
              <Headphones className="h-3 w-3 text-moss" aria-hidden="true" />
            ) : (
              <Volume2 className="h-3 w-3 text-ginger" aria-hidden="true" />
            )}
            <span>
              {totalSentences > 0
                ? `Sentence ${currentIndex + 1} / ${totalSentences}`
                : 'No Sentence Loaded'}
            </span>
            <span className="text-ink-muted">·</span>
            <span>
              {clampedElapsed.toFixed(1)}s / {safeDuration.toFixed(1)}s
            </span>
          </span>
          <span>{endLabel}</span>
        </div>

        <div
          role="progressbar"
          aria-label="Sentence audio progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={progressPercent}
          className="h-1.5 w-full overflow-hidden rounded-full bg-paper-warm"
        >
          <div
            className="h-full rounded-full bg-ginger transition-[width] duration-150"
            style={{ width: `${progressPercent}%` }}
          />
        </div>
      </div>

      {/* Single compact horizontal row: transport buttons + speed pills */}
      <div
        data-testid="practice-controls-section"
        className="flex flex-wrap items-center justify-center gap-2 sm:flex-nowrap"
      >
        <div className="flex items-center gap-1.5">
          <Button
            variant="outline"
            size="sm"
            disabled={!permissions.canPrevSentence || isSessionSyncing}
            onClick={onPrevSentence}
            aria-label="Previous sentence"
            className="h-7 gap-1 px-2.5 text-[11px]"
          >
            <SkipBack className="h-3 w-3" aria-hidden="true" />
            <span>Prev</span>
          </Button>

          <Button
            variant={isPauseAction ? 'secondary' : 'primary'}
            size="sm"
            disabled={!canTogglePlayback || isSessionSyncing}
            onClick={isPauseAction ? onPause : onPlay}
            aria-label={isPauseAction ? 'Pause playback' : 'Play sentence'}
            className="h-7 min-w-[4.5rem] gap-1 px-2.5 text-[11px]"
          >
            {isPauseAction ? (
              <>
                <Pause className="h-3 w-3" aria-hidden="true" />
                <span>Pause</span>
              </>
            ) : (
              <>
                <Play className="h-3 w-3" aria-hidden="true" />
                <span>Play</span>
              </>
            )}
          </Button>

          <Button
            variant="outline"
            size="sm"
            disabled={!permissions.canReplay || isSessionSyncing}
            onClick={onReplay}
            aria-label="Replay sentence"
            className="h-7 gap-1 px-2.5 text-[11px]"
          >
            <RotateCcw className="h-3 w-3" aria-hidden="true" />
            <span>Replay</span>
          </Button>
        </div>

        <span
          aria-hidden="true"
          className="hidden h-4 w-px shrink-0 bg-line/70 sm:inline-block"
        />

        <div
          role="group"
          aria-label="Playback speed"
          className="inline-flex shrink-0 items-center gap-0.5 rounded-full border border-ink/20 bg-paper-warm/60 p-0.5"
        >
          {PLAYBACK_SPEEDS.map((speed) => {
            const isSelected = playbackSpeed === speed
            return (
              <button
                key={speed}
                type="button"
                aria-pressed={isSelected}
                onClick={() => onSpeedChange(speed)}
                className={cn(
                  'rounded-full px-2 py-0.5 font-mono text-[11px] font-bold transition-colors',
                  isSelected
                    ? 'bg-ink text-paper-soft'
                    : 'text-ink-muted hover:bg-paper-soft hover:text-ink',
                )}
              >
                {formatSpeedLabel(speed)}
              </button>
            )
          })}
        </div>
      </div>
    </div>
  )
}
