import { Fragment, useEffect } from 'react'
import { Link, NavLink, Outlet, useMatch } from 'react-router-dom'
import { LogIn, LogOut, User as UserIcon } from 'lucide-react'
import { BrandLogo } from '@/components/cat/BrandLogo'
import { CatBoopWidget } from '@/components/cat/CatBoopWidget'
import { Button } from '@/components/common/Button'
import { ButtonLink } from '@/components/common/ButtonLink'
import { SettingsDropdown } from '@/components/common/SettingsDropdown'
import { JobTrackerSlot } from '@/components/job/JobTrackerSlot'
import { env } from '@/config/env'
import { MAIN_NAVIGATION } from '@/config/navigation'
import { ROUTES } from '@/routes/paths'
import { authService } from '@/services'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { TOAST_VARIANTS, useToastStore } from '@/store/toastStore'
import { cn } from '@/utils/cn'

export function MainLayout() {
  const pawCursorEnabled = useAppConfigStore((state) => state.pawCursorEnabled)

  const user = useAuthStore((state) => state.user)
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated)
  const pushToast = useToastStore((state) => state.pushToast)

  const matchesLessons = useMatch('/lessons/*') !== null
  const matchesPractice =
    useMatch({ path: ROUTES.PRACTICE_PATTERN, end: true }) !== null
  const isViewportLocked =
    useMatch({ path: ROUTES.LESSONS, end: true }) !== null || matchesPractice
  const isLibraryBranch = matchesLessons || matchesPractice
  const visibleNavigation = MAIN_NAVIGATION.filter(
    (item) =>
      !item.requiredRole ||
      (isAuthenticated && user?.role === item.requiredRole),
  )

  useEffect(() => {
    document.documentElement.dataset.pawCursor = pawCursorEnabled ? 'on' : 'off'
  }, [pawCursorEnabled])

  const handleSignOut = () => {
    authService.logout()
    pushToast({
      title: 'Signed out',
      description: 'Your session has been cleared.',
      variant: TOAST_VARIANTS.INFO,
    })
  }

  return (
    <div
      className={cn(
        'flex flex-col text-ink',
        isViewportLocked ? 'h-dvh overflow-hidden' : 'min-h-screen',
      )}
    >
      {/* Floating Top-Right Controls (Settings Gear + Sign In) */}
      <div className="fixed right-5 top-4 z-40 flex items-center gap-3">
        <SettingsDropdown />

        {isAuthenticated && user ? (
          <div className="flex items-center gap-2">
            <span className="hidden items-center gap-1.5 rounded-full border border-ink/25 bg-paper-soft/95 px-3 py-1 font-mono text-[11px] text-ink backdrop-blur-xs sm:inline-flex">
              <UserIcon
                className="h-3.5 w-3.5 text-ginger"
                aria-hidden="true"
              />
              {user.fullName || user.email}
            </span>
            <Button variant="outline" size="sm" onClick={handleSignOut}>
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="hidden sm:inline">Sign out</span>
            </Button>
          </div>
        ) : (
          <ButtonLink to={ROUTES.LOGIN} variant="primary" size="sm" withPaw>
            <LogIn className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Sign in</span>
          </ButtonLink>
        )}
      </div>

      {/* Main Parchment Content */}
      <main
        className={cn(
          'mx-auto w-full max-w-7xl flex-1 px-4 pt-16 sm:px-6 lg:px-8',
          isViewportLocked
            ? 'flex min-h-0 flex-col overflow-hidden pb-18'
            : 'pb-24',
        )}
      >
        <Outlet />
      </main>

      {/* Fixed Bottom Editorial Bar (Brand + Main Navigation + Audio Indicator) */}
      <div className="fixed inset-x-0 bottom-0 z-30 border-t border-ink/20 bg-paper-warm/85 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6 lg:px-8">
          <div className="flex min-w-0 flex-1 items-center gap-5 overflow-x-auto">
            <Link
              to={ROUTES.HOME}
              className="group flex shrink-0 items-center gap-2 text-ink"
            >
              <BrandLogo className="h-9 w-9 transition-transform duration-200 group-hover:scale-105" />
              <span className="hidden font-display text-2xl font-extrabold uppercase tracking-wide sm:inline">
                {env.appName}
              </span>
            </Link>

            <span
              aria-hidden="true"
              className="hidden h-4 w-px shrink-0 bg-line sm:block"
            />

            <nav
              aria-label="Main navigation"
              className="flex items-center whitespace-nowrap"
            >
              {visibleNavigation.map((item, idx) => (
                <Fragment key={item.id}>
                  {idx > 0 ? (
                    <span
                      aria-hidden="true"
                      className="mx-2 select-none font-mono text-xs text-line sm:mx-3"
                    >
                      |
                    </span>
                  ) : null}
                  <NavLink
                    to={item.to}
                    end={item.end}
                    className={({ isActive }) => {
                      const active =
                        item.id === 'lessons' ? isLibraryBranch : isActive
                      return cn(
                        'px-1.5 py-1 font-mono text-xs uppercase tracking-[0.14em] transition-colors',
                        active
                          ? 'font-bold text-ginger-deep'
                          : 'font-normal text-ink-muted hover:text-ink',
                      )
                    }}
                  >
                    {item.shortLabel}
                  </NavLink>
                </Fragment>
              ))}
            </nav>
          </div>

          <div className="hidden shrink-0 items-center gap-2 font-mono text-[11px] uppercase tracking-[0.14em] text-ink-muted md:flex">
            <span>AUDIO READY</span>
            <span
              aria-hidden="true"
              className="inline-flex items-end gap-0.5 text-ginger"
            >
              <span className="h-2 w-0.5 rounded-full bg-current" />
              <span className="h-3 w-0.5 rounded-full bg-current" />
              <span className="h-1.5 w-0.5 rounded-full bg-current" />
              <span className="h-2.5 w-0.5 rounded-full bg-current" />
            </span>
          </div>
        </div>
      </div>

      <CatBoopWidget />
      <JobTrackerSlot />
    </div>
  )
}
