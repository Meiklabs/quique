import { existsSync, mkdtempSync } from 'node:fs'
import { _electron as electron, expect, test } from '@playwright/test'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'

/**
 * The packaged app, not the build tree: `dist/win-unpacked/Quique.exe` with the
 * Python engine in `resources/`. Needs `pnpm --dir desktop dist:dir` first and a
 * real venv for MEIK_PYTHON.
 */
const exePath = resolve(__dirname, '..', 'dist', 'win-unpacked', 'Quique.exe')

test.skip(!existsSync(exePath), 'el paquete no está construido: pnpm --dir desktop dist:dir')

test('el paquete arranca y encuentra el motor en resources', async () => {
  const app = await electron.launch({
    executablePath: exePath,
    env: {
      ...process.env,
      // The engine is not bundled: the packaged app borrows the project venv.
      MEIK_PYTHON: resolve(__dirname, '..', '..', '.venv', 'Scripts', 'python.exe'),
      MEIK_FAKE: '1',
      MEIK_OUTPUT_ROOT: mkdtempSync(join(tmpdir(), 'quique-pkg-out-')),
      MEIK_LOG_DIR: mkdtempSync(join(tmpdir(), 'quique-pkg-logs-')),
      WHISPER_GLOSSARY_PATH: join(mkdtempSync(join(tmpdir(), 'quique-pkg-gloss-')), 'glossary.txt'),
    },
  })

  const window = await app.firstWindow()
  try {
    await expect(window).toHaveTitle('Quique')
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 90_000 })

    const info = await window.evaluate(() => window.meik.app.info())
    console.info('packaged root:', info.root)
    expect(info.root).toContain('resources')
    expect(info.fake).toBe(true)
  } finally {
    await app.close()
  }
})
