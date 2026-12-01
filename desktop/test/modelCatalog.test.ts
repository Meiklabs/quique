import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import {
  CATALOG_TTL_MS,
  isFresh,
  loadCatalog,
  parseOpenRouterModels,
  perMillion,
  readCatalog,
} from '../src/main/modelCatalog'
import { describeAge, describeModel, formatContext, formatUsd } from '../src/shared/models'

const profile = () => mkdtempSync(join(tmpdir(), 'quique-catalog-'))

/** The shape the OpenRouter endpoint answers with, trimmed to what we read. */
const PAYLOAD = {
  data: [
    {
      id: 'vendor/caro',
      name: 'Zeta Caro',
      context_length: 200000,
      pricing: { prompt: '0.00001', completion: '0.00003' },
      top_provider: { max_completion_tokens: 8192 },
    },
    {
      id: 'vendor/gratis',
      name: 'Alfa Gratis',
      context_length: 32000,
      pricing: { prompt: '0', completion: '0' },
    },
    {
      id: 'vendor/raro',
      name: 'Beta Raro',
      pricing: { prompt: '-1', completion: 'no es un número' },
    },
    { name: 'sin identificador' },
  ],
}

describe('parseOpenRouterModels', () => {
  it('turns per-token prices into per-million and sorts by name', () => {
    const models = parseOpenRouterModels(PAYLOAD)
    expect(models.map((model) => model.id)).toEqual(['vendor/gratis', 'vendor/raro', 'vendor/caro'])
    expect(models[2]).toEqual({
      id: 'vendor/caro',
      name: 'Zeta Caro',
      contextLength: 200000,
      maxOutput: 8192,
      inputCost: 10,
      outputCost: 30,
    })
  })

  it('keeps an unpriced model instead of dropping it', () => {
    const raro = parseOpenRouterModels(PAYLOAD).find((model) => model.id === 'vendor/raro')!
    expect(raro.inputCost).toBeNull()
    expect(raro.outputCost).toBeNull()
    expect(raro.contextLength).toBeNull()
    expect(raro.name).toBe('Beta Raro')
  })

  it('ignores an entry with no identifier and a payload with no data', () => {
    expect(parseOpenRouterModels(PAYLOAD).some((model) => model.id === '')).toBe(false)
    expect(parseOpenRouterModels({})).toEqual([])
    expect(parseOpenRouterModels(null)).toEqual([])
  })

  it('reads a free model as zero, not as unknown', () => {
    const gratis = parseOpenRouterModels(PAYLOAD).find((model) => model.id === 'vendor/gratis')!
    expect(gratis.inputCost).toBe(0)
    expect(gratis.outputCost).toBe(0)
  })
})

describe('perMillion', () => {
  it('accepts numbers and numeric strings, refuses nonsense', () => {
    expect(perMillion('0.000003')).toBe(3)
    expect(perMillion(0.0000006)).toBe(0.6)
    expect(perMillion(0.0000005)).toBe(0.5)
    expect(perMillion('-1')).toBeNull()
    expect(perMillion('n/a')).toBeNull()
    expect(perMillion(undefined)).toBeNull()
  })
})

describe('isFresh', () => {
  const now = Date.parse('2026-11-26T12:00:00.000Z')

  it('accepts an answer inside the window and rejects an older one', () => {
    expect(isFresh('2026-11-26T11:00:00.000Z', now)).toBe(true)
    expect(isFresh(new Date(now - CATALOG_TTL_MS - 1000).toISOString(), now)).toBe(false)
  })

  it('treats an unparsable timestamp as stale', () => {
    expect(isFresh('ayer', now)).toBe(false)
  })
})

