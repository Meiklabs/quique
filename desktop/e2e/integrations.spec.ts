import { expect, test } from '@playwright/test'
import { launchApp } from './launch'

test('las integraciones se ven en tarjetas iguales, en color sólo las conectadas', async () => {
  // A calendar fixture makes Google Calendar the connected one.
  const { app, window } = await launchApp({ calendar: { items: [] } })

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await window.getByRole('button', { name: 'Integraciones' }).click()

    const grid = window.getByRole('list', { name: 'Integraciones' })
    const cards = grid.getByRole('listitem')
    await expect(cards).toHaveCount(10)

    // Same size for every card, whatever the length of its text.
    const boxes = await cards.evaluateAll((items) =>
      items.map((item) => {
        const box = item.firstElementChild!.getBoundingClientRect()
        return `${Math.round(box.width)}x${Math.round(box.height)}`
      }),
    )
    expect(new Set(boxes).size).toBe(1)

    // Colour only for the connected one; Supabase can be set up but is not.
    await expect(grid.getByRole('img', { name: 'Google Calendar' })).toHaveAttribute('data-active', 'true')
    await expect(grid.getByRole('img', { name: 'Supabase' })).toHaveAttribute('data-active', 'false')
    await expect(grid.getByRole('img', { name: 'Asana' })).toHaveAttribute('data-active', 'false')

    // What is not available is not a button, and says why on hover.
    const asana = cards.filter({ hasText: 'Asana' })
    await expect(asana.getByRole('button')).toHaveCount(0)
    await expect(asana).toContainText('Próximamente')
    const tooltip = asana.getByRole('tooltip')
    await expect(tooltip).toHaveCSS('opacity', '0')
    await asana.hover()
    await expect(tooltip).toHaveCSS('opacity', '1')

    // A card that can be set up opens its page, and the way back returns to the grid.
    await window.getByRole('button', { name: 'Supabase: Sin conectar' }).click()
    await expect(window.getByRole('textbox', { name: 'URL del proyecto' })).toBeVisible({ timeout: 20_000 })
    await window.getByRole('button', { name: 'Integraciones' }).last().click()
    await window.getByRole('button', { name: 'Google Calendar: Conectada' }).click()
    await expect(window.getByRole('combobox', { name: 'Cuando empieza una reunión con enlace' })).toBeVisible()
  } finally {
    await app.close()
  }
})
