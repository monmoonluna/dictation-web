import { useState } from 'react'
import { CatLineIcon } from '@/components/cat/CatDoodles'
import { CAT_ASSETS } from '@/config/catAssets'
import { cn } from '@/utils/cn'

export interface BrandLogoProps {
  src?: string
  className?: string
}

/**
 * Renders `cat-logo.png` in monochrome espresso ink tone using multiply blending
 * so white areas blend cleanly into the kraft cardboard while outlines, eyes,
 * headphones, and the `:3` laptop remain crisp dark ink.
 */
export function BrandLogo({
  src = CAT_ASSETS.logo,
  className,
}: BrandLogoProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null)
  const hasFailed = failedSrc === src

  if (hasFailed) {
    return <CatLineIcon className={cn('shrink-0 text-ink', className)} />
  }

  return (
    <img
      src={src}
      alt=""
      aria-hidden="true"
      onError={() => setFailedSrc(src)}
      className={cn(
        'shrink-0 select-none object-contain mix-blend-multiply grayscale sepia-[30%] contrast-[1.55] brightness-[0.78]',
        className,
      )}
    />
  )
}
