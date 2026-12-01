import { expect, test } from '@playwright/test'
import { launchApp } from './launch'

/**
 * The shell: window, engine handshake, sidebar, sections, and the shortcuts.
 * Runs against `--fake`, so no GPU or microphone is needed.
 */
test('la ventana arranca, habla con el motor y responde a los atajos', async () => {
  const { app, window } = await launchApp()

  try {
    await expect(window).toHaveTitle('Quique')
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })

    const sidebar = window.getByRole('complementary', { name: 'Navegación principal' })
    await expect(sidebar).toBeVisible()
    await expect(sidebar.getByRole('button', { name: 'Captura' })).toHaveAttribute('aria-current', 'page')

    // The preload exposes the typed surface, not ipcRenderer.
    const surface = await window.evaluate(() => ({
      send: typeof window.meik?.engine?.send,
      hasIpc: 'ipcRenderer' in (window as unknown as Record<string, unknown>),
      hasRequire: 'require' in (window as unknown as Record<string, unknown>),
    }))
    expect(surface.send).toBe('function')
    expect(surface.hasIpc).toBe(false)
    expect(surface.hasRequire).toBe(false)

    // Sections come from the same list the sidebar renders.
    await window.getByRole('button', { name: 'Reuniones' }).click()
    await expect(window.getByRole('heading', { name: 'Reuniones', level: 1 })).toBeVisible()

    // Ctrl+K opens the palette; typing filters and Enter navigates.
    await window.keyboard.press('Control+K')
    const search = window.getByRole('combobox', { name: 'Buscar' })
    await expect(search).toBeVisible()
    await search.fill('glosario')
    await expect(window.getByRole('option', { name: /Glosario/ })).toBeVisible()
    await window.keyboard.press('Enter')
    await expect(window.getByRole('heading', { name: 'Glosario', level: 1 })).toBeVisible()

    // Ctrl+Shift+S hides the rail and reports it on the toggle.
    const toggle = window.getByRole('button', { name: /barra lateral/i })
    await expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await window.keyboard.press('Control+Shift+S')
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await window.keyboard.press('Control+Shift+S')
    await expect(toggle).toHaveAttribute('aria-expanded', 'true')

    // Ctrl+, reaches Settings from anywhere, and Ctrl+F lands on the library
    // filter from another section, not only from Reuniones.
    await window.keyboard.press('Control+Comma')
    await expect(window.getByRole('heading', { name: 'Ajustes', level: 1 })).toBeVisible()

    await window.keyboard.press('Control+F')
    await expect(window.getByRole('heading', { name: 'Reuniones', level: 1 })).toBeVisible()
    const filter = window.getByRole('textbox', { name: 'Filtrar reuniones' })
    await expect(filter).toBeFocused()
  } finally {
    await app.close()
  }
})
