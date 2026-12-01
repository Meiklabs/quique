/**
 * Where the settings the window writes live.
 *
 * Two files in the profile directory: `settings.json` for the plain values and
 * `secrets.json` for the API keys, which are sealed with the OS keyring before
 * they touch the disk. Neither is `.env`: a packaged app has its code inside the
 * install directory, which is read-only for a per-machine install, and the
 * engine reads its environment before `load_dotenv` so the injected values win.
 */

import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import { dirname } from 'node:path'
import { SETTING_FIELDS, SECRET_FIELDS, type SettingField } from '../shared/config'

const FIELD_BY_KEY = new Map(SETTING_FIELDS.map((field) => [field.key, field]))
const SECRET_KEYS = new Set(SECRET_FIELDS.map((field) => field.key))

export interface Sealer {
  available(): boolean
  /** Returns the sealed text, base64 so it survives JSON. */
  seal(text: string): string
  open(sealed: string): string
}

/** Validate one value against its field, returning the string to store. */
export function normalizeValue(field: SettingField, raw: unknown): string {
  const text = typeof raw === 'string' ? raw.trim() : raw == null ? '' : String(raw).trim()
  switch (field.kind) {
    case 'boolean':
      if (!['true', 'false', ''].includes(text)) {
        throw new Error(`${field.key}: se esperaba true o false.`)
      }
      return text === '' ? 'false' : text
    case 'number': {
      const value = Number(text.replace(',', '.'))
      if (text === '' || !Number.isFinite(value)) throw new Error(`${field.key}: se esperaba un número.`)
      if (field.min !== undefined && value < field.min) {
        throw new Error(`${field.key}: no puede ser menor que ${field.min}.`)
      }
      return String(value)
    }
    case 'choice':
      if (!field.choices?.includes(text)) {
        throw new Error(`${field.key}: valores admitidos ${field.choices?.join(', ') ?? '—'}.`)
      }
      return text
    default:
      if (!text) throw new Error(`${field.key}: no puede estar vacío.`)
      return text
  }
}

/** Read the stored overrides, ignoring a file that is missing or unreadable. */
export function readOverrides(file: string): Record<string, string> {
  const raw = readJson(file)
  if (!raw || typeof raw !== 'object') return {}
  const values: Record<string, string> = {}
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    const field = FIELD_BY_KEY.get(key)
    // A hand-edited file can carry anything; a stale key is dropped, not fatal.
    if (!field || typeof value !== 'string') continue
    try {
      values[key] = normalizeValue(field, value)
    } catch {
      continue
    }
  }
  return values
}

/** Merge a patch into the stored overrides and write the result atomically. */
export function saveOverrides(file: string, patch: Record<string, unknown>): Record<string, string> {
  const merged = readOverrides(file)
  for (const [key, value] of Object.entries(patch)) {
    const field = FIELD_BY_KEY.get(key)
    if (!field) throw new Error(`Ajuste desconocido: ${key}.`)
    merged[key] = normalizeValue(field, value)
  }
  writeJson(file, merged)
  return merged
}

export function readSecrets(file: string, sealer: Sealer): Record<string, string> {
  const raw = readJson(file)
  if (!raw || typeof raw !== 'object') return {}
  const secrets: Record<string, string> = {}
  for (const [key, sealed] of Object.entries(raw as Record<string, unknown>)) {
    if (!SECRET_KEYS.has(key) || typeof sealed !== 'string') continue
    try {
      const value = sealer.open(sealed)
      if (value) secrets[key] = value
    } catch {
      // The profile moved to another machine, or the keyring changed: the key is
      // simply not available and the window asks for it again.
    }
  }
  return secrets
}

export function saveSecrets(file: string, sealer: Sealer, patch: Record<string, string | null>): void {
  const stored = readJson(file)
  const raw: Record<string, unknown> = stored && typeof stored === 'object' ? { ...stored } : {}
  let touched = false
  for (const [key, value] of Object.entries(patch)) {
    if (!SECRET_KEYS.has(key)) throw new Error(`Clave desconocida: ${key}.`)
    if (value == null || value === '') {
      delete raw[key]
    } else {
      if (!sealer.available()) {
        throw new Error('El sistema no ofrece almacén cifrado; la clave no se puede guardar.')
      }
      raw[key] = sealer.seal(value.trim())
    }
    touched = true
  }
  if (touched) writeJson(file, raw, 0o600)
}

/** Last four characters, or null when the value is too short to hint at. */
export function secretHint(value: string): string | null {
  const trimmed = value.trim()
  return trimmed.length >= 8 ? `…${trimmed.slice(-4)}` : null
}

/** The environment the engine is started with: overrides first, then secrets. */
export function engineEnv(
  overrides: Record<string, string>,
  secrets: Record<string, string>,
): Record<string, string> {
  const env: Record<string, string> = {}
  for (const field of SETTING_FIELDS) {
    const value = overrides[field.key]
    if (value !== undefined) env[field.env] = value
  }
  for (const field of SECRET_FIELDS) {
    const value = secrets[field.key]
    if (value) env[field.env] = value
  }
  return env
}

function readJson(file: string): unknown {
  try {
    return JSON.parse(readFileSync(file, 'utf8')) as unknown
  } catch {
    return null
  }
}

function writeJson(file: string, value: unknown, mode?: number): void {
  mkdirSync(dirname(file), { recursive: true })
  const temporary = `${file}.tmp`
  writeFileSync(temporary, `${JSON.stringify(value, null, 2)}\n`, { encoding: 'utf8', mode })
  // Rename over the target so a crash halfway never leaves a truncated file.
  renameSync(temporary, file)
}
