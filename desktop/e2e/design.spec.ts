import { expect, test } from '@playwright/test'
import { launchApp } from './launch'

/**
 * The component page in both themes. It also leaves screenshots in
 * `test-results/` so a design change can be reviewed without opening the app.
 */
test('la página de componentes se ve en claro y en oscuro', async () => {
  const { app, window } = await launchApp({ page: 'dev' })

  try {
    await expect(window.getByRole('heading', { name: 'Componentes' })).toBeVisible()
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })

    const background = () =>
      window.evaluate(() => getComputedStyle(document.body).backgroundColor)

    // Theme buttons drive `data-theme` on <html>, which flips `color-scheme`.
    // The wait lets the 120 ms colour transition settle before the screenshot.
    await window.getByRole('button', { name: 'Claro', exact: true }).click()
    await expect(window.locator('html')).toHaveAttribute('data-theme', 'light')
    await window.waitForTimeout(250)
    const light = await background()
    await window.screenshot({ path: 'test-results/design-light.png' })

    await window.getByRole('button', { name: 'Oscuro', exact: true }).click()
    await expect(window.locator('html')).toHaveAttribute('data-theme', 'dark')
    await window.waitForTimeout(250)
    const dark = await background()
    await window.screenshot({ path: 'test-results/design-dark.png' })

    expect(light).not.toBe(dark)
    await expect(window.getByRole('button', { name: 'Oscuro', exact: true })).toHaveAttribute('aria-pressed', 'true')

    // Tabs follow the WAI-ARIA pattern: arrow keys move the selection.
    const transcript = window.getByRole('tab', { name: 'Transcripción' })
    await transcript.click()
    await expect(transcript).toHaveAttribute('aria-selected', 'true')
    await window.keyboard.press('ArrowRight')
    await expect(window.getByRole('tab', { name: 'Mejorada' })).toHaveAttribute('aria-selected', 'true')
    await expect(window.getByText('Transcripción mejorada con el glosario.')).toBeVisible()

    // A modal traps the page and Escape closes it.
    await window.getByRole('button', { name: 'Abrir diálogo' }).click()
    const dialog = window.getByRole('dialog')
    await expect(dialog).toBeVisible()
    await expect(dialog.getByRole('heading', { name: 'Cambiar nombre de la reunión' })).toBeVisible()
    await window.keyboard.press('Escape')
    await expect(dialog).toBeHidden()

    // Toasts appear and can be dismissed.
    await window.getByRole('button', { name: 'Toast normal' }).click()
    await expect(window.getByRole('status').filter({ hasText: 'Reunión guardada' })).toBeVisible()
    await window.getByRole('button', { name: 'Cerrar notificación' }).click()
    await expect(window.getByText('Reunión guardada')).toBeHidden()

    // The engine panel drives the daemon from the page.
    await window.getByRole('button', { name: 'Dispositivos' }).click()
    await expect(window.getByText('Altavoces (fake)')).toBeVisible()
  } finally {
    await app.close()
  }
})
