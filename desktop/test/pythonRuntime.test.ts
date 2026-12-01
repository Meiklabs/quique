import { describe, expect, it } from 'vitest'
import { pythonCandidates, resolvePython } from '../src/main/pythonRuntime'

const root = 'C:\\repo'
const project = (...parts: string[]) => [root, ...parts].join('\\')

describe('resolvePython', () => {
  it('prefers an explicit MEIK_PYTHON even when the venv exists', () => {
    const resolution = resolvePython({
      root,
      platform: 'win32',
      env: { MEIK_PYTHON: 'C:\\Custom\\python.exe' },
      exists: () => true,
    })

    expect(resolution).toEqual({ command: 'C:\\Custom\\python.exe', source: 'env' })
  })

  it('uses the project .venv before venv', () => {
    const seen: string[] = []
    const resolution = resolvePython({
      root,
      platform: 'win32',
      env: {},
      exists: (path) => {
        seen.push(path)
        return path === project('venv', 'Scripts', 'python.exe')
      },
    })

    expect(resolution.command).toBe(project('venv', 'Scripts', 'python.exe'))
    expect(resolution.source).toBe('venv')
    expect(seen[0]).toBe(project('.venv', 'Scripts', 'python.exe'))
  })

  it('falls back to the PATH interpreter when no venv exists', () => {
    expect(resolvePython({ root, platform: 'win32', env: {}, exists: () => false })).toEqual({
      command: 'python',
      source: 'path',
    })
    expect(resolvePython({ root, platform: 'linux', env: {}, exists: () => false })).toEqual({
      command: 'python3',
      source: 'path',
    })
  })

  it('ignores a blank MEIK_PYTHON', () => {
    const resolution = resolvePython({
      root,
      platform: 'win32',
      env: { MEIK_PYTHON: '   ' },
      exists: (path) => path === project('.venv', 'Scripts', 'python.exe'),
    })

    expect(resolution.source).toBe('venv')
  })

  it('lists the platform-specific candidates in order', () => {
    expect(pythonCandidates(root, 'win32')).toEqual([
      project('.venv', 'Scripts', 'python.exe'),
      project('venv', 'Scripts', 'python.exe'),
    ])
    expect(pythonCandidates(root, 'linux')).toEqual([
      project('.venv', 'bin', 'python'),
      project('venv', 'bin', 'python'),
    ])
  })
})
