import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { expect, test } from '@playwright/test'
import { launchApp } from './launch'
import { seedMeetings } from './seed'

test('un glosario por cliente se hereda por la etiqueta de la reunión', async () => {
  const { app, window, glossaryPath } = await launchApp({ seed: seedMeetings })

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await window.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name: 'Glosario' }).click()

    // A glossary of its own, named after the tag its meetings carry.
    await window.getByRole('button', { name: 'Cliente', exact: true }).click()
    await window.getByRole('textbox', { name: 'Nombre del glosario' }).fill('Minería')
    await window.getByRole('textbox', { name: 'Etiqueta de las reuniones' }).fill('Minería')
    await window.getByRole('button', { name: 'Añadir término' }).click()
    await window.getByRole('textbox', { name: 'Término' }).first().fill('Andesur')
    await window.getByRole('button', { name: 'Guardar' }).click()
    await expect(window.getByText('Guardado')).toBeVisible({ timeout: 20_000 })

    // The book is a file next to the general glossary, and it kept the tag.
    const book = JSON.parse(readFileSync(join(dirname(glossaryPath), 'glossaries.json'), 'utf8'))
    expect(book.glossaries).toHaveLength(1)
    expect(book.glossaries[0]).toMatchObject({
      name: 'Minería',
      tag: 'Minería',
      entries: [{ term: 'Andesur', variants: [] }],
    })

    // A meeting with that tag says which glossary it inherits.
    await window.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name: 'Reuniones' }).click()
    await window.getByRole('button', { name: /Cierre del trimestre/ }).click()
    const field = window.getByRole('combobox', { name: 'Añadir una etiqueta a la reunión' })
    await field.fill('Minería')
    await field.press('Enter')

    await expect(window.getByText('Glosario de Minería, heredado de la etiqueta')).toBeVisible({ timeout: 20_000 })
  } finally {
    await app.close()
  }
})

/** The glossary screen writes a real file, so the test uses a throwaway one. */
test('el glosario edita, guarda y avisa de los cambios sin guardar', async () => {  const { app, window, glossaryPath } = await launchApp()

  try {
    await expect(window.getByText('Motor listo')).toBeVisible({ timeout: 60_000 })
    await window.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name: 'Glosario' }).click()

    await expect(window.getByText('2 términos alimentan el prompt de Whisper')).toBeVisible()
    await expect(window.getByRole('textbox', { name: 'Término' }).first()).toHaveValue('Andesur')
    await expect(window.getByRole('textbox', { name: 'Variantes' }).first()).toHaveValue('andes sur')

    const save = window.getByRole('button', { name: 'Guardar' })
    await expect(save).toBeDisabled()

    // The search filters by term or variant and never edits the entries.
    const search = window.getByRole('textbox', { name: 'Buscar en el glosario' })
    const terms = window.getByRole('textbox', { name: 'Término' })
    await search.fill('ande')
    await expect(terms).toHaveCount(1)
    await expect(terms.first()).toHaveValue('Andesur')
    await expect(window.getByText('2 términos alimentan el prompt de Whisper · 1 coincidencia')).toBeVisible()
    await search.press('Escape')
    await expect(terms).toHaveCount(2)
    await search.fill('zzz')
    await expect(window.getByText('Sin coincidencias')).toBeVisible()
    await window.getByRole('button', { name: 'Ver todos los términos' }).click()
    await expect(terms).toHaveCount(2)
    await expect(save).toBeDisabled()

    await window.getByRole('button', { name: 'Añadir término' }).click()

    // A new row goes to the top; an empty row is not a change yet, filling it is.
    await expect(window.getByText('Guardado')).toBeVisible()
    await terms.nth(0).fill('Nimbus')
    await expect(window.getByText('Cambios sin guardar')).toBeVisible()
    await expect(save).toBeEnabled()

    await window.getByRole('textbox', { name: 'Variantes' }).nth(0).fill('nim bus, nimbos')
    await save.click()

    await expect(window.getByText('Guardado')).toBeVisible({ timeout: 20_000 })
    const written = readFileSync(glossaryPath, 'utf8')
    expect(written).toContain('Nimbus | nim bus, nimbos')
    expect(written).toContain('Andesur | andes sur')
    expect(written.indexOf('Nimbus')).toBeLessThan(written.indexOf('Andesur'))

    // Deleting a term is unsaved work until it is saved again.
    await window.getByRole('button', { name: 'Eliminar OKR' }).click()
    await expect(window.getByText('Cambios sin guardar')).toBeVisible()
    await save.click()
    await expect(window.getByText('Guardado')).toBeVisible({ timeout: 20_000 })
    expect(readFileSync(glossaryPath, 'utf8')).not.toContain('OKR')
  } finally {
    await app.close()
  }
})
