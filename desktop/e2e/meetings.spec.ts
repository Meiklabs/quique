import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { launchApp } from './launch'
import { seedAutoTitledMeeting, seedMeetings, seedUnmixedMeeting, seedWarnedMeeting } from './seed'

/**
 * The library against a seeded output root: list, detail tabs, markdown, audio
 * over `meik-audio://`, rename, transcribe and the Ctrl+K palette.
 */
test('sin reuniones la biblioteca propone el siguiente paso', async () => {
  const { app, window } = await launchApp()

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await window.getByRole('button', { name: 'Reuniones' }).click()

    // An empty library is the only chance to explain how meetings get there.
    await expect(window.getByText('Todavía no hay reuniones')).toBeVisible({ timeout: 30_000 })
    await window.getByRole('main').getByRole('button', { name: 'Grabar una reunión' }).click()
    await expect(window.getByRole('heading', { name: 'Captura', level: 1 })).toBeVisible()
  } finally {
    await app.close()
  }
})

test('una reunión sin audio mezclado se reproduce por pistas y se puede reparar', async () => {
  const { app, window } = await launchApp({
    seed: (root) => {
      seedMeetings(root)
      seedUnmixedMeeting(root)
    },
  })

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await window.getByRole('button', { name: 'Reuniones' }).click()
    await expect(window.getByText('3 reuniones')).toBeVisible({ timeout: 30_000 })

    // No mixed file: the two tracks play on their own instead of showing nothing.
    await window.getByRole('button', { name: /Reunión sin mezclar/ }).click()
    await expect(window.getByText('Esta reunión no tiene el audio mezclado')).toBeVisible()
    await expect(window.getByRole('button', { name: 'Reproducir audio' })).toHaveCount(2)
    // The track labels of the player: the participants row shows the same words.
    await expect(window.getByRole('paragraph').filter({ hasText: /^Yo$/ })).toBeVisible()
    await expect(window.getByRole('paragraph').filter({ hasText: /^Participantes$/ })).toBeVisible()

    // Repairing it writes the mixed file, and the folder goes back to one player.
    await window.getByRole('button', { name: 'Unir las pistas' }).click()
    await expect(window.getByText('Esta reunión no tiene el audio mezclado')).toHaveCount(0, { timeout: 60_000 })
    await expect(window.getByRole('button', { name: 'Reproducir audio' })).toHaveCount(1)
    await expect(window.getByText(/00:00:02$/)).toBeVisible({ timeout: 20_000 })
  } finally {
    await app.close()
  }
})

test('una reunión con la captura incompleta lo dice al abrirla', async () => {
  const { app, window } = await launchApp({
    seed: (root) => {
      seedMeetings(root)
      seedWarnedMeeting(root)
    },
  })

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await window.getByRole('button', { name: 'Reuniones' }).click()

    // The warning is a file next to the meeting, so it survives the toast that
    // warned during the recording.
    await window.getByRole('button', { name: /Reunión sin el otro participante/ }).click()
    await expect(window.getByText('La captura no salió completa')).toBeVisible()
    await expect(window.getByText(/El canal de SISTEMA no capturo audio/)).toBeVisible()
    await expect(window.getByRole('main').getByText('Grabación incompleta')).toBeVisible()

    // A meeting that recorded everything shows no such badge.
    await window.getByRole('button', { name: /Cierre del trimestre/ }).click()
    await expect(window.getByText('La captura no salió completa')).toHaveCount(0)
  } finally {
    await app.close()
  }
})

test('un informe se puede generar después, desde la biblioteca', async () => {
  const { app, window } = await launchApp({
    seed: (root) => {
      seedMeetings(root)
      seedWarnedMeeting(root)
    },
  })

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await window.getByRole('button', { name: 'Reuniones' }).click()

    // A meeting transcribed without a summary offers to write one now.
    await window.getByRole('button', { name: /Reunión sin el otro participante/ }).click()
    const tabs = window.getByRole('tablist', { name: 'Documentos de la reunión' })
    await expect(tabs.getByRole('tab')).toHaveText(['Transcripción', 'Notas'])
    await window.getByRole('button', { name: 'Generar informe y análisis' }).click()

    // The fake engine writes both documents and the tabs follow.
    await expect(tabs.getByRole('tab')).toHaveText(['Transcripción', 'Informe', 'Análisis', 'Notas'], {
      timeout: 30_000,
    })
    await expect(window.getByRole('button', { name: 'Generar informe y análisis' })).toHaveCount(0)

    // A meeting that already has both shows no such button.
    await window.getByRole('button', { name: /Cierre del trimestre/ }).click()
    await expect(window.getByRole('button', { name: /Generar (informe|el análisis)/ })).toHaveCount(0)
  } finally {
    await app.close()
  }
})

