import { describe, expect, it } from 'vitest'
import { filterGlossaryRows } from '../src/renderer/src/screens/Glossary'

const ROWS = [
  { id: 1, term: 'Andesur', variants: 'ANDESUL, Andesu' },
  { id: 2, term: 'Ignacio', variants: 'Inacio' },
  { id: 3, term: 'Pesquera Ancón', variants: 'Pescadería Ancón' },
]

describe('filterGlossaryRows', () => {
  it('keeps every row for an empty query', () => {
    expect(filterGlossaryRows(ROWS, '').map((row) => row.id)).toEqual([1, 2, 3])
    expect(filterGlossaryRows(ROWS, '   ').map((row) => row.id)).toEqual([1, 2, 3])
  })

  it('finds a row by its term, ignoring case and accents', () => {
    expect(filterGlossaryRows(ROWS, 'ANCON').map((row) => row.id)).toEqual([3])
  })

  it('finds a row by one of its variants', () => {
    expect(filterGlossaryRows(ROWS, 'inacio').map((row) => row.id)).toEqual([2])
    expect(filterGlossaryRows(ROWS, 'andesul').map((row) => row.id)).toEqual([1])
  })

  it('requires every word of the query to match', () => {
    expect(filterGlossaryRows(ROWS, 'ancon pescaderia').map((row) => row.id)).toEqual([3])
    expect(filterGlossaryRows(ROWS, 'andesur inacio')).toEqual([])
  })

  it('returns nothing when no term or variant matches', () => {
    expect(filterGlossaryRows(ROWS, 'zzz')).toEqual([])
  })
})
