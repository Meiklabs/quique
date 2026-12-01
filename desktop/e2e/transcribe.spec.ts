import { expect, test } from '@playwright/test'
import { launchApp } from './launch'
import { seedLooseFile } from './seed'

/**
 * The Transcribe screen. The native file dialog is replaced inside the main
 * process, so the whole path runs for real: the IPC handler, the pick, the
 * command, the progress events and the result card.
 */
test('transcribe un archivo suelto al formato elegido', async () => {
  let probe = ''
  const { app, window } = await launchApp({
    seed: (outputRoot) => {
      probe = seedLooseFile(outputRoot)
    },
  })

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await window.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name: 'Transcribir' }).click()

    const action = window.getByRole('main').getByRole('button', { name: 'Transcribir' })

    // Nothing picked yet: the drop zone explains and the action is disabled.
    await expect(window.getByText('Arrastra un archivo aquí')).toBeVisible()
    await expect(action).toBeDisabled()

    await app.evaluate(({ dialog }, filePath) => {
      dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [filePath] })) as never
    }, probe)

    await window.getByRole('button', { name: 'Elegir archivo' }).click()
    await expect(window.getByText('muestra.mp3', { exact: true })).toBeVisible()
    await expect(action).toBeEnabled()

    await window.getByRole('combobox', { name: 'Formato' }).selectOption('srt')
    await expect(window.getByText('Subtítulos con numeración')).toBeVisible()

    await action.click()

    const result = window.getByRole('heading', { name: 'Resultado' })
    await expect(result).toBeVisible({ timeout: 60_000 })
    const resultCard = window.locator('section', { has: result })
    await expect(resultCard.getByText(/muestra_transcription\.srt$/)).toBeVisible()
    await expect(resultCard.getByText('SRT', { exact: true })).toBeVisible()
    await expect(resultCard.getByText(/Se revisaron las ventas del trimestre/)).toBeVisible()

    // Rejecting a format the engine does not know happens before any work.
    await app.evaluate(({ dialog }) => {
      dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: ['C:\\tmp\\notas.txt'] })) as never
    })
    await window.getByRole('button', { name: 'Cambiar archivo' }).click()
    await expect(window.getByText(/formato no compatible/)).toBeVisible()
  } finally {
    await app.close()
  }
})