test('la biblioteca propone un nombre y respeta el que se puso a mano', async () => {
  const { app, window } = await launchApp({
    seed: (root) => {
      seedMeetings(root)
      seedAutoTitledMeeting(root)
    },
  })

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await window.getByRole('button', { name: 'Reuniones' }).click()

    // A meeting whose title is the derived sentence offers a real one.
    await window.getByRole('button', { name: /Estoy aquí en un co-work/ }).click()
    await window.getByRole('button', { name: 'Proponer nombre' }).click()

    // The fake provider answers with a fixed title and the list follows.
    await expect(window.getByRole('button', { name: /Ventas del trimestre y plan de lanzamiento/ })).toBeVisible({
      timeout: 30_000,
    })

    // A manual name is untouched: the engine refuses and says why.
    await window.getByRole('button', { name: /Cierre del trimestre/ }).click()
    await expect(window.getByRole('heading', { name: 'Cierre del trimestre', level: 2 })).toBeVisible()
    await window.getByRole('button', { name: 'Proponer nombre' }).click()
    await expect(window.getByText(/nombre puesto a mano/)).toBeVisible({ timeout: 30_000 })
    await expect(window.getByRole('heading', { name: 'Cierre del trimestre', level: 2 })).toBeVisible()
  } finally {
    await app.close()
  }
})

test('las etiquetas de una reunión se ponen en la ficha y filtran la biblioteca', async () => {
  const { app, window } = await launchApp({ seed: seedMeetings })

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await window.getByRole('button', { name: 'Reuniones' }).click()
    await expect(window.getByText('2 reuniones')).toBeVisible({ timeout: 30_000 })

    await window.getByRole('button', { name: /Cierre del trimestre/ }).click()
    await expect(window.getByRole('heading', { name: 'Cierre del trimestre', level: 2 })).toBeVisible()

    // Enter saves it without a button press, and the chip carries the name.
    // `list` makes the input a combobox, not a textbox: it offers the tags in use.
    const field = window.getByRole('combobox', { name: 'Añadir una etiqueta a la reunión' })
    await field.fill('Cliente Delta')
    await field.press('Enter')
    const remove = window.getByRole('button', { name: 'Quitar la etiqueta Cliente Delta' })
    await expect(remove).toBeVisible({ timeout: 20_000 })

    // The strip above the list offers it as a filter, and filtering narrows both
    // the list and the count.
    const strip = window.getByRole('group', { name: 'Filtrar por etiqueta' })
    await strip.getByRole('button', { name: 'Cliente Delta' }).click()
    await expect(window.getByText('1 de 2')).toBeVisible({ timeout: 20_000 })
    await expect(window.getByRole('button', { name: /20261125_080000/ })).toHaveCount(0)

    // Clearing the filter brings the other meeting back, and the tag survives
    // because it lives next to the meeting.
    await strip.getByRole('button', { name: 'Cliente Delta' }).click()
    await expect(window.getByText('2 reuniones')).toBeVisible({ timeout: 20_000 })
    await expect(remove).toBeVisible()
  } finally {
    await app.close()
  }
})

test('el buscador lee el índice y dice en qué minuto se dijo', async () => {
  const { app, window } = await launchApp({ seed: seedMeetings })

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await window.getByRole('button', { name: 'Reuniones' }).click()
    await expect(window.getByText('2 reuniones')).toBeVisible({ timeout: 30_000 })

    await window.keyboard.press('Control+K')
    await window.getByRole('combobox', { name: 'Buscar' }).fill('Andesur')

    // The words come from the transcript, and the answer says where and who.
    const hit = window.getByRole('option').filter({ hasText: 'Cierre del trimestre' })
    await expect(hit).toBeVisible({ timeout: 20_000 })
    await expect(hit).toContainText('12 min · Participante 1')
    await expect(hit).toContainText('Andesur')

    await window.keyboard.press('Enter')
    await expect(window.getByRole('heading', { name: 'Cierre del trimestre', level: 2 })).toBeVisible()
  } finally {
    await app.close()
  }
})

