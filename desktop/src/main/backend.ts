import { spawn, type ChildProcess } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { LineFramer } from './jsonLines'
import { resolvePython } from './pythonRuntime'
import {
  isEventName,
  type CommandName,
  type CommandPayloads,
  type EngineEvent,
  type EngineStatus,
  type ReadyPayload,
} from '../shared/protocol'

import type { EventPayloads } from '../shared/protocol'

export interface EngineOptions {
  /** Repository root, where `meik_daemon.py` and the virtual environment live. */
  root: string
  fake?: boolean
  handshakeTimeoutMs?: number
  log?: (line: string) => void
  /** Extra environment for the child, evaluated on every start. */
  env?: () => Record<string, string>
}

const MAX_RESTARTS = 3
const RESTART_BASE_MS = 1000
const RESTART_MAX_MS = 10_000

const delay = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

/**
 * Owns the `meik_daemon.py` child process.
 *
 * The daemon is a long-running process: one Python interpreter starts, opens
 * the audio devices on demand and is torn down only when the app quits. A crash
 * is restarted with a growing delay, because the alternative is a window that
 * silently stops working.
 */
export class EngineBackend {
  private child: ChildProcess | null = null
  private framer = new LineFramer()
  private readonly eventHandlers = new Set<(frame: EngineEvent) => void>()
  private readonly statusHandlers = new Set<(status: EngineStatus) => void>()
  private stopping = false
  private restarts = 0
  private status: EngineStatus = { kind: 'stopped' }
  private readyWaiter: ((ready: ReadyPayload) => void) | null = null
  private failureWaiter: ((error: Error) => void) | null = null

  constructor(private readonly options: EngineOptions) {}

  get currentStatus(): EngineStatus {
    return this.status
  }

  onEvent(handler: (frame: EngineEvent) => void): () => void {
    this.eventHandlers.add(handler)
    return () => this.eventHandlers.delete(handler)
  }

  onStatus(handler: (status: EngineStatus) => void): () => void {
    this.statusHandlers.add(handler)
    return () => this.statusHandlers.delete(handler)
  }

  async start(): Promise<void> {
    if (this.child) return
    this.stopping = false

    const script = join(this.options.root, 'meik_daemon.py')
    const { command } = resolvePython({ root: this.options.root })
    const args = ['-u', script, ...(this.options.fake ? ['--fake'] : [])]
    const printable = [command, ...args].join(' ')

    if (!existsSync(script)) {
      this.publish({
        kind: 'failed',
        message: `No se encontro el motor en ${script}.`,
        command: printable,
      })
      return
    }

    this.publish({ kind: 'starting', command: printable })
    this.framer.reset()

    const ready = new Promise<ReadyPayload>((resolve, reject) => {
      this.readyWaiter = resolve
      this.failureWaiter = reject
    })

    let child: ChildProcess
    try {
      child = spawn(command, args, {
        cwd: this.options.root,
        env: { ...process.env, ...this.options.env?.(), PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' },
        stdio: ['pipe', 'pipe', 'pipe'],
        windowsHide: true,
      })
    } catch (error) {
      this.publish({ kind: 'failed', message: describeError(error), command: printable })
      return
    }
    this.child = child

    child.stdout?.setEncoding('utf8')
    child.stdout?.on('data', (chunk: string) => this.consume(chunk))
    child.stderr?.setEncoding('utf8')
    child.stderr?.on('data', (chunk: string) => this.logStream(chunk))
    child.on('error', (error) => {
      this.child = null
      const message = describeError(error)
      this.publish({ kind: 'failed', message, command: printable })
      this.failureWaiter?.(new Error(message))
      this.readyWaiter = null
      this.failureWaiter = null
    })
    child.on('exit', (code, signal) => this.handleExit(code, signal, printable))

    this.send('hello')

    const timeoutMs = this.options.handshakeTimeoutMs ?? 20_000
    let timer: NodeJS.Timeout | undefined
    try {
      const readyPayload = await Promise.race([
        ready,
        new Promise<never>((_resolve, reject) => {
          timer = setTimeout(
            () => reject(new Error(`El motor no respondio en ${Math.round(timeoutMs / 1000)} s.`)),
            timeoutMs,
          )
        }),
      ])
      this.restarts = 0
      this.publish({ kind: 'ready', ready: readyPayload, command: printable })
    } catch (error) {
      this.publish({ kind: 'failed', message: describeError(error), command: printable })
    } finally {
      clearTimeout(timer)
      this.readyWaiter = null
      this.failureWaiter = null
    }
  }

  send<K extends CommandName>(cmd: K, payload?: CommandPayloads[K]): boolean {
    const stdin = this.child?.stdin
    if (!stdin?.writable) return false
    const frame = payload === undefined ? { cmd } : { cmd, payload }
    stdin.write(`${JSON.stringify(frame)}\n`)
    return true
  }

  /** Ask the daemon to close, then make sure the process is gone. */
  async stop(timeoutMs = 4000): Promise<void> {
    const child = this.child
    this.stopping = true
    this.child = null
    if (!child) {
      this.publish({ kind: 'stopped' })
      return
    }

    const exited = new Promise<void>((resolve) => child.once('exit', () => resolve()))
    try {
      child.stdin?.write(`${JSON.stringify({ cmd: 'app.quit' })}\n`)
    } catch {
      // The pipe is already gone; the kill below handles it.
    }
    await Promise.race([exited, delay(timeoutMs)])
    if (child.exitCode === null && !child.killed) child.kill()
    this.publish({ kind: 'stopped' })
  }

  private handleExit(code: number | null, signal: NodeJS.Signals | null, command: string): void {
    this.child = null
    this.framer.reset()

    if (this.stopping) return

    const reason = signal ?? `codigo ${code ?? 'desconocido'}`
    const failure = new Error(`El motor termino (${reason}).`)
    this.failureWaiter?.(failure)
    this.readyWaiter = null
    this.failureWaiter = null
    this.publish({ kind: 'failed', message: failure.message, command })

    if (this.restarts >= MAX_RESTARTS) return
    const wait = Math.min(RESTART_MAX_MS, RESTART_BASE_MS * 2 ** this.restarts)
    this.restarts += 1
    setTimeout(() => {
      if (!this.stopping) void this.start()
    }, wait)
  }

  private consume(chunk: string): void {
    for (const line of this.framer.push(chunk)) this.handleFrame(line)
  }

  private handleFrame(line: string): void {
    let frame: { event?: unknown; payload?: unknown }
    try {
      frame = JSON.parse(line) as { event?: unknown; payload?: unknown }
    } catch {
      this.log(`frame ilegible del motor: ${line.slice(0, 200)}`)
      return
    }
    if (!isEventName(frame.event)) {
      this.log(`evento desconocido del motor: ${String(frame.event)}`)
      return
    }
    const event = frame.event
    const payload = (frame.payload ?? {}) as EventPayloads[typeof event]

    if (event === 'ready') this.readyWaiter?.(payload as ReadyPayload)
    for (const handler of this.eventHandlers) {
      handler({ event, payload } as EngineEvent)
    }
  }

  private logStream(chunk: string): void {
    for (const line of chunk.split(/\r?\n/)) {
      if (line.trim()) this.log(line)
    }
  }

  private log(line: string): void {
    this.options.log?.(line)
  }

  private publish(status: EngineStatus): void {
    this.status = status
    for (const handler of this.statusHandlers) handler(status)
  }
}

function describeError(error: unknown): string {
  if (error instanceof Error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') {
      return 'No se encontro Python. Crea el entorno con: python -m venv .venv y pip install -r requirements.txt'
    }
    return error.message
  }
  return String(error)
}
