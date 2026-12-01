import { spawnSync } from 'node:child_process'
import { resolve } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { EngineBackend } from '../src/main/backend'
import { resolvePython } from '../src/main/pythonRuntime'

const root = resolve(__dirname, '..', '..')

/**
 * The integration test needs more than a working interpreter: the daemon has to
 * be importable, which means torch, faster-whisper and sounddevice installed. A
 * runner with a bare `python` on PATH satisfies `python --version` and then fails
 * on the first import, which is a skipped test, not a red one.
 */
const pythonRuns = (() => {
  try {
    const { command } = resolvePython({ root })
    const imported = spawnSync(command, ['-c', 'import meik_daemon'], {
      cwd: root,
      encoding: 'utf8',
      timeout: 120_000,
    })
    return imported.status === 0
  } catch {
    return false
  }
})()

if (!pythonRuns) {
  console.info('[backend] sin un entorno de Python con las dependencias del motor: se omite la integración')
}

async function waitFor(predicate: () => boolean, timeoutMs = 20_000): Promise<void> {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (predicate()) return
    await new Promise((resolveWait) => setTimeout(resolveWait, 25))
  }
  throw new Error('timeout esperando una condicion')
}

describe.runIf(pythonRuns)('EngineBackend against meik_daemon.py --fake', () => {
  let backend: EngineBackend | null = null

  afterEach(async () => {
    await backend?.stop()
    backend = null
  })

  it('handshakes, relays events and stops the child process', async () => {
    const statuses: string[] = []
    const events: string[] = []
    backend = new EngineBackend({ root, fake: true })
    backend.onStatus((status) => statuses.push(status.kind))
    backend.onEvent((frame) => events.push(frame.event))

    await backend.start()

    expect(backend.currentStatus.kind).toBe('ready')
    expect(statuses).toEqual(['starting', 'ready'])
    expect(events).toContain('ready')

    const ready = backend.currentStatus
    if (ready.kind !== 'ready') throw new Error('el motor no arranco')
    expect(ready.ready.capabilities.fake).toBe(true)

    expect(backend.send('devices.list')).toBe(true)
    await waitFor(() => events.includes('devices'))

    expect(backend.send('state.get')).toBe(true)
    await waitFor(() => events.filter((name) => name === 'state').length > 0)

    await backend.stop()
    expect(backend.currentStatus.kind).toBe('stopped')
    expect(backend.send('state.get')).toBe(false)
  })

  it('reports a failure instead of hanging when the engine is missing', async () => {
    const statuses: string[] = []
    // An empty root has no meik_daemon.py, which is the packaged-app mistake.
    backend = new EngineBackend({ root: resolve(__dirname, 'no-such-root'), fake: true })
    backend.onStatus((status) => statuses.push(status.kind))

    await backend.start()

    expect(backend.currentStatus.kind).toBe('failed')
    const failure = backend.currentStatus
    if (failure.kind !== 'failed') throw new Error('se esperaba un fallo')
    expect(failure.message).toContain('No se encontro el motor')
    expect(statuses).toEqual(['failed'])
  })
})

describe.skipIf(pythonRuns)('EngineBackend without a Python interpreter', () => {
  it('se documenta: el resto de la suite cubre el framing y el protocolo', () => {
    expect(pythonRuns).toBe(false)
  })
})
