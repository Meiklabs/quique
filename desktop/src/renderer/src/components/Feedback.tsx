import { useSyncExternalStore, type ReactNode } from 'react'
import { cx } from '../lib/cx'
import { IconAlert, IconCheck, IconClose } from './Icons'

export type PillTone = 'idle' | 'ok' | 'warn' | 'danger' | 'live'

const PILL_TONES: Record<PillTone, string> = {
  idle: 'bg-control text-muted',
  ok: 'bg-accent-soft text-accent',
  warn: 'bg-warn-soft text-warn',
  danger: 'bg-danger-soft text-danger',
  live: 'bg-accent-soft text-accent',
}

export function StatusPill({ tone = 'idle', children }: { tone?: PillTone; children: ReactNode }) {
  return (
    <span
      className={cx(
        'inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[12px] font-medium',
        PILL_TONES[tone],
      )}
    >
      <span
        aria-hidden="true"
        className={cx('size-1.5 rounded-full bg-current', tone === 'live' && 'animate-pulse')}
      />
      {children}
    </span>
  )
}

export type ToastTone = 'info' | 'success' | 'danger'

export interface ToastItem {
  id: number
  title: string
  description?: string
  tone: ToastTone
}

const TOAST_LIFETIME_MS = 5000
let items: ToastItem[] = []
let nextId = 0
const listeners = new Set<() => void>()

function emitChange(): void {
  for (const listener of listeners) listener()
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

function getSnapshot(): ToastItem[] {
  return items
}

/** Show a toast; it dismisses itself, or the user can close it. */
export function toast(title: string, options: { tone?: ToastTone; description?: string } = {}): void {
  nextId += 1
  const item: ToastItem = { id: nextId, title, description: options.description, tone: options.tone ?? 'info' }
  items = [...items, item]
  emitChange()
  setTimeout(() => dismissToast(item.id), TOAST_LIFETIME_MS)
}

export function dismissToast(id: number): void {
  const next = items.filter((item) => item.id !== id)
  if (next.length === items.length) return
  items = next
  emitChange()
}

/** Render once, near the shell root. */
export function ToastHost() {
  const current = useSyncExternalStore(subscribe, getSnapshot, getSnapshot)

  return (
    <div
      className="pointer-events-none fixed inset-x-0 bottom-4 z-50 flex flex-col items-center gap-2 px-4"
      role="region"
      aria-label="Notificaciones"
    >
      {current.map((item) => (
        <div
          key={item.id}
          role={item.tone === 'danger' ? 'alert' : 'status'}
          className={cx(
            'toast-enter pointer-events-auto flex w-full max-w-[420px] items-start gap-2.5 rounded-xl border px-3 py-2.5 shadow-[var(--shadow)]',
            item.tone === 'danger'
              ? 'border-danger/40 bg-danger-soft text-danger'
              : 'border-line bg-float text-ink',
          )}
        >
          <span className="mt-0.5 shrink-0">
            {item.tone === 'danger' ? <IconAlert /> : <IconCheck />}
          </span>
          <div className="min-w-0 flex-1">
            <p className="text-[12.5px] font-medium">{item.title}</p>
            {item.description && <p className="mt-0.5 text-[12px] opacity-80">{item.description}</p>}
          </div>
          <button
            type="button"
            onClick={() => dismissToast(item.id)}
            aria-label="Cerrar notificación"
            className="rounded p-0.5 opacity-60 hover:opacity-100 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
          >
            <IconClose size={14} />
          </button>
        </div>
      ))}
    </div>
  )
}
