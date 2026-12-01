import { useEffect, useMemo, useRef, useState } from 'react'
import { Button, IconButton } from '../components/Button'
import { StatusPill } from '../components/Feedback'
import { TextInput } from '../components/Form'
import { IconAlert, IconBook, IconClose, IconPlus, IconRefresh, IconSearch } from '../components/Icons'
import { Card, DescriptionRow, EmptyState } from '../components/Surfaces'
import { filterSearchItems } from '../lib/search'
import type { ClientGlossary, GlossaryEntry } from '../../../shared/protocol'
import type { EngineSnapshot } from '../state/useEngine'

/** The id of the general glossary, which is not in the client book. */
const GENERAL = 'general'

/**
 * What "saved" means for a glossary: its entries, and for a client glossary also
 * the name and the tag that decide which meetings inherit it.
 */
function signatureOf(entries: GlossaryEntry[], source: ClientGlossary | null): string {
  return source
    ? JSON.stringify({ name: source.name, tag: source.tag, entries })
    : JSON.stringify(entries)
}

interface Row {
  id: number
  term: string
  /** Comma-separated, the way `core/config.py` stores the variants. */
  variants: string
}

function rowsFrom(entries: GlossaryEntry[], nextId: () => number): Row[] {
  return entries.map((entry) => ({ id: nextId(), term: entry.term, variants: entry.variants.join(', ') }))
}

function entriesFrom(rows: Row[]): GlossaryEntry[] {
  return rows
    .map((row) => ({
      term: row.term.trim(),
      variants: row.variants
        .split(',')
        .map((variant) => variant.trim())
        .filter(Boolean),
    }))
    .filter((entry) => entry.term.length > 0)
}

/** Keep the rows whose term or variants match every word of the query. */
export function filterGlossaryRows(rows: Row[], query: string): Row[] {
  return filterSearchItems(
    rows.map((row) => ({ ...row, label: row.term, hint: row.variants })),
    query,
  )
}

