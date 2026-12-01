import {
  Headphones,
  Pause,
  Play,
  RotateCcw,
  SkipBack,
  Volume2,
} from 'lucide-react'
import { Badge } from '@/components/common/Badge'
import { Button } from '@/components/common/Button'
import { Card } from '@/components/common/Card'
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

  return (
    <Card
      commentTag="Audio Segment"
      title={
        totalSentences > 0
          ? `Sentence ${currentIndex + 1} / ${totalSentences}`
          : 'No Sentence Loaded'
      }
      actions={
        <Badge tone={audioKind === 'html_audio' ? 'moss' : 'ginger'}>
          {audioKind === 'html_audio' ? (
            <Headphones className="mr-1.5 h-3 w-3" aria-hidden="true" />
          ) : (
            <Volume2 className="mr-1.5 h-3 w-3" aria-hidden="true" />
          )}
          {audioKind === 'html_audio' ? 'Studio Audio' : 'Speech Synth'}
        </Badge>
      }
    >
      <div className="space-y-4">
        {/* Segment timeline & progress bar */}
        <div className="space-y-2 rounded-sm border border-ink/20 bg-paper/70 px-4 py-3">
          <div className="flex items-center justify-between font-mono text-xs text-ink-muted">
            <span>{startLabel}</span>
            <span className="font-semibold text-ink">
              {clampedElapsed.toFixed(1)}s / {safeDuration.toFixed(1)}s
            </span>
            <span>{endLabel}</span>
          </div>

          <div
            role="progressbar"
            aria-label="Sentence audio progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={progressPercent}
            className="h-2.5 w-full overflow-hidden rounded-full border border-ink/25 bg-paper-warm"
          >
            <div
              className="h-full rounded-full bg-ginger transition-[width] duration-150"
              style={{ width: `${progressPercent}%` }}
            />
          </div>
        </div>

        {/* Transport buttons & playback speed pills */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={!permissions.canPrevSentence}
              onClick={onPrevSentence}
              aria-label="Previous sentence"
            >
              <SkipBack className="h-4 w-4" aria-hidden="true" />
              <span>Prev</span>
            </Button>

            <Button
              variant="primary"
              size="sm"
              disabled={!permissions.canPlay}
              onClick={onPlay}
              aria-label="Play sentence"
            >
              <Play className="h-4 w-4" aria-hidden="true" />
              <span>Play</span>
            </Button>

            <Button
              variant="secondary"
              size="sm"
              disabled={!permissions.canPause}
              onClick={onPause}
              aria-label="Pause playback"
            >
              <Pause className="h-4 w-4" aria-hidden="true" />
              <span>Pause</span>
            </Button>

            <Button
              variant="outline"
              size="sm"
              disabled={!permissions.canReplay}
              onClick={onReplay}
              aria-label="Replay sentence"
            >
              <RotateCcw className="h-4 w-4" aria-hidden="true" />
              <span>Replay</span>
            </Button>
          </div>

          <div
            role="group"
            aria-label="Playback speed"
            className="flex flex-wrap items-center gap-1 rounded-full border border-ink/25 bg-paper-warm/70 p-1"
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
                    'rounded-full px-2.5 py-1 font-mono text-xs font-bold transition-colors',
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
    </Card>
  )
}
