import { useEffect, useId, useMemo, useState } from 'react'
import { StatusPill } from '../components/Feedback'
import { IconChevronLeft } from '../components/Icons'
import { cx } from '../lib/cx'
import { BRAND_MARKS, type BrandKey } from '../lib/brandMarks'
import { INTEGRATIONS, integrationState, type Integration, type IntegrationState } from '../lib/integrations'
import type { CalendarController } from '../state/useCalendar'
import type { EngineSnapshot } from '../state/useEngine'
import { CalendarSettings } from './CalendarSettings'
import { SupabaseSettings, supabaseConnected } from './SupabaseSettings'

/**
 * A brand mark: in its colour while the integration is connected, in grey
 * otherwise. A black mark (Notion) follows the text colour so the dark theme
 * does not swallow it.
 */
export function BrandLogo({ brand, active, size = 24 }: { brand: BrandKey; active: boolean; size?: number }) {
  const mark = BRAND_MARKS[brand]
  const fill = active && mark.hex !== '#000000' ? mark.hex : 'currentColor'
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      role="img"
      aria-label={mark.title}
      data-active={active}
      className={cx(active ? 'text-heading' : 'text-muted opacity-60')}
    >
      <path d={mark.path} fill={fill} />
    </svg>
  )
}

const STATE_LABEL: Record<IntegrationState, string> = {
  connected: 'Conectada',
  disconnected: 'Sin conectar',
  soon: 'Próximamente',
}

/** Every card has the same size: the name is cut to one line and the summary to two. */
function IntegrationCard({
  integration,
  state,
  onOpen,
}: {
  integration: Integration
  state: IntegrationState
  onOpen: () => void
}) {
  const tooltipId = useId()
  const content = (
    <>
      <div className="flex items-start gap-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-xl border border-line bg-float">
          <BrandLogo brand={integration.brand} active={state === 'connected'} />
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-[13px] font-semibold text-heading">{integration.name}</p>
          <div className="mt-1">
            <StatusPill tone={state === 'connected' ? 'ok' : 'idle'}>{STATE_LABEL[state]}</StatusPill>
          </div>
        </div>
      </div>
      <p className="mt-2.5 line-clamp-2 text-[12px] leading-[1.45] text-muted">{integration.summary}</p>
    </>
  )
  const shape = 'relative flex h-[128px] w-full flex-col rounded-2xl border border-line bg-card p-3.5 text-left'

  if (state === 'soon') {
    return (
      // Not a button: there is nothing to open yet. It still takes the focus so
      // the keyboard can read why.
      <div
        tabIndex={0}
        aria-disabled="true"
        aria-describedby={tooltipId}
        className={cx(
          shape,
          'group cursor-default focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent',
        )}
      >
        {content}
        <span
          id={tooltipId}
          role="tooltip"
          className="pointer-events-none absolute -top-2 left-1/2 z-10 -translate-x-1/2 -translate-y-full rounded-md bg-heading px-2 py-1 text-[11px] font-medium whitespace-nowrap text-bg opacity-0 shadow transition-opacity duration-[var(--dur-micro)] group-hover:opacity-100 group-focus-visible:opacity-100"
        >
          Próximamente
        </span>
      </div>
    )
  }

  return (
    <button
      type="button"
      onClick={onOpen}
      aria-label={`${integration.name}: ${STATE_LABEL[state]}`}
      className={cx(
        shape,
        'transition-colors duration-[var(--dur-micro)] hover:border-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent',
      )}
    >
      {content}
    </button>
  )
}

/**
 * The services Quique connects to: one card each, in colour when connected.
 * A card that can be connected opens its page; the rest say "Próximamente".
 */
export function Integrations({ engine, calendar }: { engine: EngineSnapshot; calendar: CalendarController }) {
  const [open, setOpen] = useState<string | null>(null)

  useEffect(() => {
    if (!engine.settings && engine.status.kind === 'ready') void engine.send('settings.get')
  }, [engine.settings, engine.status.kind])

  const connected = useMemo(() => {
    const ids = new Set<string>()
    if (calendar.connected) ids.add('google-calendar')
    if (supabaseConnected(engine.settings?.supabase)) ids.add('supabase')
    return ids
  }, [calendar.connected, engine.settings])

  const selected = INTEGRATIONS.find((integration) => integration.id === open && integration.available) ?? null

  if (selected) {
    const state = integrationState(selected, connected)
    return (
      <div className="mx-auto w-full max-w-[820px] space-y-4 px-6 py-6">
        <button
          type="button"
          onClick={() => setOpen(null)}
          className="inline-flex items-center gap-1 rounded text-[12px] text-muted hover:text-accent focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
        >
          <IconChevronLeft size={13} /> Integraciones
        </button>
        <header className="flex items-center gap-3">
          <span className="grid size-12 shrink-0 place-items-center rounded-2xl border border-line bg-float">
            <BrandLogo brand={selected.brand} active={state === 'connected'} size={28} />
          </span>
          <div className="min-w-0">
            <h2 className="text-[17px] font-semibold text-heading">{selected.name}</h2>
            <p className="text-[12.5px] text-muted">{selected.summary}</p>
          </div>
        </header>
        {selected.id === 'google-calendar' && <CalendarSettings calendar={calendar} />}
        {selected.id === 'supabase' && <SupabaseSettings engine={engine} />}
      </div>
    )
  }

  // Room above the first row for the "Próximamente" tooltip.
  return (
    <div className="mx-auto w-full max-w-[880px] px-6 pt-10 pb-6">
      <ul aria-label="Integraciones" className="grid gap-3 [grid-template-columns:repeat(auto-fill,minmax(236px,1fr))]">
        {INTEGRATIONS.map((integration) => (
          <li key={integration.id}>
            <IntegrationCard
              integration={integration}
              state={integrationState(integration, connected)}
              onOpen={() => setOpen(integration.id)}
            />
          </li>
        ))}
      </ul>
    </div>
  )
}
