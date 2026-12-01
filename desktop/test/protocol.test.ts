import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import {
  COMMAND_NAMES,
  EVENT_NAMES,
  FILE_INPUT_EXTENSIONS,
  FILE_OUTPUT_FORMATS,
  isCommandName,
  isEventName,
  PROTOCOL_VERSION,
} from '../src/shared/protocol'

const daemonSource = readFileSync(resolve(__dirname, '..', '..', 'meik_daemon.py'), 'utf8')
const fileSource = readFileSync(
  resolve(__dirname, '..', '..', 'core', 'file_transcription.py'),
  'utf8',
)

function daemonCommands(): string[] {
  const block = /COMMANDS = \{(?<body>[\s\S]*?)\n\s*\}/.exec(daemonSource)?.groups?.body ?? ''
  return [...block.matchAll(/"([\w.]+)":\s*"_cmd_/g)].map((match) => match[1])
}

function daemonEvents(): string[] {
  return [...daemonSource.matchAll(/self\.emit\(\s*"([\w.]+)"/g)].map((match) => match[1])
}

describe('protocol allowlists', () => {
  it('recognises only the declared names', () => {
    expect(isCommandName('capture.start')).toBe(true)
    expect(isCommandName('capture.start.evil')).toBe(false)
    expect(isEventName('meeting.complete')).toBe(true)
    expect(isEventName('__proto__')).toBe(false)
    expect(isEventName(42)).toBe(false)
  })

  it('declares no duplicates', () => {
    expect(new Set(COMMAND_NAMES).size).toBe(COMMAND_NAMES.length)
    expect(new Set(EVENT_NAMES).size).toBe(EVENT_NAMES.length)
  })
})

/**
 * The daemon is the other half of this contract; if a command or event is added
 * on one side only, the window silently stops working. TypeScript cannot read
 * Python, so the two lists are compared here.
 */
describe('contract with meik_daemon.py', () => {
  it('declares every command the daemon handles', () => {
    const fromDaemon = daemonCommands()
    expect(fromDaemon.length).toBeGreaterThan(10)
    expect([...fromDaemon].sort()).toEqual([...COMMAND_NAMES].sort())
  })

  it('declares every event the daemon emits', () => {
    const fromDaemon = [...new Set(daemonEvents())]
    expect(fromDaemon.length).toBeGreaterThan(10)
    expect([...fromDaemon].sort()).toEqual([...EVENT_NAMES].sort())
  })

  it('agrees on the protocol version', () => {
    const version = /PROTOCOL_VERSION = (\d+)/.exec(daemonSource)?.[1]
    expect(Number(version)).toBe(PROTOCOL_VERSION)
  })
})

/** The file picker's filters and the engine's own lists must not drift apart. */
describe('contract with core/file_transcription.py', () => {
  function pythonSet(name: string): string[] {
    const block = new RegExp(`${name} = frozenset\\(\\{(?<body>.*?)\\}\\)`, 's').exec(fileSource)?.groups?.body ?? ''
    return [...block.matchAll(/['"]([^'"]+)['"]/g)].map((match) => match[1])
  }

  it('accepts the same input extensions', () => {
    const fromPython = [...pythonSet('VIDEO_FORMATS'), ...pythonSet('AUDIO_FORMATS')].sort()
    expect(fromPython.length).toBeGreaterThan(10)
    expect([...FILE_INPUT_EXTENSIONS].sort()).toEqual(fromPython)
  })

  it('offers the same output formats', () => {
    const block = /OUTPUT_FORMATS = \((?<body>.*?)\)/s.exec(fileSource)?.groups?.body ?? ''
    const fromPython = [...block.matchAll(/"([^"]+)"/g)].map((match) => match[1])
    expect([...FILE_OUTPUT_FORMATS]).toEqual(fromPython)
  })
})
