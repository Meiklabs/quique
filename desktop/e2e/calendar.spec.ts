import { expect, test } from '@playwright/test'
import { launchApp } from './launch'
import { seedMeetings } from './seed'

/** An ISO date-time in local time without an offset, which `Date.parse` reads as local. */
function localIso(date: Date): string {
  const pad = (value: number) => String(value).padStart(2, '0')
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
  )
}

function event(id: string, summary: string, start: Date, end: Date, link?: string) {
  return {
    id,
    summary,
    status: 'confirmed',
    start: { dateTime: localIso(start) },
    end: { dateTime: localIso(end) },
    ...(link ? { hangoutLink: link } : {}),
  }
}

test('una reunión que empieza avisa, se graba desde el aviso y se titula con su evento', async () => {
  const now = Date.now()
  const { app, window } = await launchApp({
    calendar: {
      items: [
        event('ahora', 'Comité de operaciones', new Date(now - 30_000), new Date(now + 60 * 60_000), 'https://meet.google.com/abc-defg-hij'),
        event('luego', 'Revisión con Andesur', new Date(now + 3 * 60 * 60_000), new Date(now + 4 * 60 * 60_000)),
      ],
    },
  })

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })

    // The next hours of the calendar, with the one that is on marked.
    const upcoming = window.getByRole('list', { name: 'Próximas reuniones' })
    await expect(upcoming.getByRole('listitem')).toHaveCount(2, { timeout: 20_000 })
    await expect(upcoming.getByRole('listitem').first()).toContainText('Ahora')
    await expect(window.getByText(/Se titulará «Comité de operaciones»/)).toBeVisible()

    // The event has a call link and has just started: the window says so.
    const banner = window.getByRole('alert').filter({ hasText: 'Empieza' })
    await expect(banner).toContainText('Comité de operaciones', { timeout: 20_000 })
    await banner.getByRole('button', { name: 'Grabar' }).click()

    await expect(window.getByText('GRABANDO', { exact: true })).toBeVisible({ timeout: 30_000 })
    await expect(banner).toHaveCount(0)
    await window.getByRole('button', { name: 'Detener y procesar' }).click()
    await expect(window.getByRole('heading', { name: 'Resultado de la reunión' })).toBeVisible({ timeout: 120_000 })

    // The library names it after the event, not after the model's proposal.
    await window.getByRole('button', { name: 'Reuniones' }).click()
    await window.getByRole('button', { name: /Comité de operaciones/ }).click()
    await expect(window.getByRole('heading', { name: 'Comité de operaciones', level: 2 })).toBeVisible()
    await expect(window.getByText(/Evento del calendario:/)).toContainText('Comité de operaciones')
  } finally {
    await app.close()
  }
})

test('las reuniones pasadas se vinculan con su evento y se pueden desvincular', async () => {
  const { app, window } = await launchApp({
    seed: seedMeetings,
    calendar: {
      items: [
        // The audio-only meeting was recorded at 08:00 on the 25th.
        event('daily', 'Daily de ventas', new Date(2026, 10, 25, 7, 55), new Date(2026, 10, 25, 8, 30)),
        // The complete one has a name written by hand, which still wins.
        event('cierre', 'Evento del cierre', new Date(2026, 10, 26, 9, 0), new Date(2026, 10, 26, 10, 0)),
      ],
    },
  })

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await window.getByRole('button', { name: 'Reuniones' }).click()
    await expect(window.getByText('2 reuniones')).toBeVisible({ timeout: 30_000 })

    await window.getByRole('button', { name: 'Titular con el calendario' }).click()
    await expect(window.getByRole('status').filter({ hasText: '2 reuniones quedaron vinculadas' })).toBeVisible({
      timeout: 20_000,
    })

    await expect(window.getByRole('button', { name: /Cierre del trimestre/ })).toBeVisible()
    await window.getByRole('button', { name: /Daily de ventas/ }).click()
    await expect(window.getByRole('heading', { name: 'Daily de ventas', level: 2 })).toBeVisible()

    // Unlinking gives the meeting its previous name back.
    await window.getByRole('button', { name: 'Desvincular' }).click()
    await expect(window.getByRole('heading', { name: '20261125_080000', level: 2 })).toBeVisible({ timeout: 20_000 })
  } finally {
    await app.close()
  }
})

test('sin calendario conectado, su integración pide las credenciales de Google', async () => {
  const { app, window } = await launchApp()

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await expect(window.getByRole('list', { name: 'Próximas reuniones' })).toHaveCount(0)

    await window.getByRole('button', { name: 'Integraciones' }).click()
    await window.getByRole('button', { name: 'Google Calendar: Sin conectar' }).click()
    await expect(window.getByRole('heading', { name: 'Google Calendar' }).first()).toBeVisible({ timeout: 20_000 })
    await window.getByRole('textbox', { name: 'Client ID' }).fill('no-es-un-cliente')
    await window.getByRole('button', { name: 'Usar estas credenciales' }).click()
    await expect(window.getByRole('alert').filter({ hasText: 'googleusercontent.com' })).toBeVisible()
  } finally {
    await app.close()
  }
})
