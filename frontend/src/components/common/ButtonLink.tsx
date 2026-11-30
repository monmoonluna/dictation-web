import { Link, type LinkProps } from 'react-router-dom'
import { ArrowRight } from 'lucide-react'
import { PawStampIcon } from '@/components/cat/CatDoodles'
import {
  getButtonClassName,
  type ButtonSize,
  type ButtonVariant,
} from './buttonStyles'

export interface ButtonLinkProps extends LinkProps {
  variant?: ButtonVariant
  size?: ButtonSize
  withPaw?: boolean
}

/**
 * Navigation anchor styled identically to `Button`, avoiding invalid nested
 * `<a><button></a>` markup and duplicate keyboard focus stops.
 */
export function ButtonLink({
  variant = 'primary',
  size = 'md',
  withPaw = false,
  className,
  children,
  ...props
}: ButtonLinkProps) {
  if (variant === 'editorial') {
    return (
      <Link className={getButtonClassName(variant, size, className)} {...props}>
        <span className="border-b-2 border-ginger pb-0.5">{children}</span>
        <span className="flex h-8 w-8 items-center justify-center rounded-full border border-ink bg-paper-soft text-ink transition-transform duration-200 group-hover:translate-x-1 group-hover:bg-ink group-hover:text-paper-soft">
          <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
        </span>
      </Link>
    )
  }

  return (
    <Link className={getButtonClassName(variant, size, className)} {...props}>
      {withPaw ? (
        <PawStampIcon
          className="animate-paw-hover h-4 w-4 text-ginger"
          aria-hidden="true"
        />
      ) : null}
      {children}
    </Link>
  )
}
