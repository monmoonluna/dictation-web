import { useEffect, useRef, useState } from 'react'
import { Database, Eye, EyeOff, Radio, Settings } from 'lucide-react'
import { PawStampIcon } from '@/components/cat/CatDoodles'
import { API_MODES, env } from '@/config/env'
import { useAppConfigStore } from '@/store/appConfigStore'
import { TOAST_VARIANTS, useToastStore } from '@/store/toastStore'
import { cn } from '@/utils/cn'

export function SettingsDropdown() {
  const [isOpen, setIsOpen] = useState(false)
  const containerRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)

  const apiMode = useAppConfigStore((state) => state.apiMode)
  const toggleApiMode = useAppConfigStore((state) => state.toggleApiMode)
  const pawCursorEnabled = useAppConfigStore((state) => state.pawCursorEnabled)
  const togglePawCursor = useAppConfigStore((state) => state.togglePawCursor)
  const focusMode = useAppConfigStore((state) => state.focusMode)
  const toggleFocusMode = useAppConfigStore((state) => state.toggleFocusMode)
  const pushToast = useToastStore((state) => state.pushToast)

  useEffect(() => {
    if (!isOpen) {
      return
    }

    const handlePointerDown = (event: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setIsOpen(false)
      }
    }

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setIsOpen(false)
        triggerRef.current?.focus()
      }
    }

    document.addEventListener('mousedown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('mousedown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [isOpen])

  const handleToggleApiMode = () => {
    const nextMode =
      apiMode === API_MODES.MOCK ? API_MODES.REAL : API_MODES.MOCK
    toggleApiMode()
    pushToast({
      title: `Switched to ${nextMode === API_MODES.MOCK ? 'Mock API' : 'Real Backend'} mode`,
      description:
        nextMode === API_MODES.MOCK
          ? 'Using local sample lessons and simulated progress updates.'
          : `Requests will connect to ${env.apiBaseUrl}.`,
      variant: TOAST_VARIANTS.INFO,
    })
  }

  return (
    <div ref={containerRef} className="relative">
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setIsOpen((prev) => !prev)}
        aria-label="Open settings"
        aria-expanded={isOpen}
        aria-haspopup="menu"
        className={cn(
          'inline-flex h-10 w-10 items-center justify-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ginger focus-visible:ring-offset-2 focus-visible:ring-offset-paper',
          isOpen ? 'text-ginger-deep' : 'text-ink hover:text-ginger',
        )}
      >
        <Settings
          className={cn(
            'h-6 w-6 transition-transform duration-200',
            isOpen && 'rotate-45',
          )}
          aria-hidden="true"
        />
      </button>

      {isOpen ? (
        <div
          role="menu"
          aria-label="Studio preferences"
          className="absolute right-0 top-11 z-50 w-64 rounded-sm border border-ink/25 bg-paper-soft p-2.5 shadow-[0_10px_24px_-8px_rgba(36,28,21,0.25)]"
        >
          <p className="px-2 pb-2 pt-1 font-mono text-[10px] font-bold uppercase tracking-[0.16em] text-ginger">
            // STUDIO SETTINGS
          </p>

          <div className="space-y-1">
            {env.enableDebug ? (
              <button
                type="button"
                role="menuitemcheckbox"
                aria-checked={apiMode === API_MODES.MOCK}
                aria-label="Toggle API mode"
                onClick={handleToggleApiMode}
                className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left text-xs transition-colors hover:bg-paper-warm/80"
              >
                <span className="flex items-center gap-2 font-medium text-ink">
                  {apiMode === API_MODES.MOCK ? (
                    <Database
                      className="h-3.5 w-3.5 text-ginger"
                      aria-hidden="true"
                    />
                  ) : (
                    <Radio
                      className="h-3.5 w-3.5 text-moss"
                      aria-hidden="true"
                    />
                  )}
                  <span>Data Source</span>
                </span>
                <span
                  className={cn(
                    'rounded-full border px-2 py-0.5 font-mono text-[10px] font-bold uppercase tracking-wider',
                    apiMode === API_MODES.MOCK
                      ? 'border-ginger/40 bg-ginger/12 text-ginger-deep'
                      : 'border-moss/40 bg-moss/12 text-moss',
                  )}
                >
                  {apiMode === API_MODES.MOCK ? 'Mock Mode' : 'Real API'}
                </span>
              </button>
            ) : null}

            <button
              type="button"
              role="menuitemcheckbox"
              aria-checked={pawCursorEnabled}
              aria-label="Toggle paw cursor"
              onClick={togglePawCursor}
              className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left text-xs transition-colors hover:bg-paper-warm/80"
            >
              <span className="flex items-center gap-2 font-medium text-ink">
                <PawStampIcon className="h-3.5 w-3.5 text-ginger" />
                <span>Paw Cursor</span>
              </span>
              <span
                className={cn(
                  'rounded-full border px-2 py-0.5 font-mono text-[10px] font-bold uppercase tracking-wider',
                  pawCursorEnabled
                    ? 'border-ink bg-ink text-paper-soft'
                    : 'border-line bg-paper text-ink-muted',
                )}
              >
                {pawCursorEnabled ? 'ON' : 'OFF'}
              </span>
            </button>

            <button
              type="button"
              role="menuitemcheckbox"
              aria-checked={focusMode}
              aria-label="Toggle focus mode"
              onClick={toggleFocusMode}
              className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left text-xs transition-colors hover:bg-paper-warm/80"
            >
              <span className="flex items-center gap-2 font-medium text-ink">
                {focusMode ? (
                  <EyeOff
                    className="h-3.5 w-3.5 text-ink"
                    aria-hidden="true"
                  />
                ) : (
                  <Eye
                    className="h-3.5 w-3.5 text-ink-muted"
                    aria-hidden="true"
                  />
                )}
                <span>Focus Mode</span>
              </span>
              <span
                className={cn(
                  'rounded-full border px-2 py-0.5 font-mono text-[10px] font-bold uppercase tracking-wider',
                  focusMode
                    ? 'border-ink bg-ink text-paper-soft'
                    : 'border-line bg-paper text-ink-muted',
                )}
              >
                {focusMode ? 'ON' : 'OFF'}
              </span>
            </button>
          </div>
        </div>
      ) : null}
    </div>
  )
}
