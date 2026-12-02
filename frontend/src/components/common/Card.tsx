import type { HTMLAttributes, ReactNode } from 'react'
import { Heart, Sparkles } from 'lucide-react'
import { PawStampIcon } from '@/components/cat/CatDoodles'
import { StationeryFrame } from '@/components/common/StationeryFrame'
import { cn } from '@/utils/cn'

type CornerPinKind = 'heart' | 'paw' | 'spark'
type CardVariant = 'stationery' | 'note'

export interface CardProps extends HTMLAttributes<HTMLDivElement> {
  variant?: CardVariant
  title?: string
  titleAlign?: 'left' | 'right'
  description?: string
  commentTag?: string
  cornerPin?: CornerPinKind
  actions?: ReactNode
}

function CornerPinIcon({ kind }: { kind: CornerPinKind }) {
  if (kind === 'paw') {
    return <PawStampIcon className="h-3.5 w-3.5 text-ginger" />
  }
  if (kind === 'spark') {
    return <Sparkles className="h-3.5 w-3.5 text-ginger" aria-hidden="true" />
  }
  return (
    <Heart
      className="h-3.5 w-3.5 fill-ginger text-ginger"
      aria-hidden="true"
    />
  )
}

export function Card({
  variant = 'stationery',
  title,
  titleAlign = 'left',
  description,
  commentTag,
  cornerPin,
  actions,
  className,
  children,
  ...props
}: CardProps) {
  const isRightAligned = titleAlign === 'right'
  const hasHeaderCopy = Boolean(commentTag || title || description)
  const headerContent =
    hasHeaderCopy || actions ? (
      <header
        className={cn(
          'mb-4 flex flex-wrap items-start gap-3',
          isRightAligned
            ? actions
              ? 'flex-row-reverse justify-between text-right'
              : 'justify-end text-right'
            : 'justify-between',
        )}
      >
        {hasHeaderCopy ? (
          <div className={cn(isRightAligned && !actions && 'ml-auto')}>
            {commentTag ? (
              <p className="mb-1 font-mono text-[11px] font-bold uppercase tracking-[0.14em] text-ginger">
                {commentTag}
              </p>
            ) : null}
            {title ? (
              <h2 className="font-display text-2xl font-bold uppercase tracking-wide text-ink">
                {title}
              </h2>
            ) : null}
            {description ? (
              <p className="mt-1 text-sm text-ink-muted">{description}</p>
            ) : null}
          </div>
        ) : null}
        {actions ? <div className="flex items-center gap-2">{actions}</div> : null}
      </header>
    ) : null

  const pinElement = cornerPin ? (
    <span
      aria-hidden="true"
      className="absolute -right-2.5 -top-2.5 z-20 flex h-7 w-7 items-center justify-center rounded-full border-2 border-paper bg-ink"
    >
      <CornerPinIcon kind={cornerPin} />
    </span>
  ) : null

  if (variant === 'note') {
    return (
      <section
        className={cn(
          'relative rounded-md border border-ink/25 bg-paper-soft/90 p-5',
          className,
        )}
        {...props}
      >
        {pinElement}
        {headerContent}
        {children}
      </section>
    )
  }

  return (
    <section className="relative" {...props}>
      {pinElement}
      <StationeryFrame className={className} innerClassName="p-5">
        {headerContent}
        {children}
      </StationeryFrame>
    </section>
  )
}
