import { PawStampIcon } from '@/components/cat/CatDoodles'
import { cn } from '@/utils/cn'

export interface LoadingStateProps {
  label?: string
  className?: string
}

export function LoadingState({
  label = 'Fetching audio & notes...',
  className,
}: LoadingStateProps) {
  return (
    <div
      role="status"
      aria-live="polite"
      className={cn(
        'flex flex-col items-center justify-center gap-3 py-12 text-ink-muted',
        className,
      )}
    >
      <PawStampIcon className="h-7 w-7 animate-bounce text-ginger" />
      <p className="font-mono text-xs uppercase tracking-widest">{label}</p>
    </div>
  )
}
