import type { HTMLAttributes } from 'react'
import { cn } from '@/utils/cn'

type BadgeTone = 'neutral' | 'ginger' | 'ink' | 'moss' | 'ochre' | 'brick'

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  tone?: BadgeTone
}

const TONE_STYLES: Record<BadgeTone, string> = {
  neutral: 'border-ink/20 bg-paper-warm/80 text-ink-muted',
  ginger: 'border-ginger/40 bg-ginger/12 text-ginger-deep',
  ink: 'border-ink bg-ink text-paper-soft',
  moss: 'border-moss/35 bg-moss/12 text-moss',
  ochre: 'border-ochre/40 bg-ochre/14 text-ink',
  brick: 'border-brick/35 bg-brick/12 text-brick',
}

export function Badge({
  tone = 'neutral',
  className,
  children,
  ...props
}: BadgeProps) {
  return (
    <span
      className={cn(
        'inline-flex items-center rounded-full border px-2.5 py-0.5 font-mono text-[11px] font-bold uppercase tracking-wider',
        TONE_STYLES[tone],
        className,
      )}
      {...props}
    >
      {children}
    </span>
  )
}
