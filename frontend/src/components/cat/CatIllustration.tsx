import { useState } from 'react'
import { CatLineIcon } from '@/components/cat/CatDoodles'
import { cn } from '@/utils/cn'

export interface CatIllustrationProps {
  src: string
  alt: string
  blendMode?: 'multiply' | 'normal'
  className?: string
  imgClassName?: string
}

/**
 * Renders a cat illustration/photo from `public/cats/` with optional
 * parchment multiply blending and a graceful hand-drawn SVG fallback.
 * Tracks failure per `src` so changing `src` automatically retries the new image.
 */
export function CatIllustration({
  src,
  alt,
  blendMode = 'multiply',
  className,
  imgClassName,
}: CatIllustrationProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null)
  const hasFailed = failedSrc === src

  if (hasFailed) {
    return (
      <div
        role="img"
        aria-label={alt}
        className={cn(
          'flex flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-ink/25 bg-paper-warm/50 p-6 text-ink-muted',
          className,
        )}
      >
        <CatLineIcon className="h-14 w-14 text-ginger" />
        <span className="font-mono text-[11px] uppercase tracking-widest">
          {alt}
        </span>
      </div>
    )
  }

  return (
    <div className={cn('relative select-none', className)}>
      <img
        src={src}
        alt={alt}
        loading="lazy"
        onError={() => setFailedSrc(src)}
        className={cn(
          'h-full w-full object-contain',
          blendMode === 'multiply' && 'mix-blend-multiply',
          imgClassName,
        )}
      />
    </div>
  )
}
