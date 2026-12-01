import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { describeProgress } from '../src/renderer/src/components/ProgressIndicator'

describe('describeProgress', () => {
  it('has nothing to measure without a progress frame', () => {
    expect(describeProgress(null)).toEqual({ measurable: false, percent: 0 })
  })

  it('uses the percent the engine computed', () => {
    expect(describeProgress({ percent: 42 })).toEqual({ measurable: true, percent: 42 })
  })

  it('derives the percent from the seconds when that is all there is', () => {
    expect(describeProgress({ processedSeconds: 30, totalSeconds: 120 })).toEqual({ measurable: true, percent: 25 })
  })

  it('clamps so a rounding error cannot paint 101%', () => {
    expect(describeProgress({ percent: 130 }).percent).toBe(100)
    expect(describeProgress({ percent: -5 }).percent).toBe(0)
    expect(describeProgress({ processedSeconds: 200, totalSeconds: 120 }).percent).toBe(100)
  })
})

/**
 * The animation is what makes an unmeasurable step look alive; a unit test cannot
 * see it, so this reads the stylesheet the way tokens.test.ts does.
 */
describe('the indeterminate bar', () => {
  const css = readFileSync(resolve(__dirname, '..', 'src', 'renderer', 'src', 'styles', 'base.css'), 'utf8')

  /** Every `prefers-reduced-motion` body, matched by counting braces. */
  const reducedMotion = (() => {
    const blocks: string[] = []
    const marker = '@media (prefers-reduced-motion: reduce)'
    let index = css.indexOf(marker)
    while (index !== -1) {
      let depth = 0
      let start = -1
      let end = -1
      for (let position = index; position < css.length; position += 1) {
        if (css[position] === '{') {
          depth += 1
          if (start === -1) start = position
        } else if (css[position] === '}') {
          depth -= 1
          if (depth === 0) {
            end = position
            break
          }
        }
      }
      if (start !== -1 && end !== -1) blocks.push(css.slice(start, end))
      index = css.indexOf(marker, end === -1 ? index + marker.length : end)
    }
    return blocks.join('\n')
  })()

  it('slides instead of sitting still', () => {
    expect(css).toMatch(/\.progress-indeterminate\s*\{[^}]*animation:[^}]*progress-slide/)
    expect(css).toMatch(/@keyframes\s+progress-slide/)
  })

  it('keeps working for a user who asked for less motion', () => {
    expect(reducedMotion).toContain('.progress-indeterminate')
    // No animation there, so the width has to carry the meaning on its own.
    expect(reducedMotion).toMatch(/\.progress-indeterminate\s*\{[^}]*width:\s*100%/)
  })

  it('has a spinner that stops spinning under reduced motion', () => {
    expect(css).toMatch(/@keyframes\s+spinner-turn/)
    expect(css).toMatch(/\.spinner\s*\{[^}]*animation:[^}]*spinner-turn/)
    expect(reducedMotion).toMatch(/\.spinner\s*\{[^}]*animation:\s*none/)
  })
})
