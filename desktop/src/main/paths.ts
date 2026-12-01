import { app } from 'electron'
import { copyFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'

/**
 * Repository root: where `meik_daemon.py`, `core/`, `outputs/` and the virtual
 * environment live. `MEIK_ROOT` wins so an end-to-end run can point somewhere
 * else without repackaging.
 */
export function projectRoot(): string {
  const override = process.env.MEIK_ROOT?.trim()
  if (override) return resolve(override)
  if (app.isPackaged) return process.resourcesPath
  // out/main/index.js -> out/main -> out -> desktop -> repository root
  return resolve(__dirname, '..', '..', '..')
}

/** `MEIK_FAKE=1` runs the whole app against synthetic audio and transcripts. */
export function engineFake(): boolean {
  return process.env.MEIK_FAKE === '1'
}

/**
 * A packaged app has no repository next to it, so the engine's defaults point
 * inside the installation directory: meetings would be recorded into the program
 * folder and the glossary would be the read-only copy that ships with it, both
 * wiped on the next update. Give the installed app a folder of its own in the
 * user's documents, seeded with the bundled glossary on first run.
 *
 * Anything already set — by the environment or by a `.env` — wins.
 */
export function ensureUserPaths(): void {
  if (!app.isPackaged) return

  const configuredRoot = process.env.MEIK_OUTPUT_ROOT?.trim()
  const dataRoot = configuredRoot ? resolve(configuredRoot) : join(app.getPath('documents'), 'Quique')
  if (!configuredRoot) process.env.MEIK_OUTPUT_ROOT = dataRoot

  if (process.env.WHISPER_GLOSSARY_PATH?.trim()) return
  const bundled = join(projectRoot(), 'whisper_glossary.txt')
  const target = join(dataRoot, 'whisper_glossary.txt')
  try {
    if (!existsSync(target) && existsSync(bundled)) {
      mkdirSync(dataRoot, { recursive: true })
      copyFileSync(bundled, target)
    }
    process.env.WHISPER_GLOSSARY_PATH = target
  } catch (error) {
    // A read-only documents folder must not stop the app from starting: the
    // bundled glossary still works, it just cannot be edited.
    console.error(`[paths] no se pudo preparar el glosario en ${target}: ${error}`)
  }
}

/** The engine's rotating log, next to the app in development. */
export function engineLogPath(): string {
  return resolve(projectRoot(), 'logs', 'transcriptor.log')
}

/**
 * Whether the welcome has been walked through. A file of its own instead of a
 * settings key: it is not a preference the user edits, and it must survive a
 * configuration that a test or an old build rewrote.
 */
export function onboardingDonePath(): string {
  return join(app.getPath('userData'), 'onboarding.json')
}

export function readOnboardingDone(): boolean {
  try {
    const raw = JSON.parse(readFileSync(onboardingDonePath(), 'utf8').replace(/^\uFEFF/, '')) as unknown
    return typeof raw === 'object' && raw !== null && (raw as { done?: unknown }).done === true
  } catch {
    return false
  }
}

export function markOnboardingDone(): void {
  const file = onboardingDonePath()
  mkdirSync(dirname(file), { recursive: true })
  writeFileSync(file, `${JSON.stringify({ done: true, at: new Date().toISOString() }, null, 2)}\n`, 'utf8')
}