test('las notas de una reunión se escriben solas y el buscador las encuentra', async () => {
  const { app, window, outputRoot } = await launchApp({ seed: seedMeetings })

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await window.getByRole('button', { name: 'Reuniones' }).click()
    await window.getByRole('button', { name: /Cierre del trimestre/ }).click()

    const tabs = window.getByRole('tablist', { name: 'Documentos de la reunión' })
    await tabs.getByRole('tab', { name: 'Notas' }).click()
    const editor = window.getByRole('textbox', { name: 'Notas de la reunión' })
    await editor.fill('## Pendientes\n\n- Llamar a Camila por el presupuesto de marzo.\n')

    // Autosave: no button, just the state saying it happened.
    await expect(window.getByText('Guardado', { exact: true })).toBeVisible({ timeout: 20_000 })
    await expect(readFileSync(join(outputRoot, '20261126_091017', 'meeting.json'), 'utf8')).toContain(
      'Camila por el presupuesto',
    )

    // The preview renders the Markdown instead of showing it raw.
    await window.getByRole('button', { name: 'Vista previa' }).click()
    await expect(window.getByRole('heading', { name: 'Pendientes' })).toBeVisible()

    // And the words are searchable like anything that was said.
    await window.keyboard.press('Control+K')
    await window.getByRole('combobox', { name: 'Buscar' }).fill('Camila')
    const hit = window.getByRole('option').filter({ hasText: 'Cierre del trimestre' })
    await expect(hit).toBeVisible({ timeout: 20_000 })
    await expect(hit).toContainText('En tus notas')
  } finally {
    await app.close()
  }
})

test('los participantes se nombran, la transcripción y el buscador los usan y el informe se regenera', async () => {
  const { app, window, outputRoot } = await launchApp({ seed: seedMeetings })

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await window.getByRole('button', { name: 'Reuniones' }).click()
    await window.getByRole('button', { name: /Cierre del trimestre/ }).click()

    const voices = window.getByRole('group', { name: 'Participantes de la reunión' })
    await expect(voices).toContainText('Participante 1', { timeout: 20_000 })
    await voices.getByRole('button', { name: 'Nombrar' }).click()

    const dialog = window.getByRole('dialog', { name: 'Nombrar a los participantes' })
    await dialog.getByRole('textbox', { name: /^Participante 1 ·/ }).fill('Camila')
    await dialog.getByRole('button', { name: 'Guardar nombres' }).click()

    // The chip, the transcript on screen and the file all carry the name.
    await expect(voices).toContainText('Camila', { timeout: 20_000 })
    await expect(window.getByText(/\[Camila\] La renovación de Andesur/)).toBeVisible({ timeout: 20_000 })
    const folder = join(outputRoot, '20261126_091017')
    expect(readFileSync(join(folder, 'transcript_segments.md'), 'utf8')).toContain('**[Camila]** La renovación')

    // The report was written with the old label: offer to write it again.
    await expect(window.getByText(/se escribieron con los nombres anteriores/)).toBeVisible()
    await window.getByRole('button', { name: 'Regenerar con los nombres' }).click()
    await expect(window.getByText(/se escribieron con los nombres anteriores/)).toHaveCount(0, { timeout: 30_000 })
    expect(readFileSync(join(folder, 'meeting_report.anterior.md'), 'utf8')).toContain('Resumen ejecutivo')

    // The search says who said it by name.
    await window.keyboard.press('Control+K')
    await window.getByRole('combobox', { name: 'Buscar' }).fill('Andesur')
    const hit = window.getByRole('option').filter({ hasText: 'Cierre del trimestre' })
    await expect(hit).toContainText('12 min · Camila', { timeout: 20_000 })
  } finally {
    await app.close()
  }
})

