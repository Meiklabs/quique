import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

/**
 * The palette lives in tokens.css and nowhere else, so the contrast check reads
 * the file instead of a copy of the values. Every token is declared once with
 * `light-dark(<light>, <dark>)`.
 */
const css = readFileSync(resolve(__dirname, '..', 'src', 'renderer', 'src', 'styles', 'tokens.css'), 'utf8')

function token(name: string): { light: string; dark: string } {
  const pattern = new RegExp(
    `--${name}:\\s*light-dark\\(\\s*(#[0-9a-fA-F]{6})\\s*,\\s*(#[0-9a-fA-F]{6})\\s*\\)`,
  )
  const match = pattern.exec(css)
  if (!match) throw new Error(`no encuentro el token --${name} en tokens.css`)
  return { light: match[1]!, dark: match[2]! }
}

function channelLuminance(value: number): number {
  const channel = value / 255
  return channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
}

function relativeLuminance(hex: string): number {
  const value = hex.replace('#', '')
  const [r, g, b] = [0, 2, 4].map((offset) => parseInt(value.slice(offset, offset + 2), 16))
  return 0.2126 * channelLuminance(r!) + 0.7152 * channelLuminance(g!) + 0.0722 * channelLuminance(b!)
}

function contrast(foreground: string, background: string): number {
  const [lighter, darker] = [relativeLuminance(foreground), relativeLuminance(background)].sort((a, b) => b - a)
  return (lighter! + 0.05) / (darker! + 0.05)
}

/** Text pairs must clear WCAG AA for body text; UI edges only need 3:1. */
const TEXT_PAIRS: Array<[foreground: string, background: string]> = [
  ['ink', 'bg'],
  ['ink', 'card'],
  ['ink', 'chrome'],
  ['heading', 'bg'],
  ['written', 'bg'],
  ['written', 'card'],
  ['muted', 'bg'],
  ['muted', 'card'],
  ['muted', 'chrome'],
  ['accent', 'bg'],
  ['accent', 'card'],
  ['accent', 'accent-soft'],
  ['danger', 'bg'],
  ['danger', 'card'],
  ['danger', 'danger-soft'],
  ['warn', 'warn-soft'],
  ['primary-ink', 'primary'],
  ['primary-ink', 'primary-hover'],
  ['danger-ink', 'danger'],
]

const UI_PAIRS: Array<[foreground: string, background: string]> = [
  ['primary', 'bg'],
  ['primary', 'card'],
  ['accent', 'chrome'],
]

/**
 * Hairlines are decorative: WCAG 1.4.11 covers the boundary of a control, not a
 * card separator. They still have to be visible, which is what this guards.
 * Only the surfaces a separator actually divides are measured: the sidebar's
 * right edge is a `--line` against `--bg`, not against its own `--chrome`.
 */
const SEPARATOR_PAIRS: Array<[foreground: string, background: string]> = [
  ['line', 'bg'],
  ['line', 'card'],
]

const TEXT_MIN = 4.5
const UI_MIN = 3
const SEPARATOR_MIN = 1.15

describe('palette contrast', () => {
  for (const theme of ['light', 'dark'] as const) {
    describe(theme, () => {
      for (const [foreground, background] of TEXT_PAIRS) {
        it(`${foreground} on ${background} reaches ${TEXT_MIN}:1`, () => {
          const ratio = contrast(token(foreground)[theme], token(background)[theme])
          expect(ratio).toBeGreaterThanOrEqual(TEXT_MIN)
        })
      }

      for (const [foreground, background] of UI_PAIRS) {
        it(`${foreground} against ${background} reaches ${UI_MIN}:1`, () => {
          const ratio = contrast(token(foreground)[theme], token(background)[theme])
          expect(ratio).toBeGreaterThanOrEqual(UI_MIN)
        })
      }

      for (const [foreground, background] of SEPARATOR_PAIRS) {
        it(`${foreground} against ${background} stays visible`, () => {
          const ratio = contrast(token(foreground)[theme], token(background)[theme])
          expect(ratio).toBeGreaterThanOrEqual(SEPARATOR_MIN)
          expect(ratio).toBeLessThan(UI_MIN)
        })
      }
    })
  }

  it('keeps the raw brand brown out of the dark theme', () => {
    // #6F3000 is only 1.72:1 on the dark surface, so the accent must be lighter.
    expect(token('accent').light.toUpperCase()).toBe('#6F3000')
    expect(contrast(token('accent').dark, token('bg').dark)).toBeGreaterThanOrEqual(4.5)
  })

  it('defines every token in both themes', () => {
    const declared = [...css.matchAll(/--([a-z-]+):\s*light-dark\(/g)].map((match) => match[1])
    expect(declared.length).toBeGreaterThan(20)
    expect(new Set(declared).size).toBe(declared.length)
  })
})
