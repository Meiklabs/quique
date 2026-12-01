import { expect, test } from '@playwright/test'
import { launchApp } from './launch'

/**
 * The first run: the welcome, the choice it saves, and the fact that it does not
 * come back. The second launch reuses the profile on purpose, because that is
 * what a returning user is.
 */
test('el primer arranque recorre el onboarding y no vuelve a aparecer', async () => {
  const first = await launchApp({ firstRun: true })

  try {
    await expect(first.window.getByText('Bienvenido a Quique')).toBeVisible()
    await expect(first.window.getByRole('heading', { name: /Tres pasos/ })).toBeVisible()

    // Step 1 reports what the engine found, not what it hopes to find.
    await expect(first.window.getByText(/listo · Python/)).toBeVisible({ timeout: 60_000 })
    await expect(first.window.getByRole('main').getByText(first.outputRoot)).toBeVisible()
    await first.window.getByRole('button', { name: 'Siguiente' }).click()

    // Step 2 asks for the one thing the engine cannot guess.
    const provider = first.window.getByLabel('Proveedor')
    await expect(provider).toHaveValue('openrouter')
    await first.window.getByLabel('Clave', { exact: true }).fill('sk-or-v1-bienvenida-1234')
    await first.window.getByRole('button', { name: 'Siguiente' }).click()

    // Step 3 sums up what was just saved: the key came back as its last characters.
    await expect(first.window.getByText('guardada …1234')).toBeVisible()
    await first.window.getByRole('button', { name: /Grabar mi primera reunión/ }).click()
    await expect(first.window.getByRole('heading', { name: 'Captura', level: 1 })).toBeVisible({ timeout: 60_000 })
  } finally {
    await first.app.close()
  }

  const second = await launchApp({ profile: first.profile })
  try {
    await expect(second.window.getByRole('heading', { name: 'Captura', level: 1 })).toBeVisible({ timeout: 60_000 })
    await expect(second.window.getByText('Bienvenido a Quique')).toHaveCount(0)
    await expect(second.window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })

    // The key typed in the welcome is the one Ajustes knows about.
    await second.window.keyboard.press('Control+Comma')
    await expect(second.window.getByLabel('Clave de OpenRouter')).toHaveAttribute('placeholder', 'Guardada …1234')
  } finally {
    await second.app.close()
  }
})

test('saltar el onboarding también lo da por visto', async () => {
  const { app, window, profile } = await launchApp({ firstRun: true })

  try {
    await expect(window.getByText('Bienvenido a Quique')).toBeVisible()
    await window.getByRole('button', { name: 'Saltar' }).click()
    await expect(window.getByRole('heading', { name: 'Captura', level: 1 })).toBeVisible({ timeout: 60_000 })
  } finally {
    await app.close()
  }

  const again = await launchApp({ profile })
  try {
    await expect(again.window.getByRole('heading', { name: 'Captura', level: 1 })).toBeVisible({ timeout: 60_000 })
    await expect(again.window.getByText('Bienvenido a Quique')).toHaveCount(0)
  } finally {
    await again.app.close()
  }
})