describe('loadCatalog', () => {
  const source = (dir: string) => {
    const file = join(dir, 'respuesta.json')
    writeFileSync(file, JSON.stringify(PAYLOAD), 'utf8')
    return file
  }

  it('reads the source once and then answers from the cache', async () => {
    const dir = profile()
    const file = join(dir, 'cache.json')
    const first = await loadCatalog({ file, source: source(dir) })
    expect(first.ok).toBe(true)
    if (!first.ok) return
    expect(first.catalog.models).toHaveLength(3)
    expect(readCatalog(file)?.models).toHaveLength(3)

    // With the source gone the cached answer is still there.
    rmSync(join(dir, 'respuesta.json'))
    const second = await loadCatalog({ file, source: join(dir, 'respuesta.json') })
    expect(second.ok && second.stale === false).toBe(true)
  })

  it('falls back to the cache, marked stale, when a refresh fails', async () => {
    const dir = profile()
    const file = join(dir, 'cache.json')
    await loadCatalog({ file, source: source(dir) })
    rmSync(join(dir, 'respuesta.json'))

    const result = await loadCatalog({ file, source: join(dir, 'respuesta.json'), refresh: true })
    expect(result.ok).toBe(true)
    if (!result.ok) return
    expect(result.stale).toBe(true)
  })

  it('reports the failure when there is nothing cached', async () => {
    const dir = profile()
    const result = await loadCatalog({ file: join(dir, 'cache.json'), source: join(dir, 'no-existe.json') })
    expect(result.ok).toBe(false)
  })

  it('refuses an empty catalog instead of caching it', async () => {
    const dir = profile()
    const empty = join(dir, 'vacio.json')
    writeFileSync(empty, JSON.stringify({ data: [] }), 'utf8')
    const file = join(dir, 'cache.json')
    const result = await loadCatalog({ file, source: empty })
    expect(result.ok).toBe(false)
    expect(readCatalog(file)).toBeNull()
  })

  it('reads a JSON file that carries a BOM, as Windows tooling writes it', async () => {
    const dir = profile()
    const withBom = join(dir, 'con-bom.json')
    writeFileSync(withBom, `\uFEFF${JSON.stringify(PAYLOAD)}`, 'utf8')
    const result = await loadCatalog({ file: join(dir, 'cache.json'), source: withBom })
    expect(result.ok).toBe(true)
    if (result.ok) expect(result.catalog.models).toHaveLength(3)
  })
})

describe('formatting the catalog', () => {
  it('shortens context windows and prices', () => {
    expect(formatContext(128000)).toBe('128k')
    expect(formatContext(1_000_000)).toBe('1M')
    expect(formatContext(512)).toBe('512')
    expect(formatContext(null)).toBeNull()
    expect(formatUsd(0)).toBe('gratis')
    expect(formatUsd(0.6)).toBe('$0,60')
    expect(formatUsd(0.0005)).toBe('$0,0005')
    expect(formatUsd(null)).toBeNull()
  })

  it('describes a model in one line and survives missing prices', () => {
    expect(
      describeModel({
        id: 'a',
        name: 'A',
        contextLength: 128000,
        maxOutput: null,
        inputCost: 0.6,
        outputCost: 2.4,
      }),
    ).toBe('$0,60 / $2,40 por millón · 128k de contexto')
    expect(
      describeModel({ id: 'b', name: 'B', contextLength: null, maxOutput: null, inputCost: 0, outputCost: 0 }),
    ).toBe('gratis')
    expect(
      describeModel({ id: 'c', name: 'C', contextLength: null, maxOutput: null, inputCost: null, outputCost: null }),
    ).toBe('')
  })

  it('says how old the catalog is', () => {
    const now = Date.parse('2026-11-26T12:00:00.000Z')
    expect(describeAge('2026-11-26T11:59:40.000Z', now)).toBe('recién actualizado')
    expect(describeAge('2026-11-26T11:30:00.000Z', now)).toBe('actualizado hace 30 min')
    expect(describeAge('2026-11-26T09:00:00.000Z', now)).toBe('actualizado hace 3 h')
    expect(describeAge('2026-11-24T12:00:00.000Z', now)).toBe('actualizado hace 2 días')
    expect(describeAge('ayer', now)).toBeNull()
  })
})