test('la biblioteca lista, lee, reproduce y renombra reuniones', async () => {
  const { app, window } = await launchApp({ seed: seedMeetings })

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await window.getByRole('button', { name: 'Reuniones' }).click()

    // Both folders are listed; the one without a transcript says so.
    await expect(window.getByText('2 reuniones')).toBeVisible({ timeout: 30_000 })
    await expect(window.getByRole('button', { name: /Cierre del trimestre/ })).toBeVisible()
    await expect(window.getByRole('button', { name: /20261125_080000/ })).toBeVisible()

    await window.getByRole('button', { name: /Cierre del trimestre/ }).click()
    await expect(window.getByRole('heading', { name: 'Cierre del trimestre', level: 2 })).toBeVisible()

    // The tabs come from the flags the engine reports.
    const tabs = window.getByRole('tablist', { name: 'Documentos de la reunión' })
    await expect(tabs.getByRole('tab')).toHaveText(['Transcripción', 'Informe', 'Análisis', 'Notas'])
    await expect(window.getByText('Cerramos el trimestre con tres clientes nuevos')).toBeVisible()

    // The report renders as GFM: heading, paragraph and a real table.
    await tabs.getByRole('tab', { name: 'Informe' }).click()
    await expect(window.getByRole('heading', { name: 'Resumen ejecutivo' })).toBeVisible()
    await expect(window.getByRole('cell', { name: 'Andesur' })).toBeVisible()

    // Audio arrives over meik-audio://, so a real duration means the main
    // process served the file and its range handling did not break the header.
    await expect(window.getByRole('button', { name: 'Reproducir audio' })).toBeEnabled()
    await expect(window.getByText(/00:00:02$/)).toBeVisible({ timeout: 20_000 })

    // Rename rewrites the title file and the list follows.
    await window.getByRole('button', { name: 'Renombrar' }).click()
    const field = window.getByRole('textbox', { name: 'Nombre' })
    await field.fill('Cierre Q4')
    await window.getByRole('button', { name: 'Guardar' }).click()
    await expect(window.getByRole('button', { name: /Cierre Q4/ })).toBeVisible({ timeout: 20_000 })
    await expect(window.getByRole('heading', { name: 'Cierre Q4', level: 2 })).toBeVisible()

    // The folder with audio only offers the transcription instead of tabs.
    await window.getByRole('button', { name: /20261125_080000/ }).click()
    await expect(window.getByRole('heading', { name: '20261125_080000', level: 2 })).toBeVisible()
    await expect(window.getByText('Esta reunión solo tiene audio')).toBeVisible()

    await window.getByRole('button', { name: 'Transcribir audio' }).click()
    await window.getByRole('dialog').getByRole('button', { name: 'Transcribir' }).click()
    await expect(window.getByRole('tablist', { name: 'Documentos de la reunión' })).toBeVisible({ timeout: 60_000 })
    await expect(window.getByRole('heading', { name: 'Raw Meeting Transcript' })).toBeVisible({ timeout: 20_000 })

    // Ctrl+K finds a word that only appears inside a transcript.
    await window.keyboard.press('Control+K')
    const search = window.getByRole('combobox', { name: 'Buscar' })
    await search.fill('Andesur')
    const hit = window.getByRole('option', { name: /Cierre Q4/ })
    await expect(hit).toBeVisible({ timeout: 20_000 })
    await expect(hit).toContainText('Andesur')
    await window.keyboard.press('Enter')
    await expect(window.getByRole('heading', { name: 'Cierre Q4', level: 2 })).toBeVisible()

    // Deleting asks first: cancelling keeps the folder, confirming removes it.
    await window.getByRole('button', { name: 'Eliminar' }).click()
    const warning = window.getByRole('dialog', { name: 'Eliminar la reunión' })
    await expect(warning).toContainText('no se puede deshacer')
    await warning.getByRole('button', { name: 'Cancelar' }).click()
    await expect(window.getByRole('heading', { name: 'Cierre Q4', level: 2 })).toBeVisible()

    await window.getByRole('button', { name: 'Eliminar' }).click()
    await window
      .getByRole('dialog', { name: 'Eliminar la reunión' })
      .getByRole('button', { name: 'Eliminar definitivamente' })
      .click()
    await expect(window.getByText('1 reunión', { exact: true })).toBeVisible({ timeout: 20_000 })
    await expect(window.getByRole('heading', { name: 'Cierre Q4', level: 2 })).toBeHidden()
  } finally {
    await app.close()
  }
})
