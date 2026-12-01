import { cn } from '@/utils/cn'

export type ButtonVariant =
  | 'primary'
  | 'secondary'
  | 'editorial'
  | 'outline'
  | 'ghost'
  | 'danger'

export type ButtonSize = 'sm' | 'md' | 'lg'

const VARIANT_STYLES: Record<ButtonVariant, string> = {
  primary:
    'border border-ink bg-ink text-paper-soft hover:bg-ink/88 active:scale-[0.98] focus-visible:ring-ginger',
  secondary:
    'border border-ginger-deep bg-ginger text-paper-soft hover:bg-ginger-deep active:scale-[0.98] focus-visible:ring-ink',
  editorial:
    'border-0 bg-transparent px-0 text-ink hover:text-ginger-deep focus-visible:ring-ginger',
  outline:
    'border border-ink/35 bg-paper-soft text-ink hover:border-ink hover:bg-paper-warm/70 active:scale-[0.98] focus-visible:ring-ginger',
  ghost:
    'text-ink-muted hover:bg-paper-warm/80 hover:text-ink active:scale-[0.98] focus-visible:ring-ink/40',
  danger:
    'border border-brick bg-brick text-paper-soft hover:bg-brick/90 active:scale-[0.98] focus-visible:ring-brick',
}

const SIZE_STYLES: Record<ButtonSize, string> = {
  sm: 'h-8.5 px-4 text-xs gap-1.5',
  md: 'h-10 px-5 text-sm gap-2',
  lg: 'h-11 px-6 text-sm gap-2.5',
}

export function getButtonClassName(
  variant: ButtonVariant = 'primary',
  size: ButtonSize = 'md',
  className?: string,
): string {
  if (variant === 'editorial') {
    return cn(
      'group inline-flex items-center gap-3 font-mono text-xs font-bold uppercase tracking-[0.14em] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-offset-paper disabled:pointer-events-none disabled:opacity-50',
      VARIANT_STYLES.editorial,
      className,
    )
  }

  return cn(
    'group inline-flex items-center justify-center rounded-full font-medium transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-offset-paper disabled:pointer-events-none disabled:opacity-50',
    VARIANT_STYLES[variant],
    SIZE_STYLES[size],
    className,
  )
}
