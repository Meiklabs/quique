import { useEffect, useMemo, useRef, useState, type ReactElement } from 'react'
import { Button } from './components/Button'
import { StatusPill, ToastHost } from './components/Feedback'
import { IconBook, IconIntegrations, IconMeetings, IconMicrophone, IconSettings, IconWave } from './components/Icons'
import { Shell, useWorkspaceShortcuts, type NavItem } from './components/Navigation'
import { SearchDialog, type SearchItem } from './components/SearchDialog'
import { useCalendar } from './state/useCalendar'
import { useEngine } from './state/useEngine'
import { Capture, type RecordRequest } from './screens/Capture'
import { Meetings } from './screens/Meetings'
import { Transcribe } from './screens/Transcribe'
import { Glossary } from './screens/Glossary'
import { Integrations } from './screens/Integrations'
import { Settings } from './screens/Settings'
import { GettingStarted } from './screens/GettingStarted'
import { Onboarding } from './screens/Onboarding'
import { formatMeetingDay, matchesMeeting } from './lib/meetings'
import { describeHit, splitSnippet } from './lib/search'
import type { AppInfo, EngineStatus } from '../../shared/protocol'
import type { CalendarEventInfo } from '../../shared/calendar'

/** The snippet with the matched words emphasised, keeping the protocol plain text. */
function SnippetText({ snippet }: { snippet: string }): ReactElement {
  return (
    <>
      {splitSnippet(snippet).map((part, index) =>
        part.match ? (
          <span key={index} className="font-semibold">
            {part.text}
          </span>
        ) : (
          <span key={index}>{part.text}</span>
        ),
      )}
    </>
  )
}

interface Section {
  id: string
  label: string
  icon: ReactElement
  title: string
  description: string
}

const SECTIONS: Section[] = [
  {
    id: 'capture',
    label: 'Captura',
    icon: <IconMicrophone />,
    title: 'Captura',
    description: 'Elegir las fuentes de audio, ver los medidores en vivo y grabar la reunión.',
  },
  {
    id: 'meetings',
    label: 'Reuniones',
    icon: <IconMeetings />,
    title: 'Reuniones',
    description: 'La biblioteca con transcripción, informe, análisis y el audio de cada reunión.',
  },
  {
    id: 'transcribe',
    label: 'Transcribir',
    icon: <IconWave />,
    title: 'Transcribir un archivo',
    description: 'Un audio o vídeo suelto a TXT, SRT, VTT o JSON, con el mismo motor de las reuniones.',
  },
  {
    id: 'glossary',
    label: 'Glosario',
    icon: <IconBook />,
    title: 'Glosario',
    description: 'Los términos que corrigen la transcripción antes de generar el resumen.',
  },
  {
    id: 'integrations',
    label: 'Integraciones',
    icon: <IconIntegrations />,
    title: 'Integraciones',
    description: 'Los servicios con los que Quique se conecta: calendario, registro del cliente y los que vienen.',
  },
  {
    id: 'settings',
    label: 'Ajustes',
    icon: <IconSettings />,
    title: 'Ajustes',
    description: 'Modelo, dispositivo, proveedor de resumen y umbrales de la captura.',
  },
]

const COMPONENTS_PAGE = '?dev=1'

