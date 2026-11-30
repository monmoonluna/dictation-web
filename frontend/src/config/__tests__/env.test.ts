import { describe, expect, it } from 'vitest'
import {
  API_MODES,
  resolveAppEnv,
  resolveDefaultApiMode,
  resolveEnableDebug,
  trimTrailingSlash,
} from '@/config/env'

describe('env resolvers', () => {
  it('trims trailing slashes from base URLs', () => {
    expect(trimTrailingSlash('http://localhost:8000/api/v1///')).toBe(
      'http://localhost:8000/api/v1',
    )
  })

  it('infers appEnv from Vite PROD flag when VITE_APP_ENV is unset', () => {
    expect(resolveAppEnv(undefined, true)).toBe('production')
    expect(resolveAppEnv(undefined, false)).toBe('development')
    expect(resolveAppEnv('staging', true)).toBe('staging')
  })

  it('fails closed for enableDebug in production unless explicitly enabled', () => {
    expect(resolveEnableDebug(undefined, 'production')).toBe(false)
    expect(resolveEnableDebug('false', 'development')).toBe(false)
    expect(resolveEnableDebug('true', 'production')).toBe(true)
    expect(resolveEnableDebug(undefined, 'development')).toBe(true)
  })

  it('defaults apiMode to mock until Stage 2 backend auth is wired, while honoring explicit overrides', () => {
    expect(resolveDefaultApiMode(undefined, 'production')).toBe(API_MODES.MOCK)
    expect(resolveDefaultApiMode(undefined, 'development')).toBe(API_MODES.MOCK)
    expect(resolveDefaultApiMode('mock', 'production')).toBe(API_MODES.MOCK)
    expect(resolveDefaultApiMode('real', 'production')).toBe(API_MODES.REAL)
    expect(resolveDefaultApiMode('real', 'development')).toBe(API_MODES.REAL)
  })
})
