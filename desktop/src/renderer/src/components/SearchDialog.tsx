import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import { cx } from '../lib/cx'
import { filterSearchItems } from '../lib/search'
import { Dialog } from './Overlay'
import { IconSearch } from './Icons'

export interface SearchItem {
  id: string
  label: string
  hint?: string
  /** A second line: why the item matched, with the matched words already marked. */
  subtitle?: ReactNode
  /**
   * Plain text the item matched on but does not show as its label — the
   * transcript snippet of an engine hit, for instance. Without it the palette
   * would throw away results that already matched.
   */
  keywords?: string
  icon?: ReactNode
}

export interface SearchDialogProps {
  open: boolean
  onClose: () => void
  onSelect: (id: string) => void
  items: SearchItem[]
  placeholder?: string
  emptyLabel?: string
  /** Fires on every keystroke, for the caller's own server-side search. */
  onQueryChange?: (query: string) => void
}

/**
 * The Ctrl+K palette: a query field, a filtered list and arrow-key selection.
 * Focus lives in the input; the highlight is tracked separately so typing never
 * steals it.
 */
export function SearchDialog({
  open,
  onClose,
  onSelect,
  items,
  placeholder = 'Buscar reuniones, ajustes…',
  emptyLabel = 'Sin resultados',
  onQueryChange,
}: SearchDialogProps) {
  const [query, setQuery] = useState('')
  const [highlighted, setHighlighted] = useState(0)
  const input = useRef<HTMLInputElement>(null)
  const listId = useId()

  const results = useMemo(() => filterSearchItems(items, query), [items, query])

  useEffect(() => {
    if (!open) return
    setQuery('')
    setHighlighted(0)
    input.current?.focus()
  }, [open])

  useEffect(() => {
    setHighlighted((current) => (current >= results.length ? 0 : current))
  }, [results.length])

  const choose = (id: string) => {
    onSelect(id)
    onClose()
  }

  return (
    <Dialog open={open} onClose={onClose} title="Buscar" width={520}>
      <div className="flex items-center gap-2 rounded-lg border border-line bg-bg px-2.5">
        <IconSearch className="shrink-0 text-muted" />
        <input
          ref={input}
          value={query}
          onChange={(event) => {
            setQuery(event.target.value)
            onQueryChange?.(event.target.value)
          }}
          onKeyDown={(event) => {
            if (event.key === 'ArrowDown') {
              event.preventDefault()
              setHighlighted((current) => (results.length === 0 ? 0 : (current + 1) % results.length))
            } else if (event.key === 'ArrowUp') {
              event.preventDefault()
              setHighlighted((current) =>
                results.length === 0 ? 0 : (current - 1 + results.length) % results.length,
              )
            } else if (event.key === 'Enter') {
              event.preventDefault()
              const target = results[highlighted]
              if (target) choose(target.id)
            }
          }}
          role="combobox"
          aria-expanded="true"
          aria-controls={listId}
          aria-activedescendant={results[highlighted] ? `${listId}-${results[highlighted].id}` : undefined}
          aria-label="Buscar"
          placeholder={placeholder}
          className="h-9 w-full bg-transparent text-[13px] text-ink outline-none placeholder:text-muted"
        />
      </div>

      <ul id={listId} role="listbox" aria-label="Resultados" className="mt-2 max-h-[46vh] overflow-auto">
        {results.length === 0 && <li className="px-2 py-6 text-center text-[12px] text-muted">{emptyLabel}</li>}
        {results.map((item, index) => (
          <li
            key={item.id}
            id={`${listId}-${item.id}`}
            role="option"
            aria-selected={index === highlighted}
            onMouseEnter={() => setHighlighted(index)}
            onClick={() => choose(item.id)}
            className={cx(
              'flex cursor-pointer items-start gap-2 rounded-lg px-2 py-1.5 text-[12.5px]',
              index === highlighted ? 'bg-accent-soft text-accent' : 'text-ink',
            )}
          >
            {item.icon && <span className="mt-0.5 shrink-0">{item.icon}</span>}
            <span className="min-w-0 flex-1">
              <span className="block truncate">{item.label}</span>
              {item.subtitle && (
                <span className="mt-0.5 block truncate text-[11px] text-muted">{item.subtitle}</span>
              )}
            </span>
            {item.hint && <span className="mt-0.5 shrink-0 text-[11.5px] text-muted">{item.hint}</span>}
          </li>
        ))}
      </ul>
    </Dialog>
  )
}
