import { describe, expect, it } from 'vitest'
import { formatFileSize, formatTimestamp } from '@/utils/format'

describe('formatTimestamp', () => {
  it('formats seconds below one hour as mm:ss', () => {
    expect(formatTimestamp(0)).toBe('00:00')
    expect(formatTimestamp(9)).toBe('00:09')
    expect(formatTimestamp(65.8)).toBe('01:05')
    expect(formatTimestamp(599)).toBe('09:59')
  })

  it('formats durations of one hour or more as hh:mm:ss', () => {
    expect(formatTimestamp(3600)).toBe('01:00:00')
    expect(formatTimestamp(3661)).toBe('01:01:01')
  })

  it('handles invalid or negative values safely', () => {
    expect(formatTimestamp(-5)).toBe('00:00')
    expect(formatTimestamp(Number.NaN)).toBe('00:00')
    expect(formatTimestamp(Number.POSITIVE_INFINITY)).toBe('00:00')
  })
})

describe('formatFileSize', () => {
  it('formats bytes, KB, MB, GB, TB, and PB cleanly', () => {
    expect(formatFileSize(0)).toBe('0 B')
    expect(formatFileSize(512)).toBe('512 B')
    expect(formatFileSize(1024)).toBe('1.0 KB')
    expect(formatFileSize(1024 * 1024 * 12.5)).toBe('12.5 MB')
    expect(formatFileSize(1024 ** 3 * 3.5)).toBe('3.5 GB')
    expect(formatFileSize(1024 ** 4 * 2)).toBe('2.0 TB')
    expect(formatFileSize(1024 ** 5 * 1.5)).toBe('1.5 PB')
  })

  it('handles negative values safely', () => {
    expect(formatFileSize(-10)).toBe('0 B')
  })
})
