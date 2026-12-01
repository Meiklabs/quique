/**
 * The catalog shared by the main process (which fetches and caches it) and the
 * window (which turns it into a picker).
 */

export interface ModelInfo {
  id: string
  name: string
  contextLength: number | null
  maxOutput: number | null
  /** USD per million prompt tokens; null when the provider does not price it. */
  inputCost: number | null
  outputCost: number | null
}

export interface ModelCatalog {
  provider: string
  fetchedAt: string
  models: ModelInfo[]
}

export type ModelsResult =
  | { ok: true; catalog: ModelCatalog; stale: boolean }
  | { ok: false; message: string }

/** 128000 → "128k", 1000000 → "1M"; null when unknown. */
export function formatContext(tokens: number | null): string | null {
  if (tokens === null || !Number.isFinite(tokens) || tokens <= 0) return null
  if (tokens >= 1_000_000) return `${Number((tokens / 1_000_000).toFixed(1))}M`
  if (tokens >= 1_000) return `${Math.round(tokens / 1_000)}k`
  return String(tokens)
}

/** "0.6" → "$0,60"; 0 → "gratis"; null → null. Two decimals, Spanish comma. */
export function formatUsd(value: number | null): string | null {
  if (value === null || !Number.isFinite(value) || value < 0) return null
  if (value === 0) return 'gratis'
  const text = value < 0.01 ? value.toFixed(4) : value.toFixed(2)
  return `$${text.replace('.', ',')}`
}

/** "entrada $0,60 · salida $2,40 por millón · 128k de contexto" */
export function describeModel(model: ModelInfo): string {
  const parts: string[] = []
  const input = formatUsd(model.inputCost)
  const output = formatUsd(model.outputCost)
  if (input !== null && output !== null) {
    parts.push(input === 'gratis' && output === 'gratis' ? 'gratis' : `${input} / ${output} por millón`)
  } else if (input !== null) {
    parts.push(`${input} por millón`)
  }
  const context = formatContext(model.contextLength)
  if (context) parts.push(`${context} de contexto`)
  return parts.join(' · ')
}

/** How old the cached catalog is, in words. */
export function describeAge(fetchedAt: string, now: number): string | null {
  const time = Date.parse(fetchedAt)
  if (!Number.isFinite(time)) return null
  const minutes = Math.max(0, Math.round((now - time) / 60_000))
  if (minutes < 1) return 'recién actualizado'
  if (minutes < 60) return `actualizado hace ${minutes} min`
  const hours = Math.round(minutes / 60)
  if (hours < 48) return `actualizado hace ${hours} h`
  return `actualizado hace ${Math.round(hours / 24)} días`
}
