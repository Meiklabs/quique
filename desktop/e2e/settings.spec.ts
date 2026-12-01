import { expect, test } from '@playwright/test'
import { launchApp } from './launch'

const openSettings = async (window: Awaited<ReturnType<typeof launchApp>>['window']) => {
  await window.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name: 'Ajustes' }).click()
  await expect(window.getByRole('heading', { name: 'Motor de voz' })).toBeVisible()
}

test('los ajustes muestran la configuración efectiva', async () => {
  const { app, window, outputRoot } = await launchApp()

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await openSettings(window)

    await expect(window.getByLabel('Proveedor')).toHaveValue('openrouter')
    await expect(window.getByText('Motor simulado (MEIK_FAKE)')).toBeVisible()
    // The effective output root is the one the engine was started with.
    await expect(window.getByText(outputRoot)).toBeVisible()

    // Nothing changed yet, so saving is not offered.
    await expect(window.getByRole('button', { name: 'Guardar' })).toBeDisabled()
  } finally {
    await app.close()
  }
})

test('un ajuste guardado llega al motor al reiniciarlo', async () => {
  const { app, window } = await launchApp()

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await openSettings(window)

    const model = window.getByLabel('Modelo', { exact: true })
    const before = await model.inputValue()
    expect(before).not.toBe('tiny')

    await model.fill('tiny')
    await window.getByRole('button', { name: 'Guardar' }).click()
    await expect(window.getByRole('status')).toContainText('Guardado')
    await expect(window.getByText('reinícialo para aplicarlos')).toBeVisible()

    // The engine reads its environment on start, so this is what proves the
    // value travelled: the settings it reports come from its own configuration.
    await window.getByRole('button', { name: 'Reiniciar ahora' }).click()
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await expect(model).toHaveValue('tiny')
    await expect(window.getByRole('button', { name: 'Guardar' })).toBeDisabled()
  } finally {
    await app.close()
  }
})

test('el catálogo de modelos muestra precio y contexto', async () => {
  const { app, window } = await launchApp()

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await openSettings(window)

    const model = window.getByLabel('Modelo de OpenRouter')
    // The fixture stands in for the endpoint, so the count is stable.
    await expect(window.getByText('2 modelos · recién actualizado')).toBeVisible()
    await expect(window.locator('datalist#openrouter-modelos option')).toHaveCount(2)

    await model.fill('meik/barato')
    await expect(window.getByText('Meik Barato · $0,60 / $2,40 por millón · 128k de contexto')).toBeVisible()

    // A free model says so instead of showing two zeros.
    await model.fill('meik/gratis')
    await expect(window.getByText('Meik Gratis · gratis · 32k de contexto')).toBeVisible()

    // An identifier the catalog does not know still works: models launch daily.
    await model.fill('meik/recien-salido')
    await expect(window.getByText('Escribe el identificador o elige uno de la lista')).toBeVisible()
  } finally {
    await app.close()
  }
})

test('una clave se guarda cifrada y se puede borrar', async () => {
  const { app, window } = await launchApp()

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await openSettings(window)

    const key = window.getByLabel('Clave de OpenRouter')
    await expect(key).toHaveAttribute('placeholder', 'Sin clave')

    await key.fill('sk-or-v1-prueba-123456')
    await window.getByRole('button', { name: 'Guardar' }).click()
    await expect(window.getByRole('status')).toContainText('Guardado')

    // The vault keeps the value: only its last characters come back to the window.
    await expect(key).toHaveAttribute('placeholder', 'Guardada …3456')
    await expect(key).toHaveValue('')

    await window.getByRole('button', { name: 'Borrar' }).click()
    await expect(window.getByText('Se borrará al guardar')).toBeVisible()
    await window.getByRole('button', { name: 'Guardar' }).click()
    await expect(window.getByRole('status')).toContainText('Guardado')
    await expect(key).toHaveAttribute('placeholder', 'Sin clave')
  } finally {
    await app.close()
  }
})
