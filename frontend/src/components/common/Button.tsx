import type { ButtonHTMLAttributes, Ref } from 'react'
import { ArrowRight, Loader2 } from 'lucide-react'
import { PawStampIcon } from '@/components/cat/CatDoodles'
import {
  getButtonClassName,
  type ButtonSize,
  type ButtonVariant,
} from './buttonStyles'

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  ref?: Ref<HTMLButtonElement>
  variant?: ButtonVariant
  size?: ButtonSize
  isLoading?: boolean
  withPaw?: boolean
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
        className={getButtonClassName(variant, size, className)}
        {...props}
      >
        <span className="border-b-2 border-ginger pb-0.5">{children}</span>
        <span className="flex h-8 w-8 items-center justify-center rounded-full border border-ink bg-paper-soft text-ink transition-transform duration-200 group-hover:translate-x-1 group-hover:bg-ink group-hover:text-paper-soft">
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
      className={getButtonClassName(variant, size, className)}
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
