import { _electron as electron, type ElectronApplication, type Page } from '@playwright/test'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'

export interface LaunchedApp {
  app: ElectronApplication
  window: Page
  /** The throwaway output root the engine writes into, also used for seeding. */
  outputRoot: string
  /** The throwaway glossary file, so a screen test never edits the repository. */
  glossaryPath: string
  /** The Electron profile, so a test can relaunch against the same state. */
  profile: string
}
export interface LaunchOptions {
  page?: 'dev'
  /** Runs before the app starts, so the engine finds the files on first list. */
  seed?: (outputRoot: string) => void
  /** Launch as a first run, so the welcome shows. Defaults to a returning user. */
  firstRun?: boolean
  /** Reuse a profile directory, to launch twice and see what persisted. */
  profile?: string
  /** A Google Calendar events payload; the app reads it as a connected calendar. */
  calendar?: { items: unknown[] }
}

/** Two models, one priced and one free, in the shape the endpoint answers with. */
const MODELS_FIXTURE = {
  data: [
    {
      id: 'meik/barato',
      name: 'Meik Barato',
      context_length: 128000,
      pricing: { prompt: '0.0000006', completion: '0.0000024' },
      top_provider: { max_completion_tokens: 4096 },
    },
    {
      id: 'meik/gratis',
      name: 'Meik Gratis',
      context_length: 32000,
      pricing: { prompt: '0', completion: '0' },
    },
  ],
}

/**
 * Launch the built app against the fake engine, with throwaway directories so a
 * test never writes into the real `outputs/`.
 */
export async function launchApp(options: LaunchOptions = {}): Promise<LaunchedApp> {
  const outputRoot = mkdtempSync(join(tmpdir(), 'quique-e2e-out-'))
  options.seed?.(outputRoot)

  // The glossary is a real file the screen writes; keep it out of the repository.
  const glossaryPath = join(mkdtempSync(join(tmpdir(), 'quique-e2e-glossary-')), 'whisper_glossary.txt')
  writeFileSync(glossaryPath, '# Glosario de prueba\nAndesur | andes sur\nOKR\n', 'utf8')

  // The model catalog comes from OpenRouter, so the suite stands in a fixture:
  // no test may depend on the network or on today's price list.
  const modelsPath = join(mkdtempSync(join(tmpdir(), 'quique-e2e-models-')), 'modelos.json')
  writeFileSync(modelsPath, JSON.stringify(MODELS_FIXTURE), 'utf8')

  // Google Calendar, without Google: the main process reads this file as the account.
  let calendarPath: string | null = null
  if (options.calendar) {
    calendarPath = join(mkdtempSync(join(tmpdir(), 'quique-e2e-calendar-')), 'eventos.json')
    writeFileSync(calendarPath, JSON.stringify(options.calendar), 'utf8')
  }

  // Every test but the welcome runs as a returning user: the marker lives in the
  // profile, so this is the same switch the app reads on a real second launch.
  const profile = options.profile ?? mkdtempSync(join(tmpdir(), 'quique-e2e-profile-'))
  if (!options.firstRun) {
    writeFileSync(join(profile, 'onboarding.json'), JSON.stringify({ done: true }), 'utf8')
  }

  const app = await electron.launch({
    // A private profile keeps the single-instance lock out of the developer's own
    // session, so the suite runs while the app is open.
    args: [`--user-data-dir=${profile}`, resolve(__dirname, '..')],
    env: {
      ...process.env,
      MEIK_FAKE: '1',
      MEIK_LOG_DIR: mkdtempSync(join(tmpdir(), 'quique-e2e-logs-')),
      MEIK_OUTPUT_ROOT: outputRoot,
      WHISPER_GLOSSARY_PATH: glossaryPath,
      MEIK_MODELS_FILE: modelsPath,
      // The repository's `.env` may point at a client's real registry: no test
      // may depend on it, and none may write to it.
      SUPABASE_URL: '',
      SUPABASE_SERVICE_ROLE_KEY: '',
      SUPABASE_SYNC_ENABLED: 'false',
      ...(calendarPath ? { MEIK_CALENDAR_FILE: calendarPath } : {}),
      ...(options.page === 'dev' ? { MEIK_PAGE: 'dev' } : {}),
    },
  })
  const window = await app.firstWindow()
  await window.waitForLoadState('domcontentloaded')
  return { app, window, outputRoot, glossaryPath, profile }
}
