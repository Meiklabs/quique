/** Case- and accent-insensitive text, so "reunion" matches "Reunión". */
export function normalizeSearchText(value: string): string {
  return value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim()
}

export interface Searchable {
  label: string
  hint?: string
  /** Text the item matched on that is not shown as the label (a transcript snippet). */
  keywords?: string
}

export interface SnippetPart {
  text: string
  match: boolean
}

/**
 * Split a snippet on the «…» the index uses to mark the words that matched, so
 * the palette can emphasise them without shipping HTML through the protocol.
 */
export function splitSnippet(snippet: string): SnippetPart[] {
  const parts: SnippetPart[] = []
  const pattern = /«([^»]*)»/g
  let cursor = 0
  for (const found of snippet.matchAll(pattern)) {
    const start = found.index ?? 0
    if (start > cursor) parts.push({ text: snippet.slice(cursor, start), match: false })
    parts.push({ text: found[1] ?? '', match: true })
    cursor = start + found[0].length
  }
  if (cursor < snippet.length) parts.push({ text: snippet.slice(cursor), match: false })
  return parts.filter((part) => part.text.length > 0)
}

/** The one line that explains a hit: when, who, and how many times. */
export function describeHit(hit: {
  startSeconds: number | null
  speaker: string
  matches: number
  kind?: 'transcript' | 'notes'
}): string {
  const parts: string[] = []
  if (hit.kind === 'notes') parts.push('En tus notas')
  if (hit.startSeconds !== null && Number.isFinite(hit.startSeconds)) {
    parts.push(`${Math.floor(hit.startSeconds / 60)} min`)
  }
  if (hit.speaker) parts.push(hit.speaker)
  if (hit.matches > 1) parts.push(`${hit.matches} coincidencias`)
  return parts.join(' · ')
}

/**
 * Keep the items whose label or hint contains every word of the query.
 * An empty query keeps everything, in the order given.
 */
export function filterSearchItems<T extends Searchable>(items: T[], query: string): T[] {
  const words = normalizeSearchText(query).split(/\s+/).filter(Boolean)
  if (words.length === 0) return items
  return items.filter((item) => {
    const haystack = normalizeSearchText(`${item.label} ${item.hint ?? ''} ${item.keywords ?? ''}`)
    return words.every((word) => haystack.includes(word))
  })
}
