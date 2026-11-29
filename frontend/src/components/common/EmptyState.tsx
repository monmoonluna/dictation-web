import type { ReactNode } from 'react'
import { CatIllustration } from '@/components/cat/CatIllustration'
import { CAT_ASSETS } from '@/config/catAssets'
import { cn } from '@/utils/cn'

export interface EmptyStateProps {
  icon?: ReactNode
  illustrationSrc?: string
  illustrationAlt?: string
  title: string
  description: string
  action?: ReactNode
  className?: string
}

export function EmptyState({
  icon,
  illustrationSrc = CAT_ASSETS.sleeping,
  illustrationAlt = 'Sleeping cat illustration',
  title,
  description,
  action,
  className,
}: EmptyStateProps) {
  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center rounded-sm border border-dashed border-ink/25 bg-paper/60 px-6 py-10 text-center',
        className,
      )}
    >
      {icon ? (
        <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full border border-ink/25 bg-paper-soft text-ginger">
          {icon}
        </div>
      ) : (
        <CatIllustration
          src={illustrationSrc}
          alt={illustrationAlt}
          className="mb-3 h-32 w-44"
        />
      )}
      <h3 className="font-display text-2xl font-bold uppercase tracking-wide text-ink">
        {title}
      </h3>
      <p className="mt-1.5 max-w-md text-sm text-ink-muted">{description}</p>
      {action ? <div className="mt-5">{action}</div> : null}
    </div>
  )
}
