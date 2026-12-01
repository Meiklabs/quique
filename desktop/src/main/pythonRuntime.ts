import { existsSync } from 'node:fs'
import { join } from 'node:path'

/** Where the interpreter that runs `meik_daemon.py` came from. */
export type PythonSource = 'env' | 'venv' | 'path'

export interface PythonResolution {
  command: string
  source: PythonSource
}

export interface ResolvePythonOptions {
  root: string
  env?: NodeJS.ProcessEnv
  exists?: (path: string) => boolean
  platform?: NodeJS.Platform
}

/**
 * Interpreter candidates for the project's virtual environment, most specific
 * first. The daemon lives at the repository root, next to whichever venv the
 * user created there.
 */
export function pythonCandidates(root: string, platform: NodeJS.Platform = process.platform): string[] {
  const candidates =
    platform === 'win32'
      ? [join(root, '.venv', 'Scripts', 'python.exe'), join(root, 'venv', 'Scripts', 'python.exe')]
      : [join(root, '.venv', 'bin', 'python'), join(root, 'venv', 'bin', 'python')]
  return candidates
}

/**
 * Pick the interpreter: an explicit `MEIK_PYTHON` always wins, then the venv
 * inside the project, then whatever `python` the PATH resolves.
 */
export function resolvePython(options: ResolvePythonOptions): PythonResolution {
  const { root, env = process.env, exists = existsSync, platform = process.platform } = options

  const override = env.MEIK_PYTHON?.trim()
  if (override) return { command: override, source: 'env' }

  for (const candidate of pythonCandidates(root, platform)) {
    if (exists(candidate)) return { command: candidate, source: 'venv' }
  }

  return { command: platform === 'win32' ? 'python' : 'python3', source: 'path' }
}
