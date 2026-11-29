export const API_MODES = {
  MOCK: 'mock',
  REAL: 'real',
} as const

export type ApiMode = (typeof API_MODES)[keyof typeof API_MODES]

export function trimTrailingSlash(url: string): string {
  return url.replace(/\/+$/, '')
}

export const env = {
  appName: import.meta.env.VITE_APP_NAME || 'Dictation Web',
  appEnv: import.meta.env.VITE_APP_ENV || 'development',
  apiBaseUrl: trimTrailingSlash(
    import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1',
  ),
  wsBaseUrl: trimTrailingSlash(
    import.meta.env.VITE_WS_BASE_URL || 'ws://localhost:8000',
  ),
  defaultApiMode: (import.meta.env.VITE_API_MODE === API_MODES.REAL
    ? API_MODES.REAL
    : API_MODES.MOCK) as ApiMode,
  enableDebug: import.meta.env.VITE_ENABLE_DEBUG !== 'false',
} as const
