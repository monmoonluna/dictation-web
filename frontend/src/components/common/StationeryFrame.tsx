import type { HTMLAttributes } from 'react'
import { cn } from '@/utils/cn'

export interface StationeryFrameProps extends HTMLAttributes<HTMLDivElement> {
  innerClassName?: string
}

/**
 * Reusable double-bordered warm cotton stationery frame shared across
 * cards, auth forms, and error states on the kraft cardboard desk.
 */
export function StationeryFrame({
  className,
  innerClassName,
  children,
  ...props
}: StationeryFrameProps) {
  return (
    <div
      className={cn(
        'rounded-sm border border-ink/25 bg-paper-soft p-1.5 shadow-[0_4px_14px_-4px_rgba(36,28,21,0.16)]',
        className,
      )}
      {...props}
    >
      <div
        className={cn(
          'relative overflow-hidden rounded-[2px] border border-ink/18',
          innerClassName,
        )}
      >
        {children}
      </div>
    </div>
  )
}
