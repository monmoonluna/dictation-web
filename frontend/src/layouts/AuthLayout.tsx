import { useEffect } from 'react'
import { Link, Outlet } from 'react-router-dom'
import { AuthBackgroundDoodles } from '@/components/cat/AuthBackgroundDoodles'
import { BrandLogo } from '@/components/cat/BrandLogo'
import { env } from '@/config/env'
import { ROUTES } from '@/routes/paths'
import { useAppConfigStore } from '@/store/appConfigStore'

export function AuthLayout() {
  const pawCursorEnabled = useAppConfigStore((state) => state.pawCursorEnabled)

  useEffect(() => {
    document.documentElement.dataset.pawCursor = pawCursorEnabled ? 'on' : 'off'
  }, [pawCursorEnabled])

  return (
    <div className="relative flex min-h-screen flex-col items-center justify-center px-4 pb-28 pt-10 text-ink sm:pb-20">
      {/* Ambient Ink SVG Doodles (fish, vocab, headphones, yarn, paws) */}
      <AuthBackgroundDoodles />

      {/* Centered Auth Stationery Card */}
      <div className="relative z-10 w-full max-w-md">
        <Outlet />
      </div>

      {/* Oversized Brand Emblem pinned to bottom-left corner */}
      <Link
        to={ROUTES.HOME}
        className="group fixed bottom-5 left-6 z-20 flex items-center gap-3 text-ink sm:bottom-7 sm:left-8"
      >
        <BrandLogo className="h-16 w-16 transition-transform duration-200 group-hover:scale-105 sm:h-20 sm:w-20" />
        <div className="leading-none">
          <span className="block font-display text-4xl font-black uppercase tracking-wide sm:text-5xl">
            {env.appName}
          </span>
          <span className="mt-1 block font-mono text-[10px] uppercase tracking-[0.18em] text-ink-muted sm:text-[11px]">
            CURIOUS BY NATURE
          </span>
        </div>
      </Link>
    </div>
  )
}
