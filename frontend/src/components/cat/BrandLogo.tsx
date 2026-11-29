import { useState } from 'react'
import { CatLineIcon } from '@/components/cat/CatDoodles'
import { CAT_ASSETS } from '@/config/catAssets'
import { cn } from '@/utils/cn'

export interface BrandLogoProps {
  className?: string
}

/**
 * Renders `cat-logo.png` in monochrome espresso ink tone using multiply blending
 * so white areas blend cleanly into the kraft cardboard while outlines, eyes,
 * headphones, and the `:3` laptop remain crisp dark ink.
 */
export function BrandLogo({ className }: BrandLogoProps) {
  const [hasFailed, setHasFailed] = useState(false)

  if (hasFailed) {
    return <CatLineIcon className={cn('shrink-0 text-ink', className)} />
  }

  return (
    <img
      src={CAT_ASSETS.logo}
      alt=""
      aria-hidden="true"
      onError={() => setHasFailed(true)}
      className={cn(
        'shrink-0 select-none object-contain mix-blend-multiply grayscale sepia-[30%] contrast-[1.55] brightness-[0.78]',
        className,
      )}
    />
  )
}
