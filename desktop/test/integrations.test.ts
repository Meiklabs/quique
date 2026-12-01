import { describe, expect, it } from 'vitest'
import { BRAND_MARKS } from '../src/renderer/src/lib/brandMarks'
import { INTEGRATIONS, integrationState } from '../src/renderer/src/lib/integrations'

describe('integrations', () => {
  it('only a connected integration counts as connected; the unavailable ones are announced', () => {
    const calendar = INTEGRATIONS.find((integration) => integration.id === 'google-calendar')!
    const asana = INTEGRATIONS.find((integration) => integration.id === 'asana')!

    expect(integrationState(calendar, new Set(['google-calendar']))).toBe('connected')
    expect(integrationState(calendar, new Set())).toBe('disconnected')
    expect(integrationState(asana, new Set(['asana']))).toBe('soon')
  })

  it('every card has a mark and a unique id', () => {
    const ids = INTEGRATIONS.map((integration) => integration.id)
    expect(new Set(ids).size).toBe(ids.length)
    for (const integration of INTEGRATIONS) {
      expect(BRAND_MARKS[integration.brand].path.length).toBeGreaterThan(20)
    }
  })
})
