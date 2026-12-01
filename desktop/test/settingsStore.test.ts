import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import {
  engineEnv,
  normalizeValue,
  readOverrides,
  readSecrets,
  saveOverrides,
  saveSecrets,
  secretHint,
  type Sealer,
} from '../src/main/settingsStore'
import { SETTING_FIELDS, type SettingField } from '../src/shared/config'

const profile = () => mkdtempSync(join(tmpdir(), 'quique-settings-'))
const settingsFile = () => join(profile(), 'settings.json')

const fieldOf = (key: string): SettingField => {
  const found = SETTING_FIELDS.find((entry) => entry.key === key)
  if (!found) throw new Error(`no such field ${key}`)
  return found
}

/** Reverses the text and prefixes a marker: nothing may look like plain text. */
function fakeSealer(options: { available?: boolean } = {}): Sealer {
  return {
    available: () => options.available ?? true,
    seal: (text) => `sealed:${[...text].reverse().join('')}`,
    open: (sealed) => {
      if (!sealed.startsWith('sealed:')) throw new Error('not sealed by this keyring')
      return [...sealed.slice('sealed:'.length)].reverse().join('')
    },
  }
}

describe('normalizeValue', () => {
  it('trims text and refuses an empty one', () => {
    expect(normalizeValue(fieldOf('whisperModel'), '  small ')).toBe('small')
    expect(() => normalizeValue(fieldOf('whisperModel'), '   ')).toThrow(/vacío/)
  })

  it('reads numbers with a decimal comma and honours the minimum', () => {
    expect(normalizeValue(fieldOf('silenceAutostopMinutes'), '10,5')).toBe('10.5')
    expect(() => normalizeValue(fieldOf('silenceAutostopMinutes'), '-1')).toThrow(/menor que 0/)
    expect(() => normalizeValue(fieldOf('silenceAutostopMinutes'), 'diez')).toThrow(/número/)
  })

  it('keeps booleans as the engine reads them', () => {
    expect(normalizeValue(fieldOf('diarization'), 'true')).toBe('true')
    expect(normalizeValue(fieldOf('diarization'), '')).toBe('false')
    expect(() => normalizeValue(fieldOf('diarization'), 'sí')).toThrow(/true o false/)
  })

  it('only accepts the declared choices', () => {
    expect(normalizeValue(fieldOf('device'), 'cpu')).toBe('cpu')
    expect(() => normalizeValue(fieldOf('device'), 'tpu')).toThrow(/admitidos/)
  })
})

describe('overrides', () => {
  it('writes what the window sent and reads it back', () => {
    const file = settingsFile()
    saveOverrides(file, { whisperModel: 'base', diarization: 'true' })
    expect(readOverrides(file)).toEqual({ whisperModel: 'base', diarization: 'true' })
  })

  it('refuses a key that is not in the whitelist', () => {
    const file = settingsFile()
    expect(() => saveOverrides(file, { PATH: '/tmp/evil' })).toThrow(/desconocido/)
    // Nothing landed: a rejected save must not leave half a file.
    expect(readOverrides(file)).toEqual({})
  })

  it('rejects the whole patch when one value is invalid', () => {
    const file = settingsFile()
    saveOverrides(file, { whisperModel: 'base' })
    expect(() => saveOverrides(file, { whisperModel: 'small', device: 'tpu' })).toThrow(/admitidos/)
    expect(readOverrides(file)).toEqual({ whisperModel: 'base' })
  })

  it('drops a stale or invalid entry from a hand-edited file', () => {
    const file = settingsFile()
    writeFileSync(file, JSON.stringify({ whisperModel: 'small', ghost: 'x', device: 'tpu' }), 'utf8')
    expect(readOverrides(file)).toEqual({ whisperModel: 'small' })
  })

  it('survives a corrupt file', () => {
    const file = settingsFile()
    writeFileSync(file, '{ esto no es json', 'utf8')
    expect(readOverrides(file)).toEqual({})
  })
})

describe('secrets', () => {
  it('round-trips through the sealer and never stores the plain text', () => {
    const file = join(profile(), 'secrets.json')
    const sealer = fakeSealer()
    saveSecrets(file, sealer, { openrouterApiKey: 'sk-or-v1-123456' })

    const onDisk = readFileSync(file, 'utf8')
    expect(onDisk).not.toContain('sk-or-v1-123456')
    expect(onDisk).toContain('sealed:')
    expect(readSecrets(file, sealer)).toEqual({ openrouterApiKey: 'sk-or-v1-123456' })
  })

  it('forgets a key when asked with null or an empty string', () => {
    const file = join(profile(), 'secrets.json')
    const sealer = fakeSealer()
    saveSecrets(file, sealer, { openrouterApiKey: 'sk-or-v1-123456', anthropicApiKey: 'sk-ant-999999' })
    saveSecrets(file, sealer, { openrouterApiKey: null, anthropicApiKey: '' })
    expect(readSecrets(file, sealer)).toEqual({})
  })

  it('refuses to store a secret when the platform has no keyring', () => {
    const file = join(profile(), 'secrets.json')
    expect(() => saveSecrets(file, fakeSealer({ available: false }), { googleApiKey: 'AIza123456' })).toThrow(
      /almacén cifrado/,
    )
  })

  it('rejects a key that is not declared', () => {
    const file = join(profile(), 'secrets.json')
    expect(() => saveSecrets(file, fakeSealer(), { awsSecret: 'x' })).toThrow(/desconocida/)
  })

  it('ignores a value that this keyring cannot open', () => {
    const file = join(profile(), 'secrets.json')
    writeFileSync(file, JSON.stringify({ openrouterApiKey: 'plain-text-from-another-machine' }), 'utf8')
    expect(readSecrets(file, fakeSealer())).toEqual({})
  })

  it('hints only at the last characters of a long key', () => {
    expect(secretHint('sk-or-v1-abcdefgh')).toBe('…efgh')
    expect(secretHint('short')).toBeNull()
  })
})

describe('engineEnv', () => {
  it('maps field keys to the variables the engine reads', () => {
    const env = engineEnv({ whisperModel: 'small', diarization: 'true' }, { openrouterApiKey: 'sk-or-v1-1' })
    expect(env).toEqual({ WHISPER_MODEL: 'small', WHISPER_ENABLE_DIARIZATION: 'true', OPENROUTER_API_KEY: 'sk-or-v1-1' })
  })

  it('leaves out what the window never wrote', () => {
    expect(engineEnv({}, {})).toEqual({})
  })
})
