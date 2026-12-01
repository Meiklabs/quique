import { describe, expect, it } from 'vitest'
import { formatSince } from '../src/renderer/src/lib/elapsed'

describe('formatSince', () => {
  const start = 1_700_000_000_000
  const after = (seconds: number) => formatSince(start, start + seconds * 1000)

  it('says it is starting before the first seconds are worth counting', () => {
    expect(after(0)).toBe('empezando…')
    expect(after(4)).toBe('empezando…')
  })

  it('counts seconds, then minutes', () => {
    expect(after(5)).toBe('hace 5 s')
    expect(after(59)).toBe('hace 59 s')
    expect(after(60)).toBe('hace 1 min')
    expect(after(95)).toBe('hace 1 min 35 s')
    expect(after(3_600)).toBe('hace 60 min')
  })

  it('never goes backwards when the clock jumps', () => {
    expect(formatSince(start, start - 5_000)).toBe('empezando…')
  })
})
