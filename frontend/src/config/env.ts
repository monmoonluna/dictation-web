export const API_MODES = {
  MOCK: 'mock',
  REAL: 'real',
} as const

export type ApiMode = (typeof API_MODES)[keyof typeof API_MODES]

export function trimTrailingSlash(url: string): string {
  return url.replace(/\/+$/, '')
}

export function resolveAppEnv(
  rawAppEnv: string | undefined,
  isProdBuild: boolean,
): string {
  if (rawAppEnv && rawAppEnv.trim().length > 0) {
    return rawAppEnv.trim()
  }
  return isProdBuild ? 'production' : 'development'
}

export function resolveEnableDebug(
  rawDebug: string | undefined,
  appEnv: string,
): boolean {
  if (rawDebug === 'true') {
    return true
  }
  if (rawDebug === 'false') {
    return false
  }
  return appEnv !== 'production'
}

export function resolveDefaultApiMode(
  rawMode: string | undefined,
  _appEnv?: string,
): ApiMode {
  void _appEnv
  if (rawMode === API_MODES.REAL) {
    return API_MODES.REAL
  }
  if (rawMode === API_MODES.MOCK) {
    return API_MODES.MOCK
  }
  // Keep MOCK as the default fallback until the backend registers an /admin
  // router in api_router (/stats is registered); deployments can set
  // VITE_API_MODE=real explicitly.
  return API_MODES.MOCK
}

const resolvedAppEnv = resolveAppEnv(
  import.meta.env.VITE_APP_ENV,
  import.meta.env.PROD,
)

export const env = {
  appName: import.meta.env.VITE_APP_NAME || 'Dictation Web',
  appEnv: resolvedAppEnv,
  apiBaseUrl: trimTrailingSlash(
    import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1',
  ),
  wsBaseUrl: trimTrailingSlash(
    import.meta.env.VITE_WS_BASE_URL || 'ws://localhost:8000',
  ),
  defaultApiMode: resolveDefaultApiMode(
    import.meta.env.VITE_API_MODE,
    resolvedAppEnv,
  ),
  enableDebug: resolveEnableDebug(
    import.meta.env.VITE_ENABLE_DEBUG,
    resolvedAppEnv,
  ),
} as const
