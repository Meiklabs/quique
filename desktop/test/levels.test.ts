import { describe, expect, it } from 'vitest'
import { channelStatus, formatClock, formatDbfs, meterPercent, progressPercent, toDbfs } from '../src/renderer/src/lib/levels'

describe('toDbfs', () => {
  it('maps full scale to 0 dBFS and silence to -infinity', () => {
    expect(toDbfs(1)).toBeCloseTo(0, 6)
    expect(toDbfs(0)).toBe(Number.NEGATIVE_INFINITY)
    expect(toDbfs(-0.2)).toBe(Number.NEGATIVE_INFINITY)
  })

  it('halves the amplitude six decibels down', () => {
    expect(toDbfs(0.5)).toBeCloseTo(-6.02, 2)
    expect(toDbfs(0.1)).toBeCloseTo(-20, 6)
  })
})

describe('formatDbfs', () => {
  it('prints one decimal and marks the floor', () => {
    expect(formatDbfs(1)).toBe('0.0 dBFS')
    expect(formatDbfs(0.5)).toBe('-6.0 dBFS')
    expect(formatDbfs(0)).toBe('-inf dBFS')
  })
})

describe('meterPercent', () => {
  it('is empty at or below the floor and full at clip', () => {
    expect(meterPercent(0)).toBe(0)
    expect(meterPercent(0.0005)).toBe(0)
    expect(meterPercent(1)).toBe(100)
    expect(meterPercent(2)).toBe(100)
  })

  it('uses a decibel scale rather than a linear one', () => {
    // -30 dBFS sits halfway between the -60 floor and 0.
    expect(meterPercent(0.031_623)).toBeCloseTo(50, 3)
    // Linear reading would have been ~3 %.
    expect(meterPercent(0.031_623)).toBeGreaterThan(40)
  })

  it('honours a different floor', () => {
    expect(meterPercent(0.03, -30)).toBe(0)
    expect(meterPercent(0.1, -40)).toBeCloseTo(50, 3)
  })
})

describe('channelStatus', () => {
  const silence = 0.0005
  const low = 0.01

  it('reports silence below the silence threshold', () => {
    expect(channelStatus(0, silence, low)).toBe('silent')
    expect(channelStatus(0.0004, silence, low)).toBe('silent')
  })

  it('reports a very quiet channel between the two thresholds', () => {
    expect(channelStatus(silence, silence, low)).toBe('low')
    expect(channelStatus(0.009, silence, low)).toBe('low')
  })

  it('reports a healthy channel at or above the very-low threshold', () => {
    expect(channelStatus(low, silence, low)).toBe('ok')
    expect(channelStatus(0.8, silence, low)).toBe('ok')
  })
})

describe('formatClock', () => {
  it('pads every field', () => {
    expect(formatClock(0)).toBe('00:00:00')
    expect(formatClock(9)).toBe('00:00:09')
    expect(formatClock(61)).toBe('00:01:01')
    expect(formatClock(3723)).toBe('01:02:03')
  })

  it('never shows negatives or fractions', () => {
    expect(formatClock(-5)).toBe('00:00:00')
    expect(formatClock(59.9)).toBe('00:00:59')
  })
})

describe('progressPercent', () => {
  it('stays inside 0..100', () => {
    expect(progressPercent(30, 60)).toBe(50)
    expect(progressPercent(90, 60)).toBe(100)
    expect(progressPercent(-1, 60)).toBe(0)
  })

  it('reports nothing while the total is unknown', () => {
    expect(progressPercent(10, 0)).toBe(0)
    expect(progressPercent(10, Number.NaN)).toBe(0)
  })
})
