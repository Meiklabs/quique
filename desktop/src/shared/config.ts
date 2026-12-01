/**
 * The settings the window may write, shared by both sides: the main process
 * validates a save against this list and the settings screen renders from it.
 *
 * The list is a whitelist on purpose. The values end up as environment
 * variables of the engine, so anything not named here cannot be written:
 * a compromised renderer must not be able to set `PATH` or `PYTHONPATH`.
 */

export type FieldKind = 'text' | 'number' | 'boolean' | 'choice'

export interface SettingField {
  /** Identifier the settings screen and the settings file use. */
  key: string
  /** Environment variable the engine reads when it starts. */
  env: string
  kind: FieldKind
  /** Accepted values for `choice`; the first one is the fallback. */
  choices?: readonly string[]
  /** Smallest accepted value for `number`. */
  min?: number
}

export interface SecretField {
  key: string
  env: string
  /** Where it is edited: the summary provider in Ajustes, or an integration page. */
  group: 'provider' | 'supabase'
}

export const SETTING_FIELDS: readonly SettingField[] = [
  { key: 'language', env: 'MEIK_LANGUAGE', kind: 'text' },
  { key: 'whisperModel', env: 'WHISPER_MODEL', kind: 'text' },
  { key: 'device', env: 'WHISPER_DEVICE', kind: 'choice', choices: ['cuda', 'cpu'] },
  {
    key: 'computeType',
    env: 'WHISPER_COMPUTE_TYPE',
    kind: 'choice',
    choices: ['float16', 'int8_float16', 'int8', 'float32'],
  },
  { key: 'diarization', env: 'WHISPER_ENABLE_DIARIZATION', kind: 'boolean' },
  {
    key: 'provider',
    env: 'SUMMARY_PROVIDER',
    kind: 'choice',
    choices: ['openrouter', 'anthropic', 'google', 'lmstudio'],
  },
  { key: 'anthropicModel', env: 'ANTHROPIC_MODEL', kind: 'text' },
  { key: 'googleModel', env: 'GOOGLE_MODEL', kind: 'text' },
  { key: 'openrouterModel', env: 'OPENROUTER_MODEL', kind: 'text' },
  { key: 'silenceAutostopMinutes', env: 'MEIK_SILENCE_AUTOSTOP_MINUTES', kind: 'number', min: 0 },
  { key: 'voicePromptMinutes', env: 'MEIK_VOICE_PROMPT_MINUTES', kind: 'number', min: 0 },
  { key: 'maxRecordingHours', env: 'MEIK_MAX_RECORDING_HOURS', kind: 'number', min: 0 },
  { key: 'minFreeDiskGb', env: 'MEIK_MIN_FREE_DISK_GB', kind: 'number', min: 0 },
  // The client's Supabase registry, edited from its integration page.
  { key: 'supabaseUrl', env: 'SUPABASE_URL', kind: 'text' },
  { key: 'supabaseCliente', env: 'SUPABASE_CLIENTE', kind: 'text' },
  // CHECK-constrained in `consultoria_reuniones`; see core/supabase_sync.py.
  { key: 'supabaseTipo', env: 'SUPABASE_TIPO', kind: 'choice', choices: ['gerencia', 'equipo', 'otra'] },
  {
    key: 'supabaseFuente',
    env: 'SUPABASE_FUENTE',
    kind: 'choice',
    choices: ['manual', 'zoom', 'teams', 'meet', 'otra'],
  },
  { key: 'supabaseEnabled', env: 'SUPABASE_SYNC_ENABLED', kind: 'boolean' },
  { key: 'userName', env: 'MEIK_USER_NAME', kind: 'text' },
]

/**
 * Secrets never reach the settings file: they are encrypted with the OS keyring
 * and handed to the engine through its environment.
 */
export const SECRET_FIELDS: readonly SecretField[] = [
  { key: 'openrouterApiKey', env: 'OPENROUTER_API_KEY', group: 'provider' },
  { key: 'anthropicApiKey', env: 'ANTHROPIC_API_KEY', group: 'provider' },
  { key: 'googleApiKey', env: 'GOOGLE_API_KEY', group: 'provider' },
  { key: 'supabaseServiceKey', env: 'SUPABASE_SERVICE_ROLE_KEY', group: 'supabase' },
]

export interface SecretState {
  key: string
  /** Whether a value is stored; the value itself never leaves the main process. */
  set: boolean
  /** Last characters, so two keys can be told apart without revealing them. */
  hint: string | null
}

export interface ConfigSnapshot {
  fields: readonly SettingField[]
  /** Values the window has written, which win over `.env` and the defaults. */
  overrides: Record<string, string>
  secrets: SecretState[]
  /** False when the platform has no keyring; saving a secret fails with this set. */
  secretsAvailable: boolean
}

export interface ConfigPatch {
  values?: Record<string, string>
  /** An empty string (or null) removes the stored secret. */
  secrets?: Record<string, string | null>
}

export type ConfigSaveResult =
  | { ok: true; snapshot: ConfigSnapshot }
  | { ok: false; message: string }
