import { useState } from 'react'
import { Heart, X } from 'lucide-react'
import { HandDrawnArrow } from '@/components/cat/CatDoodles'
import { CAT_DICTATION_TIPS } from '@/config/catAssets'
import { useAppConfigStore } from '@/store/appConfigStore'

/**
 * Playful "BOOP ME" interactive companion inspired by the reference cat stack.
 * Automatically hidden whenever Focus Mode is enabled.
 */
export function CatBoopWidget() {
  const focusMode = useAppConfigStore((state) => state.focusMode)
  const boopCount = useAppConfigStore((state) => state.boopCount)
  const incrementBoop = useAppConfigStore((state) => state.incrementBoop)

  const [isTipOpen, setIsTipOpen] = useState(false)
  const [pulseKey, setPulseKey] = useState(0)

  if (focusMode) {
    return null
  }

  const currentTip =
    CAT_DICTATION_TIPS[boopCount % CAT_DICTATION_TIPS.length] ??
    CAT_DICTATION_TIPS[0]

  const handleBoop = () => {
    incrementBoop()
    setIsTipOpen(true)
    setPulseKey((prev) => prev + 1)
  }

  return (
    <div className="fixed bottom-18 right-5 z-30 flex flex-col items-end gap-2">
      {isTipOpen ? (
        <div
          role="status"
          className="relative w-64 rounded-sm border border-ink/25 bg-paper-soft p-3.5 shadow-[0_8px_20px_-6px_rgba(36,28,21,0.24)]"
        >
          <div className="mb-1 flex items-center justify-between gap-2">
            <span className="font-mono text-[10px] font-bold uppercase tracking-[0.14em] text-ginger">
              // CAT TIP
            </span>
            <button
              type="button"
              onClick={() => setIsTipOpen(false)}
              aria-label="Close cat tip"
              className="rounded p-0.5 text-ink-muted hover:bg-paper-warm hover:text-ink"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
          <p className="text-xs leading-relaxed text-ink">{currentTip}</p>
        </div>
      ) : null}

      <div className="flex items-center gap-2">
        <div className="hidden items-center gap-1 text-right sm:flex">
          <div className="font-mono text-[10px] uppercase leading-tight tracking-wider text-ink-muted">
            <span className="block font-bold text-ginger">PSST...</span>
            <span>STUDY TIP</span>
          </div>
          <HandDrawnArrow className="h-4 w-8 text-ginger" />
        </div>

        <button
          type="button"
          onClick={handleBoop}
          aria-label="Boop the cat for a dictation tip"
          className="group relative flex h-14 w-14 flex-col items-center justify-center rounded-full border-2 border-paper bg-ink text-paper-soft shadow-[0_6px_16px_rgba(31,27,24,0.28)] transition-transform duration-150 hover:scale-105 active:scale-95"
        >
          {pulseKey > 0 ? (
            <span
              key={pulseKey}
              aria-hidden="true"
              className="animate-float-heart pointer-events-none absolute -top-2 right-1 text-ginger"
            >
              <Heart className="h-4 w-4 fill-ginger" />
            </span>
          ) : null}
          <span className="font-mono text-[9px] font-bold leading-none tracking-widest">
            BOOP
          </span>
          <span className="mt-0.5 font-mono text-[9px] font-bold leading-none tracking-widest">
            ME
          </span>
          <Heart
            className="mt-1 h-3 w-3 fill-ginger text-ginger transition-transform group-hover:scale-125"
            aria-hidden="true"
          />
        </button>
      </div>
    </div>
  )
}
