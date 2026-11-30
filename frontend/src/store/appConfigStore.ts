import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import { API_MODES, env, type ApiMode } from '@/config/env'
import { UI_LANGUAGES, type UiLanguage } from '@/types'

interface AppConfigState {
  apiMode: ApiMode
  defaultPlaybackSpeed: number
  uiLanguage: UiLanguage
  pawCursorEnabled: boolean
  focusMode: boolean
  boopCount: number
  setApiMode: (mode: ApiMode) => void
  toggleApiMode: () => void
  setDefaultPlaybackSpeed: (speed: number) => void
  setUiLanguage: (language: UiLanguage) => void
  togglePawCursor: () => void
  toggleFocusMode: () => void
  incrementBoop: () => void
  resetConfig: () => void
}

const INITIAL_CONFIG = {
  apiMode: env.defaultApiMode,
  defaultPlaybackSpeed: 1.0,
  uiLanguage: UI_LANGUAGES.EN,
  pawCursorEnabled: true,
  focusMode: false,
  boopCount: 0,
}

export const useAppConfigStore = create<AppConfigState>()(
  persist(
    (set) => ({
      ...INITIAL_CONFIG,
      setApiMode: (mode) => set({ apiMode: mode }),
      toggleApiMode: () =>
        set((state) => ({
          apiMode:
            state.apiMode === API_MODES.MOCK ? API_MODES.REAL : API_MODES.MOCK,
        })),
      setDefaultPlaybackSpeed: (speed) => set({ defaultPlaybackSpeed: speed }),
      setUiLanguage: (language) => set({ uiLanguage: language }),
      togglePawCursor: () =>
        set((state) => ({ pawCursorEnabled: !state.pawCursorEnabled })),
      toggleFocusMode: () =>
        set((state) => ({ focusMode: !state.focusMode })),
      incrementBoop: () =>
        set((state) => ({ boopCount: state.boopCount + 1 })),
      resetConfig: () => set({ ...INITIAL_CONFIG }),
    }),
    {
      name: 'dictation-web-app-config',
      version: 1,
      /**
       * Exclude `apiMode` from persistence so deployment changes to
       * `VITE_API_MODE` always take effect on reload instead of being shadowed
       * by a stale localStorage value.
       */
      partialize: (state) => ({
        defaultPlaybackSpeed: state.defaultPlaybackSpeed,
        uiLanguage: state.uiLanguage,
        pawCursorEnabled: state.pawCursorEnabled,
        focusMode: state.focusMode,
        boopCount: state.boopCount,
      }),
    },
  ),
)