export function App() {
  const engine = useEngine()
  const calendar = useCalendar()
  const [active, setActive] = useState('capture')
  const [recordRequest, setRecordRequest] = useState<RecordRequest | null>(null)
  const [collapsed, setCollapsed] = useState(() => window.innerWidth < 900)
  const [searching, setSearching] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')
  const [openRequest, setOpenRequest] = useState<{ dir: string; token: number } | null>(null)
  const [filterFocus, setFilterFocus] = useState(0)
  const [info, setInfo] = useState<AppInfo | null>(null)
  const [welcomeSeen, setWelcomeSeen] = useState(false)
  const searchTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const searchToken = useRef(0)

  // The welcome is decided once per launch: reading it from `app:info` keeps the
  // marker in the profile instead of in the renderer's memory.
  useEffect(() => {
    void window.meik.app.info().then(setInfo)
  }, [])

  const welcoming = info !== null && !info.onboardingDone && !welcomeSeen

  // An event with a call link is starting. "record" starts at once; "notify"
  // asks first. Either way the capture screen is where it happens.
  const record = (event: CalendarEventInfo) => {
    setActive('capture')
    setRecordRequest((previous) => ({ event, token: (previous?.token ?? 0) + 1 }))
    calendar.dismissStarting()
  }
  const starting = calendar.starting
  const engineState = engine.state?.state ?? 'idle'
  const engineBusy = ['starting', 'recording', 'stopping', 'processing'].includes(engineState)
  useEffect(() => {
    if (starting?.mode === 'record' && !engineBusy) record(starting.event)
  }, [starting?.token])

  const toggleSidebar = () => setCollapsed((current) => !current)
  const focusFilter = () => {
    setActive('meetings')
    setFilterFocus((token) => token + 1)
  }
  useWorkspaceShortcuts({
    onToggleSidebar: toggleSidebar,
    onSearch: () => setSearching(true),
    onFocusFilter: focusFilter,
    onOpenSettings: () => setActive('settings'),
  })

  const section = SECTIONS.find((item) => item.id === active) ?? SECTIONS[0]!
  const navItems: NavItem[] = SECTIONS.map((item) => ({ id: item.id, label: item.label, icon: item.icon }))

  // Full-text search inside the transcripts, debounced: the engine reads every
  // transcript on disk, so a keystroke should not trigger a scan.
  const onSearchQuery = (query: string) => {
    setSearchQuery(query)
    if (searchTimer.current) clearTimeout(searchTimer.current)
    if (query.trim().length < 3) return
    searchTimer.current = setTimeout(() => {
      // The engine answers from the search index; it never reads the files.
      void engine.send('search.query', { query: query.trim() })
    }, 250)
  }

  useEffect(() => () => {
    if (searchTimer.current) clearTimeout(searchTimer.current)
  }, [])

  const openMeeting = (dir: string) => {
    searchToken.current += 1
    setOpenRequest({ dir, token: searchToken.current })
    setActive('meetings')
  }

  const searchItems: SearchItem[] = useMemo(() => {
    const items: SearchItem[] = [
      ...SECTIONS.map((item) => ({ id: `section:${item.id}`, label: item.label, hint: 'Sección', icon: item.icon })),
      { id: 'components', label: 'Componentes', hint: 'Página de estilo' },
    ]
    if (!searchQuery.trim()) return items

    // The title and the tags are already in memory, so they answer instantly;
    // the engine adds the meetings that said the words and where they said them.
    const byDir = new Map<string, SearchItem>()
    for (const meeting of (engine.meetings?.meetings ?? []).filter((entry) => matchesMeeting(entry, searchQuery))) {
      const item: SearchItem = {
        id: `meeting:${meeting.dir}`,
        label: meeting.title,
        hint: formatMeetingDay(meeting.date),
        icon: <IconMeetings />,
      }
      byDir.set(meeting.dir, item)
      items.push(item)
    }

    const remote = engine.search?.query === searchQuery.trim() ? engine.search.results : []
    for (const result of remote) {
      const detail = describeHit(result)
      const snippet = result.snippet ? <SnippetText snippet={result.snippet} /> : undefined
      // The engine already matched; the palette must not filter it out again for
      // not having the word in its own title.
      const keywords = [result.title, result.snippet, ...result.tags].filter(Boolean).join(' ')
      const known = byDir.get(result.dir)
      if (known) {
        // Same meeting found by name and by content: keep one row and say both.
        known.subtitle = snippet
        known.keywords = keywords
        known.hint = detail ? [known.hint, detail].filter(Boolean).join(' · ') : known.hint
        continue
      }
      const item: SearchItem = {
        id: `meeting:${result.dir}`,
        label: result.title,
        hint: detail || formatMeetingDay(result.date),
        subtitle: snippet,
        keywords,
        icon: <IconMeetings />,
      }
      byDir.set(result.dir, item)
      items.push(item)
    }
    return items
  }, [engine.meetings, engine.search, searchQuery])

  const chooseSearchItem = (id: string) => {
    if (id === 'components') window.location.search = COMPONENTS_PAGE
    else if (id.startsWith('section:')) setActive(id.slice('section:'.length))
    else if (id.startsWith('meeting:')) openMeeting(id.slice('meeting:'.length))
  }

  const openComponents = () => {
    window.location.search = COMPONENTS_PAGE
  }

  return (
    <>
      <Shell
        items={navItems}
        active={active}
        onSelect={setActive}
        title={welcoming ? 'Bienvenido' : section.title}
        subtitle={welcoming ? 'Lo mínimo para grabar la primera reunión; el resto está en Ajustes.' : section.description}
        collapsed={collapsed}
        onToggleSidebar={toggleSidebar}
        onSearch={() => setSearching(true)}
        status={<EnginePill status={engine.status} />}
        sidebarFooter={
          <div className="flex items-center justify-between gap-2">
            <span>Quique 0.1.0</span>
            <button
              type="button"
              onClick={openComponents}
              className="rounded px-1 text-[11.5px] underline decoration-dotted hover:text-accent focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
            >
              Componentes
            </button>
          </div>
        }
      >
        {starting && (starting.mode === 'notify' || engineBusy) && !welcoming && (
          <div role="alert" className="border-b border-line bg-accent-soft px-4 py-2">
            <div className="mx-auto flex w-full max-w-[880px] flex-wrap items-center gap-2 text-[12.5px] text-written">
              <IconMeetings size={14} className="text-accent" />
              <span className="min-w-0 flex-1">
                Empieza <span className="font-medium">«{starting.event.title}»</span>
                {engineBusy ? '; ya hay una grabación o un proceso en curso.' : '.'}
              </span>
              {starting.event.link && (
                <Button size="sm" variant="ghost" onClick={() => window.open(starting.event.link!, '_blank')}>
                  Abrir enlace
                </Button>
              )}
              {!engineBusy && (
                <Button size="sm" variant="primary" onClick={() => record(starting.event)}>
                  <IconMicrophone size={12} /> Grabar
                </Button>
              )}
              <Button size="sm" variant="ghost" onClick={calendar.dismissStarting}>
                Ahora no
              </Button>
            </div>
          </div>
        )}
        {engine.status.kind === 'failed' ? (
          <GettingStarted message={engine.status.message} onRetry={() => void engine.restart()} />
        ) : welcoming ? (
          <Onboarding
            engine={engine}
            onFinish={(next) => {
              setWelcomeSeen(true)
              if (next) setActive(next)
            }}
          />
        ) : section.id === 'capture' ? (
          <Capture engine={engine} calendar={calendar} recordRequest={recordRequest} />
        ) : section.id === 'meetings' ? (
          <Meetings
            engine={engine}
            calendar={calendar}
            openRequest={openRequest}
            focusFilter={filterFocus}
            onNavigate={setActive}
          />
        ) : section.id === 'transcribe' ? (
          <Transcribe engine={engine} />
        ) : section.id === 'glossary' ? (
          <Glossary engine={engine} />
        ) : section.id === 'integrations' ? (
          <Integrations engine={engine} calendar={calendar} />
        ) : (
          <Settings engine={engine} />
        )}
      </Shell>

      <SearchDialog
        open={searching}
        onClose={() => setSearching(false)}
        items={searchItems}
        onQueryChange={onSearchQuery}
        onSelect={chooseSearchItem}
      />
      <ToastHost />
    </>
  )
}

export function EnginePill({ status }: { status: EngineStatus }) {
  switch (status.kind) {
    case 'ready':
      return <StatusPill tone="ok">Motor listo</StatusPill>
    case 'starting':
      return <StatusPill tone="live">Iniciando motor…</StatusPill>
    case 'failed':
      return <StatusPill tone="danger">Motor detenido</StatusPill>
    default:
      return <StatusPill tone="idle">Motor parado</StatusPill>
  }
}
