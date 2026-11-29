import type { ButtonHTMLAttributes } from 'react'
import { ArrowRight, Loader2 } from 'lucide-react'
import { PawStampIcon } from '@/components/cat/CatDoodles'
import { cn } from '@/utils/cn'

type ButtonVariant =
  | 'primary'
  | 'secondary'
  | 'editorial'
  | 'outline'
  | 'ghost'
  | 'danger'
type ButtonSize = 'sm' | 'md' | 'lg'

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant
  size?: ButtonSize
  isLoading?: boolean
  withPaw?: boolean
}

const VARIANT_STYLES: Record<ButtonVariant, string> = {
  primary:
    'border border-ink bg-ink text-paper-soft hover:bg-ink/88 active:scale-[0.98] focus-visible:ring-ginger',
  secondary:
    'border border-ginger-deep bg-ginger text-paper-soft hover:bg-ginger-deep active:scale-[0.98] focus-visible:ring-ink',
  editorial:
    'border-0 bg-transparent px-0 text-ink-muted hover:text-ginger-deep focus-visible:ring-ginger font-mono font-medium',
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

export function Button({
  variant = 'primary',
  size = 'md',
  isLoading = false,
  withPaw = false,
  disabled,
  className,
  children,
  type = 'button',
  ...props
}: ButtonProps) {
  if (variant === 'editorial') {
    return (
      <button
        type={type}
        disabled={disabled || isLoading}
        className={cn(
          'group inline-flex items-center gap-3 font-mono text-xs font-bold uppercase tracking-[0.14em] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-offset-paper disabled:pointer-events-none disabled:opacity-50',
          VARIANT_STYLES.editorial,
          className,
        )}
        {...props}
      >
        <span className="border-b-2 border-ginger pb-0.5">{children}</span>
        <span className="flex h-8 w-8 items-center justify-center rounded-full border border-ink bg-transparent text-ink transition-transform duration-200 group-hover:translate-x-1 group-hover:bg-ink group-hover:text-paper-soft">
          {isLoading ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
          ) : (
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          )}
        </span>
      </button>
    )
  }

  return (
    <button
      type={type}
      disabled={disabled || isLoading}
      className={cn(
        'group inline-flex items-center justify-center rounded-full font-medium transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-offset-paper disabled:pointer-events-none disabled:opacity-50',
        VARIANT_STYLES[variant],
        SIZE_STYLES[size],
        className,
      )}
      {...props}
    >
      {isLoading ? (
        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
      ) : withPaw ? (
        <PawStampIcon
          className="animate-paw-hover h-4 w-4 text-ginger"
          aria-hidden="true"
        />
      ) : null}
      {children}
    </button>
  )
}
