import { describe, expect, it } from 'vitest'
import { LineFramer } from '../src/main/jsonLines'

describe('LineFramer', () => {
  it('returns nothing until a newline arrives', () => {
    const framer = new LineFramer()
    expect(framer.push('{"event":"ready"')).toEqual([])
    expect(framer.pending()).toBe('{"event":"ready"')
    expect(framer.push('}\n')).toEqual(['{"event":"ready"}'])
    expect(framer.pending()).toBe('')
  })

  it('splits several frames delivered in one chunk', () => {
    const framer = new LineFramer()
    expect(framer.push('a\nb\nc\n')).toEqual(['a', 'b', 'c'])
  })

  it('tolerates CRLF line endings', () => {
    const framer = new LineFramer()
    expect(framer.push('{"event":"state"}\r\n{"event":"failed"}\r\n')).toEqual([
      '{"event":"state"}',
      '{"event":"failed"}',
    ])
  })

  it('skips blank lines but keeps an empty object frame', () => {
    const framer = new LineFramer()
    expect(framer.push('\n  \n{}\n')).toEqual(['{}'])
  })

  it('handles a frame split at every character boundary', () => {
    const framer = new LineFramer()
    const frames = '{"a":1}\n{"b":2}\n'
    const collected: string[] = []
    for (const character of frames) collected.push(...framer.push(character))
    expect(collected).toEqual(['{"a":1}', '{"b":2}'])
  })
})
