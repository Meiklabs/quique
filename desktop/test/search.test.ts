import { describe, expect, it } from 'vitest'
import { describeHit, filterSearchItems, normalizeSearchText, splitSnippet } from '../src/renderer/src/lib/search'

const ITEMS = [
  { id: 'capture', label: 'Captura' },
  { id: 'meetings', label: 'Reuniones' },
  { id: 'glossary', label: 'Glosario', hint: 'Términos técnicos' },
  { id: 'rename', label: 'Cambiar nombre de la reunión', hint: 'Acción' },
]

describe('normalizeSearchText', () => {
  it('ignores case and accents', () => {
    expect(normalizeSearchText('Reunión')).toBe('reunion')
    expect(normalizeSearchText('  TÉRMINOS  ')).toBe('terminos')
  })
})

describe('filterSearchItems', () => {
  it('keeps everything for an empty query', () => {
    expect(filterSearchItems(ITEMS, '')).toHaveLength(ITEMS.length)
    expect(filterSearchItems(ITEMS, '   ')).toHaveLength(ITEMS.length)
  })

  it('matches without accents and regardless of case', () => {
    const found = filterSearchItems(ITEMS, 'REUNION')
    expect(found.map((item) => item.id)).toEqual(['meetings', 'rename'])
  })

  it('matches the hint as well as the label', () => {
    expect(filterSearchItems(ITEMS, 'terminos').map((item) => item.id)).toEqual(['glossary'])
  })

  it('keeps an item whose match is in the keywords it does not show', () => {
    const items = [{ id: 'hit', label: 'Cierre del trimestre', keywords: 'La «renovación» de Andesur' }]

    expect(filterSearchItems(items, 'andesur').map((item) => item.id)).toEqual(['hit'])
    expect(filterSearchItems(items, 'pensiones')).toHaveLength(0)
  })

  it('requires every word of the query', () => {
    expect(filterSearchItems(ITEMS, 'cambiar accion').map((item) => item.id)).toEqual(['rename'])
    expect(filterSearchItems(ITEMS, 'cambiar glosario')).toHaveLength(0)
  })

  it('returns nothing when no item matches', () => {
    expect(filterSearchItems(ITEMS, 'zzz')).toEqual([])
  })
})

describe('splitSnippet', () => {
  it('marks the words the index delimited', () => {
    expect(splitSnippet('La «renovación» de Andesur queda para enero')).toEqual([
      { text: 'La ', match: false },
      { text: 'renovación', match: true },
      { text: ' de Andesur queda para enero', match: false },
    ])
  })

  it('handles several matches in one snippet', () => {
    const parts = splitSnippet('«Delta» y «delta»')
    expect(parts.filter((part) => part.match).map((part) => part.text)).toEqual(['Delta', 'delta'])
  })

  it('leaves a snippet without markers as plain text', () => {
    expect(splitSnippet('Sin marcas')).toEqual([{ text: 'Sin marcas', match: false }])
  })

  it('does not invent empty parts', () => {
    expect(splitSnippet('«todo»')).toEqual([{ text: 'todo', match: true }])
  })
})

describe('describeHit', () => {
  it('says the minute and who said it', () => {
    expect(describeHit({ startSeconds: 750, speaker: 'Participante 1', matches: 1 })).toBe(
      '12 min · Participante 1',
    )
  })

  it('counts the matches only when there is more than one', () => {
    expect(describeHit({ startSeconds: 65, speaker: 'Yo', matches: 16 })).toBe('1 min · Yo · 16 coincidencias')
    expect(describeHit({ startSeconds: 65, speaker: 'Yo', matches: 1 })).toBe('1 min · Yo')
  })

  it('says nothing about time when the transcript has no timings', () => {
    expect(describeHit({ startSeconds: null, speaker: 'Yo', matches: 1 })).toBe('Yo')
  })

  it('is empty when there is nothing to say', () => {
    expect(describeHit({ startSeconds: null, speaker: '', matches: 1 })).toBe('')
  })

  it('says the match is in the notes instead of in the conversation', () => {
    expect(describeHit({ startSeconds: null, speaker: '', matches: 1, kind: 'notes' })).toBe('En tus notas')
  })
})