/** The words that bias the transcription, and the list the prompt is built from. */
export function Glossary({ engine }: { engine: EngineSnapshot }) {
  const [selection, setSelection] = useState<string>(GENERAL)
  const [clients, setClients] = useState<ClientGlossary[]>([])
  const [rows, setRows] = useState<Row[]>([])
  const [loaded, setLoaded] = useState<string>('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const nextId = useRef(1)
  const requested = useRef(false)

  const newId = () => {
    const id = nextId.current
    nextId.current += 1
    return id
  }

  useEffect(() => {
    if (engine.status.kind !== 'ready' || requested.current) return
    requested.current = true
    void engine.send('glossary.list')
    void engine.send('glossaries.list')
  }, [engine])

  const client = clients.find((item) => item.id === selection) ?? null
  const isGeneral = selection === GENERAL

  // One place that decides what the editor shows, so switching glossary, saving
  // and the engine's answer all land on the same baseline.
  const seed = (entries: GlossaryEntry[], source: ClientGlossary | null) => {
    const fresh = rowsFrom(entries, newId)
    setRows(fresh)
    setLoaded(signatureOf(entriesFrom(fresh), source))
    setSaving(false)
  }

  // The engine's answer for the general file is the baseline for it.
  useEffect(() => {
    if (!engine.glossary || !isGeneral) return
    seed(engine.glossary.entries, null)
    // The seed depends on which glossary is selected, not on the rows.
  }, [engine.glossary, isGeneral])

  useEffect(() => {
    if (!engine.glossaries) return
    setClients(engine.glossaries.glossaries)
    // A glossary that was deleted elsewhere must not leave the editor on it.
    if (selection !== GENERAL && !engine.glossaries.glossaries.some((item) => item.id === selection)) {
      setSelection(GENERAL)
      return
    }
    const updated = engine.glossaries.glossaries.find((item) => item.id === selection)
    if (updated) seed(updated.entries, updated)
  }, [engine.glossaries])

  // Switching to another glossary starts from that one, with nothing pending.
  const select = (id: string) => {
    setSelection(id)
    setQuery('')
    setError(null)
    if (id === GENERAL) {
      seed(engine.glossary?.entries ?? [], null)
      return
    }
    const other = clients.find((item) => item.id === id) ?? null
    seed(other?.entries ?? [], other)
  }

  useEffect(() => {
    if (engine.lastFailure) {
      setSaving(false)
      setError(engine.lastFailure.message)
    }
  }, [engine.lastFailure])

  const current = useMemo(() => entriesFrom(rows), [rows])
  // Filtering only hides rows; `rows` stays the source of truth for saving.
  const visibleRows = useMemo(() => filterGlossaryRows(rows, query), [rows, query])
  const filtering = query.trim().length > 0
  const dirty = signatureOf(current, client) !== loaded
  const duplicates = useMemo(() => {
    const seen = new Set<string>()
    const repeated = new Set<string>()
    for (const entry of current) {
      const key = entry.term.toLowerCase()
      if (seen.has(key)) repeated.add(entry.term)
      seen.add(key)
    }
    return [...repeated]
  }, [current])

  const update = (id: number, patch: Partial<Row>) => {
    setError(null)
    setRows((list) => list.map((row) => (row.id === id ? { ...row, ...patch } : row)))
  }

  const updateClient = (patch: Partial<ClientGlossary>) => {
    setError(null)
    setClients((list) => list.map((item) => (item.id === selection ? { ...item, ...patch } : item)))
  }

  const save = async () => {
    setSaving(true)
    setError(null)
    if (isGeneral) {
      const ok = await engine.send('glossary.save', { entries: current })
      if (!ok) setSaving(false)
      return
    }
    // The book is saved whole: the engine keeps the glossary ids and tags, and
    // replacing one list in a book of five must not forget the other four.
    const book = clients.map((item) => (item.id === selection ? { ...item, entries: current } : item))
    const ok = await engine.send('glossaries.save', { glossaries: book })
    if (!ok) setSaving(false)
  }

  const addClient = async () => {
    const taken = new Set(clients.map((item) => item.id))
    let index = clients.length + 1
    while (taken.has(`cliente-${index}`)) index += 1
    const fresh: ClientGlossary = { id: `cliente-${index}`, name: `Cliente ${index}`, tag: '', entries: [] }
    const book = [...clients, fresh]
    setClients(book)
    setSelection(fresh.id)
    setRows([])
    setLoaded(signatureOf([], fresh))
    setError(null)
    setSaving(true)
    if (!(await engine.send('glossaries.save', { glossaries: book }))) setSaving(false)
  }

  const removeClient = async () => {
    if (isGeneral) return
    const book = clients.filter((item) => item.id !== selection)
    setSaving(true)
    if (await engine.send('glossaries.save', { glossaries: book })) {
      setClients(book)
      setSelection(GENERAL)
      seed(engine.glossary?.entries ?? [], null)
    } else {
      setSaving(false)
    }
  }

  return (
    <div className="mx-auto w-full max-w-[820px] space-y-4 px-6 py-6">
      <Card
        title="Glosario"
        subtitle={
          isGeneral
            ? 'Los términos que toda transcripción debe reconocer'
            : 'Los términos de un cliente: solo se usan en sus reuniones'
        }
        actions={
          <>
            {!isGeneral && (
              <Button size="sm" variant="ghost" onClick={() => void removeClient()} disabled={saving}>
                <IconClose size={13} /> Eliminar glosario
              </Button>
            )}
            <Button
              size="sm"
              onClick={() => {
                void engine.send('glossary.list')
                void engine.send('glossaries.list')
              }}
              disabled={saving}
            >
              <IconRefresh size={13} /> Recargar
            </Button>
            <Button size="sm" variant="primary" onClick={() => void save()} disabled={!dirty || saving}>
              {saving ? 'Guardando…' : 'Guardar'}
            </Button>
          </>
        }
      >
        <div className="mb-3 flex flex-wrap items-center gap-1.5" role="group" aria-label="Glosarios">
          <Button
            size="sm"
            variant={isGeneral ? 'secondary' : 'ghost'}
            aria-pressed={isGeneral}
            onClick={() => select(GENERAL)}
            disabled={saving}
          >
            General
          </Button>
          {clients.map((item) => (
            <Button
              key={item.id}
              size="sm"
              variant={item.id === selection ? 'secondary' : 'ghost'}
              aria-pressed={item.id === selection}
              onClick={() => select(item.id)}
              disabled={saving}
            >
              {item.name}
              {item.tag && <span className="text-[10.5px] text-muted">#{item.tag}</span>}
            </Button>
          ))}
          <Button size="sm" variant="ghost" onClick={() => void addClient()} disabled={saving}>
            <IconPlus size={12} /> Cliente
          </Button>
        </div>

        {!isGeneral && client && (
          <div className="mb-3 grid gap-2 sm:grid-cols-2">
            <TextInput
              label="Nombre del glosario"
              value={client.name}
              onChange={(value) => updateClient({ name: value })}
              placeholder="Minería"
              disabled={saving}
            />
            <TextInput
              label="Etiqueta de las reuniones"
              value={client.tag}
              onChange={(value) => updateClient({ tag: value })}
              placeholder="Minería"
              hint="Las reuniones con esta etiqueta heredan estos términos"
              disabled={saving}
            />
          </div>
        )}

        {engine.glossary ? (
          <>
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                onClick={() => {
                  setError(null)
                  setQuery('')
                  setRows((list) => [{ id: newId(), term: '', variants: '' }, ...list])
                }}
                disabled={saving}
              >
                <IconPlus size={13} /> Añadir término
              </Button>
              <div className="ml-auto flex w-full min-w-0 items-center gap-1.5 sm:w-auto sm:max-w-[300px] sm:flex-1">
                <div className="flex h-[30px] min-w-0 flex-1 items-center gap-2 rounded-lg border border-line bg-bg px-2.5 focus-within:outline-2 focus-within:outline-offset-1 focus-within:outline-accent">
                  <IconSearch size={13} className="shrink-0 text-muted" />
                  <input
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === 'Escape') setQuery('')
                    }}
                    aria-label="Buscar en el glosario"
                    placeholder="Buscar término o variante"
                    disabled={saving}
                    className="h-full min-w-0 flex-1 bg-transparent text-[12.5px] text-ink placeholder:text-muted focus:outline-none disabled:opacity-45"
                  />
                  {filtering && (
                    <IconButton label="Limpiar búsqueda" onClick={() => setQuery('')} className="-mr-1.5">
                      <IconClose size={12} />
                    </IconButton>
                  )}
                </div>
              </div>
            </div>

            <div className="mb-3 flex flex-wrap items-center gap-2">
              <StatusPill tone={dirty ? 'warn' : 'ok'}>
                {dirty ? 'Cambios sin guardar' : 'Guardado'}
              </StatusPill>
              <span className="text-[11.5px] text-muted">
                {current.length} {current.length === 1 ? 'término alimenta' : 'términos alimentan'} el prompt de
                Whisper
                {filtering &&
                  ` · ${visibleRows.length} ${visibleRows.length === 1 ? 'coincidencia' : 'coincidencias'}`}
              </span>
            </div>

            {rows.length === 0 ? (
              <EmptyState
                icon={<IconBook />}
                title="El glosario está vacío"
                description="Añade los nombres propios, siglas y productos que la transcripción debe escribir bien."
              />
            ) : visibleRows.length === 0 ? (
              <EmptyState
                icon={<IconSearch />}
                title="Sin coincidencias"
                description={`Ningún término ni variante coincide con «${query.trim()}».`}
                action={
                  <Button size="sm" onClick={() => setQuery('')}>
                    Ver todos los términos
                  </Button>
                }
              />
            ) : (
              <div className="space-y-2">
                <div className="grid grid-cols-[1fr_1.4fr_26px] gap-2 text-[10.5px] font-semibold uppercase tracking-wide text-muted">
                  <span>Término</span>
                  <span>Variantes (separadas por comas)</span>
                  <span />
                </div>
                {visibleRows.map((row) => (
                  <div key={row.id} className="grid grid-cols-[1fr_1.4fr_26px] items-center gap-2">
                    <TextInput
                      label="Término"
                      hideLabel
                      value={row.term}
                      onChange={(value) => update(row.id, { term: value })}
                      placeholder="Andesur"
                      disabled={saving}
                    />
                    <TextInput
                      label="Variantes"
                      hideLabel
                      value={row.variants}
                      onChange={(value) => update(row.id, { variants: value })}
                      placeholder="andes sur, andesul"
                      disabled={saving}
                    />
                    <IconButton
                      label={`Eliminar ${row.term || 'término'}`}
                      onClick={() => {
                        setError(null)
                        setRows((list) => list.filter((item) => item.id !== row.id))
                      }}
                      disabled={saving}
                    >
                      <IconClose size={14} />
                    </IconButton>
                  </div>
                ))}
              </div>
            )}

            {duplicates.length > 0 && (
              <p className="mt-3 flex items-center gap-1.5 text-[12px] text-warn">
                <IconAlert size={14} /> Repetido: {duplicates.join(', ')}.
              </p>
            )}
            {error && (
              <p className="mt-3 flex items-center gap-1.5 text-[12px] text-danger">
                <IconAlert size={14} /> {error}
              </p>
            )}

            <div className="mt-4 border-t border-line pt-3">
              <DescriptionRow label="Archivo" mono>
                {isGeneral ? engine.glossary.path : engine.glossaries?.path ?? engine.glossary.path}
              </DescriptionRow>
            </div>
          </>
        ) : (
          <p className="py-6 text-center text-[12px] text-muted">Leyendo el glosario…</p>
        )}
      </Card>
    </div>
  )
}
