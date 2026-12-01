import { useRef, type KeyboardEvent, type ReactNode } from 'react'
import { cx } from '../lib/cx'

export interface TabItem {
  id: string
  label: ReactNode
  /** Optional count or flag shown after the label. */
  badge?: ReactNode
}

export interface TabsProps {
  items: TabItem[]
  value: string
  onChange: (id: string) => void
  /** Accessible name for the tab list, e.g. "Secciones de la reunión". */
  label: string
  className?: string
}

const panelId = (id: string) => `tabpanel-${id}`
const tabId = (id: string) => `tab-${id}`

/** Roving tabindex plus arrow keys, as the WAI-ARIA tabs pattern expects. */
export function Tabs({ items, value, onChange, label, className }: TabsProps) {
  const list = useRef<HTMLDivElement>(null)

  const move = (event: KeyboardEvent<HTMLDivElement>, delta: number | 'first' | 'last') => {
    if (items.length === 0) return
    const currentIndex = Math.max(
      0,
      items.findIndex((item) => item.id === value),
    )
    const nextIndex =
      delta === 'first'
        ? 0
        : delta === 'last'
          ? items.length - 1
          : (currentIndex + delta + items.length) % items.length
    const next = items[nextIndex]
    if (!next) return
    event.preventDefault()
    onChange(next.id)
    list.current?.querySelector<HTMLButtonElement>(`#${tabId(next.id)}`)?.focus()
  }

  return (
    <div
      ref={list}
      role="tablist"
      aria-label={label}
      className={cx('flex items-center gap-1 border-b border-line', className)}
      onKeyDown={(event) => {
        switch (event.key) {
          case 'ArrowRight':
            move(event, 1)
            break
          case 'ArrowLeft':
            move(event, -1)
            break
          case 'Home':
            move(event, 'first')
            break
          case 'End':
            move(event, 'last')
            break
          default:
            break
        }
      }}
    >
      {items.map((item) => {
        const selected = item.id === value
        return (
          <button
            key={item.id}
            id={tabId(item.id)}
            role="tab"
            type="button"
            aria-selected={selected}
            aria-controls={panelId(item.id)}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(item.id)}
            className={cx(
              'relative -mb-px inline-flex items-center gap-1.5 border-b-2 px-2.5 py-2 text-[12.5px] font-medium transition-colors',
              'focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-accent',
              selected
                ? 'border-primary text-heading'
                : 'border-transparent text-muted hover:border-line hover:text-ink',
            )}
          >
            {item.label}
            {item.badge != null && (
              <span className="rounded-full bg-control px-1.5 text-[11px] text-muted">{item.badge}</span>
            )}
          </button>
        )
      })}
    </div>
  )
}

export function TabPanel({
  id,
  value,
  children,
  keepMounted = true,
}: {
  id: string
  value: string
  children: ReactNode
  /**
   * Keep an inactive panel in the DOM, hidden. Parsing and rendering a long
   * transcript is the expensive part of the pane, so switching tabs must not
   * throw it away and build it again.
   */
  keepMounted?: boolean
}) {
  const active = id === value
  if (!active && !keepMounted) return null
  return (
    <div
      role="tabpanel"
      id={panelId(id)}
      aria-labelledby={tabId(id)}
      tabIndex={active ? 0 : -1}
      hidden={!active}
      className="focus-visible:outline-none"
    >
      {children}
    </div>
  )
}
