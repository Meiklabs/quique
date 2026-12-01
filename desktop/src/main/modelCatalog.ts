import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import { dirname } from 'node:path'
import type { ModelCatalog, ModelsResult } from '../shared/models'

/**
 * The model catalog the pickers show.
 *
 * OpenRouter publishes its list at a public endpoint, so the main process asks
 * for it instead of the engine: a network call has no place inside the JSON-line
 * loop that also owns the microphones. The answer is cached in the profile so
 * opening Ajustes twice, or working offline, does not depend on the network.
 */

export interface ModelInfo {
  id: string
  name: string
  /** Tokens the model accepts in the prompt, when the provider says. */
  contextLength: number | null
  /** Tokens the model can answer with, when the provider says. */
  maxOutput: number | null
  /** USD per million prompt tokens; null when the price is not a number. */
  inputCost: number | null
  /** USD per million completion tokens. */
  outputCost: number | null
}

export const OPENROUTER_MODELS_URL = 'https://openrouter.ai/api/v1/models'
export const CATALOG_TTL_MS = 24 * 60 * 60 * 1000

/** Price per million tokens from the per-token string the endpoint returns. */
export function perMillion(value: unknown): number | null {
  const parsed = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(parsed) || parsed < 0) return null
  // 0.000003 USD per token is 3 USD per million.
  return Number((parsed * 1_000_000).toFixed(4))
}

function asNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function asObject(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === 'object' ? (value as Record<string, unknown>) : {}
}

/** Turn the endpoint payload into the shape the pickers consume. */
export function parseOpenRouterModels(payload: unknown): ModelInfo[] {
  const data = asObject(payload).data
  if (!Array.isArray(data)) return []

  const models: ModelInfo[] = []
  for (const entry of data) {
    const item = asObject(entry)
    const id = typeof item.id === 'string' ? item.id.trim() : ''
    if (!id) continue
    const pricing = asObject(item.pricing)
    const top = asObject(item.top_provider)
    models.push({
      id,
      name: typeof item.name === 'string' && item.name.trim() ? item.name.trim() : id,
      contextLength: asNumber(item.context_length),
      maxOutput: asNumber(top.max_completion_tokens),
      inputCost: perMillion(pricing.prompt),
      outputCost: perMillion(pricing.completion),
    })
  }
  // Sorted by name so the datalist reads like a list and not like the API order.
  return models.sort((left, right) => left.name.localeCompare(right.name, 'es'))
}

export function isFresh(fetchedAt: string, now: number, ttlMs = CATALOG_TTL_MS): boolean {
  const time = Date.parse(fetchedAt)
  if (!Number.isFinite(time)) return false
  return now - time < ttlMs
}

export function readCatalog(file: string): ModelCatalog | null {
  try {
    const raw = JSON.parse(readJsonText(file)) as unknown
    const catalog = asObject(raw)
    if (!Array.isArray(catalog.models) || typeof catalog.fetchedAt !== 'string') return null
    return {
      provider: typeof catalog.provider === 'string' ? catalog.provider : 'openrouter',
      fetchedAt: catalog.fetchedAt,
      models: catalog.models as ModelInfo[],
    }
  } catch {
    return null
  }
}

export function writeCatalog(file: string, catalog: ModelCatalog): void {  mkdirSync(dirname(file), { recursive: true })
  const temporary = `${file}.tmp`
  writeFileSync(temporary, `${JSON.stringify(catalog, null, 2)}\n`, 'utf8')
  renameSync(temporary, file)
}

export interface LoadOptions {
  file: string
  /** A file that stands in for the endpoint; the tests use it. */
  source?: string
  now?: number
  refresh?: boolean
  fetchImpl?: typeof fetch
}

/** Cached catalog when it is fresh; otherwise the network; otherwise what is cached. */
export async function loadCatalog(options: LoadOptions): Promise<ModelsResult> {
  const now = options.now ?? Date.now()
  const cached = readCatalog(options.file)
  if (cached && !options.refresh && isFresh(cached.fetchedAt, now)) {
    return { ok: true, catalog: cached, stale: false }
  }

  try {
    const payload = options.source ? JSON.parse(readJsonText(options.source)) : await fetchModels(options)
    const models = parseOpenRouterModels(payload)
    if (models.length === 0) throw new Error('el catálogo llegó vacío')
    const catalog: ModelCatalog = { provider: 'openrouter', fetchedAt: new Date(now).toISOString(), models }
    writeCatalog(options.file, catalog)
    return { ok: true, catalog, stale: false }
  } catch (error) {
    // An old list beats no list: the picker still works on a train.
    if (cached) return { ok: true, catalog: cached, stale: true }
    return { ok: false, message: describe(error) }
  }
}

async function fetchModels(options: LoadOptions): Promise<unknown> {
  const fetchImpl = options.fetchImpl ?? fetch
  const response = await fetchImpl(OPENROUTER_MODELS_URL, { signal: AbortSignal.timeout(15_000) })
  if (!response.ok) throw new Error(`el catálogo respondió ${response.status}`)
  return (await response.json()) as unknown
}

function describe(error: unknown): string {
  if (error instanceof Error) {
    if (error.name === 'TimeoutError') return 'el catálogo tardó demasiado en responder'
    return error.message
  }
  return String(error)
}

/** A JSON file written by Windows tooling can carry a BOM; JSON.parse does not. */
function readJsonText(file: string): string {
  return readFileSync(file, 'utf8').replace(/^\uFEFF/, '')
}
