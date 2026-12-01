import { useEffect, useMemo, useRef, useState } from 'react'
import { AudioPlayer } from '../components/AudioPlayer'
import { Button, IconButton } from '../components/Button'
import { StatusPill } from '../components/Feedback'
import { TextInput } from '../components/Form'
import { IconAlert, IconBook, IconClose, IconCopy, IconFolder, IconMeetings, IconMicrophone, IconPencil, IconPlus, IconRefresh, IconTag, IconTrash, IconUsers, IconWand, IconWave } from '../components/Icons'
import { Markdown } from '../components/Markdown'
import { ConfirmDialog, Dialog } from '../components/Overlay'
import { ProgressIndicator } from '../components/ProgressIndicator'
import { Card, EmptyState, Skeleton } from '../components/Surfaces'
import { Tabs, TabPanel } from '../components/Tabs'
import { DOCUMENT_TITLES, collectTags, formatDuration, formatMeetingDay, formatMeetingTime, playableAudio } from '../lib/meetings'
import { useSince } from '../lib/elapsed'
import { cx } from '../lib/cx'
import { useMeetings, type MeetingsController, type NotesState } from '../state/useMeetings'
import type { CalendarController } from '../state/useCalendar'
import type { EngineSnapshot } from '../state/useEngine'
import type { MeetingSummary, Speaker } from '../../../shared/protocol'

/** The engine's own limits, mirrored so the box can stop before a rejected round trip. */
const MAX_TAGS = 20
const MAX_TAG_LENGTH = 32
const MAX_PARTICIPANT_NAME = 60
/** What would break the `[label]` the transcripts are parsed by; the engine refuses it too. */
const FORBIDDEN_NAME_CHARACTERS = /[[\]*`]/

type PendingAction = 'delete' | 'summarize' | 'title' | 'tags' | 'participants' | 'calendar'

export interface MeetingsProps {
  engine: EngineSnapshot
  /** A meeting to open, typically chosen from the Ctrl+K palette. */
  openRequest?: { dir: string; token: number } | null
  /** Bumped by Ctrl+F; the filter takes the focus each time it changes. */
  focusFilter?: number
  /** Named section the empty library offers as a next step. */
  onNavigate?: (section: string) => void
  calendar?: CalendarController
}

/** The library: every meeting on the left, the selected one on the right. */
export function Meetings({ engine, calendar, openRequest, focusFilter, onNavigate }: MeetingsProps) {
  const library = useMeetings(engine)
  const [renaming, setRenaming] = useState(false)
  const [confirming, setConfirming] = useState<'transcribe' | 'optimize' | 'delete' | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  // Which action is waiting for an answer, so a failure from the engine knows
  // where to be reported. Without this a refused action was completely silent.
  const pendingAction = useRef<PendingAction | null>(null)

  const selected = library.selected

  // The engine answers an action either with the new library or with a failure
  // (a locked file, a name written by hand); the dialog is closed by then.
  useEffect(() => {
    const failure = engine.lastFailure
    if (!failure || pendingAction.current === null) return
    if (pendingAction.current === 'calendar') setMatching(false)
    pendingAction.current = null
    setActionError(failure.message)
  }, [engine.lastFailure])

  // The palette can ask for any meeting; the token makes a repeat work.
  useEffect(() => {
    if (openRequest) library.select(openRequest.dir)
  }, [openRequest?.token])

  const startAction = (kind: Exclude<PendingAction, 'delete'>) => {
    pendingAction.current = kind
    setActionError(null)
  }

  // Past meetings: one read of the calendar for the whole period the library
  // covers, and the engine links each meeting to the event it was recorded in.
  const [matching, setMatching] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const matchCalendar = async () => {
    if (!calendar || library.meetings.length === 0) return
    setMatching(true)
    setActionError(null)
    setNotice(null)
    const oldest = Math.min(...library.meetings.map((meeting) => new Date(meeting.date).getTime()))
    const events = await calendar.events(new Date(oldest - 24 * 60 * 60 * 1000), new Date())
    if (events === null) {
      setMatching(false)
      setActionError(calendar.error ?? 'No se pudo leer el calendario.')
      return
    }
    pendingAction.current = 'calendar'
    await engine.send('meetings.matchCalendar', { events })
  }
  useEffect(() => {
    const matched = engine.calendarMatched
    if (!matched) return
    setMatching(false)
    pendingAction.current = null
    setNotice(
      matched.linked.length === 0
        ? 'Ninguna reunión sin evento coincide con tu calendario.'
        : matched.linked.length === 1
          ? 'Una reunión quedó vinculada con su evento del calendario.'
          : `${matched.linked.length} reuniones quedaron vinculadas con su evento del calendario.`,
    )
  }, [engine.calendarMatched])

  return (
    <div className="flex h-full min-h-0">
      <LibraryList
        library={library}
        focusFilter={focusFilter}
        onMatchCalendar={calendar?.connected ? () => void matchCalendar() : undefined}
        matching={matching}
      />

      <div className="min-w-0 flex-1 overflow-auto">
        {notice && (
          <div role="status" className="border-b border-line bg-accent-soft px-4 py-2">
            <p className="mx-auto flex w-full max-w-[820px] items-start gap-1.5 text-[12px] text-written">
              <IconMeetings size={13} className="mt-0.5 shrink-0 text-accent" />
              <span className="min-w-0 flex-1">{notice}</span>
              <IconButton label="Descartar el aviso" className="shrink-0" onClick={() => setNotice(null)}>
                <IconClose size={12} />
              </IconButton>
            </p>
          </div>
        )}
        {actionError && (
          <div className="border-b border-line bg-warn-soft px-4 py-2">
            <p className="mx-auto flex w-full max-w-[820px] items-start gap-1.5 text-[12px] text-warn">
              <IconAlert size={13} className="mt-0.5 shrink-0" />
              <span className="min-w-0 flex-1">{actionError}</span>
              <IconButton label="Descartar el aviso" className="shrink-0" onClick={() => setActionError(null)}>
                <IconClose size={12} />
              </IconButton>
            </p>
          </div>
        )}
        {selected ? (
          <MeetingDetail
            meeting={selected}
            library={library}
            engine={engine}
            onRename={() => setRenaming(true)}
            onTranscribe={() => setConfirming('transcribe')}
            onOptimize={() => setConfirming('optimize')}
            onDelete={() => setConfirming('delete')}
            onStartAction={startAction}
          />
        ) : (
          <EmptyState
            className="h-full"
            icon={<IconWave />}
            title={library.meetings.length === 0 ? 'Todavía no hay reuniones' : 'Elige una reunión'}
            description={
              library.meetings.length === 0
                ? 'Graba una reunión desde Captura o transcribe un archivo suelto: aparecerá aquí con su transcripción, su informe y su audio.'
                : 'Selecciona una reunión de la lista para leer su transcripción, el informe y el análisis.'
            }
            action={
              library.meetings.length === 0 && onNavigate ? (
                <div className="flex flex-wrap items-center justify-center gap-2">
                  <Button size="sm" variant="primary" onClick={() => onNavigate('capture')}>
                    <IconMicrophone size={13} /> Grabar una reunión
                  </Button>
                  <Button size="sm" onClick={() => onNavigate('transcribe')}>
                    <IconWave size={13} /> Transcribir un archivo
                  </Button>
                </div>
              ) : null
            }
          />
        )}
      </div>

      <RenameDialog
        key={selected?.dir ?? 'none'}
        open={renaming && selected !== null}
        title={selected?.title ?? ''}
        onCancel={() => setRenaming(false)}
        onConfirm={async (title) => {
          if (selected) await library.rename(selected.dir, title)
          setRenaming(false)
        }}
      />

      <ConfirmDialog
        open={confirming === 'transcribe'}
        title="Transcribir el audio guardado"
        description={
          selected?.hasTranscript
            ? 'Esta reunión ya tiene transcripción; el motor se negará a sobrescribirla.'
            : 'El motor transcribirá el audio guardado y añadirá la transcripción y el informe a la carpeta.'
        }
        confirmLabel="Transcribir"
        onCancel={() => setConfirming(null)}
        onConfirm={() => {
          if (selected) void library.transcribe(selected.dir)
          setConfirming(null)
        }}
      />

      <ConfirmDialog
        open={confirming === 'optimize'}
        title="Convertir el audio a MP3"
        description="Se convertirán los WAV de la carpeta a MP3 y se borrarán los WAV que se validen. Los que fallen se conservan."
        confirmLabel="Convertir"
        onCancel={() => setConfirming(null)}
        onConfirm={() => {
          if (selected) void library.optimize(selected.dir)
          setConfirming(null)
        }}
      />

      <ConfirmDialog
        open={confirming === 'delete'}
        danger
        title="Eliminar la reunión"
        description={
          <>
            Se borrará para siempre la carpeta <span className="font-mono">{selected?.dir}</span> con su audio,
            transcripciones, informe y análisis. Esta acción no se puede deshacer.
          </>
        }
        confirmLabel="Eliminar definitivamente"
        onCancel={() => setConfirming(null)}
        onConfirm={() => {
          if (selected) {
            pendingAction.current = 'delete'
            setActionError(null)
            void library.remove(selected.dir).then((accepted) => {
              if (accepted) return
              // The command never left the window: a stale build cannot know it.
              pendingAction.current = null
              setActionError(
                'El motor no reconoció la orden de borrar. Cierra Quique por completo y vuelve a abrirlo.',
              )
            })
          }
          setConfirming(null)
        }}
      />
    </div>
  )
}

function LibraryList({
  library,
  focusFilter,
  onMatchCalendar,
  matching = false,
}: {
  library: MeetingsController
  focusFilter?: number
  /** Present only while Google Calendar is connected. */
  onMatchCalendar?: () => void
  matching?: boolean
}) {
  const total = library.meetings.length
  const input = useRef<HTMLInputElement>(null)
  const tags = useMemo(() => collectTags(library.meetings), [library.meetings])
  const activeTag = tags.find((tag) => tag.toLowerCase() === library.filter.trim().toLowerCase()) ?? null

  useEffect(() => {
    // 0 is the initial value: arriving at the section should not steal the focus.
    if (focusFilter) input.current?.focus()
  }, [focusFilter])

  return (
    <div className="flex w-[304px] shrink-0 flex-col border-r border-line bg-chrome">
      <div className="shrink-0 border-b border-line px-2.5 py-2">
        <input
          ref={input}
          value={library.filter}
          onChange={(event) => library.setFilter(event.target.value)}
          placeholder="Filtrar por título, etiqueta o fecha"
          aria-label="Filtrar reuniones"
          aria-keyshortcuts="Control+F"
          className="h-[28px] w-full rounded-lg border border-line bg-bg px-2 text-[12.5px] text-ink outline-none placeholder:text-muted focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
        />
        {tags.length > 0 && (
          <div className="mt-1.5 flex flex-wrap gap-1" role="group" aria-label="Filtrar por etiqueta">
            {tags.map((tag) => {
              const active = activeTag === tag
              return (
                <button
                  key={tag}
                  type="button"
                  aria-pressed={active}
                  onClick={() => library.setFilter(active ? '' : tag)}
                  className={cx(
                    'rounded-full border px-1.5 py-0.5 text-[10.5px] transition-colors duration-[var(--dur-micro)]',
                    'focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent',
                    active
                      ? 'border-accent bg-accent-soft text-accent'
                      : 'border-line bg-control text-muted hover:text-ink',
                  )}
                >
                  {tag}
                </button>
              )
            })}
          </div>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-auto p-1.5">
        {!library.loaded && (
          <p className="px-2 py-6 text-center text-[12px] text-muted">Leyendo la biblioteca…</p>
        )}
        {library.loaded && total === 0 && (
          <p className="px-2 py-6 text-center text-[12px] text-muted">
            Sin reuniones guardadas.
            <br />
            Graba una desde Captura.
          </p>
        )}
        {library.loaded && total > 0 && library.filtered.length === 0 && (
          <p className="px-2 py-6 text-center text-[12px] text-muted">Ninguna reunión coincide.</p>
        )}

        {library.groups.map((group) => (
          <section key={group.label} className="mb-1">
            <h2 className="px-2 pt-2 pb-1 text-[10.5px] font-semibold uppercase tracking-wide text-muted">
              {group.label}
            </h2>
            <ul className="space-y-0.5">
              {group.meetings.map((meeting) => (
                <li key={meeting.dir}>
                  <button
                    type="button"
                    onClick={() => library.select(meeting.dir)}
                    aria-current={meeting.dir === library.selectedDir ? 'true' : undefined}
                    className={cx(
                      'w-full rounded-lg px-2 py-1.5 text-left transition-colors duration-[var(--dur-micro)]',
                      'focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent',
                      meeting.dir === library.selectedDir
                        ? 'bg-accent-soft text-accent'
                        : 'hover:bg-control',
                    )}
                  >
                    <span className="block truncate text-[12.5px] font-medium">{meeting.title}</span>
                    <span className="mt-0.5 flex items-center gap-1.5 text-[11px] text-muted">
                      <span className="truncate">
                        {formatMeetingDay(meeting.date)} · {formatMeetingTime(meeting.date)}
                      </span>
                      <span aria-hidden="true">·</span>
                      <span className="shrink-0 tabular-nums">{formatDuration(meeting.durationSeconds)}</span>
                      {!meeting.hasTranscript && (
                        <span className="shrink-0 rounded bg-warn-soft px-1 text-[10px] font-medium text-warn">
                          sin transcribir
                        </span>
                      )}
                    </span>
                    {meeting.tags.length > 0 && <RowTags tags={meeting.tags} />}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>

      <div className="flex shrink-0 items-center justify-between border-t border-line px-2.5 py-1.5 text-[11.5px] text-muted">
        <span>
          {!library.loaded
            ? 'Leyendo…'
            : library.filtered.length === total
              ? `${total} ${total === 1 ? 'reunión' : 'reuniones'}`
              : `${library.filtered.length} de ${total}`}
        </span>
        <Button size="sm" variant="ghost" onClick={library.refresh} disabled={library.busy}>
          <IconRefresh size={13} /> Actualizar
        </Button>
      </div>
      {onMatchCalendar && (
        <div className="shrink-0 border-t border-line px-2.5 py-1.5">
          <Button
            size="sm"
            variant="ghost"
            className="w-full justify-center"
            onClick={onMatchCalendar}
            disabled={library.busy || matching}
            title="Busca en Google Calendar el evento de cada reunión que todavía no tiene uno y la titula con él"
          >
            <IconMeetings size={13} /> {matching ? 'Buscando en el calendario…' : 'Titular con el calendario'}
          </Button>
        </div>
      )}
    </div>
  )
}

/** At most two tags on a row; the rest are counted, because the row is narrow. */
function RowTags({ tags }: { tags: string[] }) {
  const shown = tags.slice(0, 2)
  const rest = tags.length - shown.length
  return (
    <span className="mt-1 flex flex-wrap items-center gap-1">
      {shown.map((tag) => (
        <span key={tag} className="max-w-[110px] truncate rounded-full bg-control px-1.5 text-[10px] text-muted">
          {tag}
        </span>
      ))}
      {rest > 0 && <span className="text-[10px] text-muted">+{rest}</span>}
    </span>
  )
}

interface DetailProps {
  meeting: MeetingSummary
  library: MeetingsController
  engine: EngineSnapshot
  onRename: () => void
  onTranscribe: () => void
  onOptimize: () => void
  onDelete: () => void
  /** Marks an action as pending so a failure knows where to be shown. */
  onStartAction: (kind: Exclude<PendingAction, 'delete'>) => void
}

function MeetingDetail({
  meeting,
  library,
  engine,
  onRename,
  onTranscribe,
  onOptimize,
  onDelete,
  onStartAction,
}: DetailProps) {
  const tabs = useMemo(
    () =>
      [
        meeting.hasTranscript ? { id: 'transcript' as const } : null,
        meeting.hasImproved ? { id: 'improved' as const } : null,
        meeting.hasReport ? { id: 'report' as const } : null,
        meeting.hasAnalysis ? { id: 'analysis' as const } : null,
        // Always last and always there: the notes are the one tab nobody else
        // writes for you.
        { id: 'notes' as const },
      ].filter((tab): tab is { id: keyof typeof DOCUMENT_TITLES } => tab !== null),
    [meeting],
  )

  const active = tabs.some((tab) => tab.id === library.activeKind) ? library.activeKind : tabs[0]?.id

  // Converting only makes sense while a WAV is still there.
  const hasWav =
    meeting.audio?.toLowerCase().endsWith('.wav') === true ||
    meeting.tracks.some((track) => track.toLowerCase().endsWith('.wav'))

  const audio = playableAudio(meeting)
  // The mixed file is what makes one player; without it the tracks play on
  // their own and the folder offers to rebuild it.
  const missingMix = meeting.audio === null && meeting.tracks.length > 0
  const busySince = useSince(library.busy ? library.busyLabel : null)

  return (
    <article className="mx-auto w-full max-w-[820px] px-6 py-5">
      <header>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-[220px] flex-1">
            <h2 className="text-[17px] font-semibold leading-snug text-heading">{meeting.title}</h2>
            <p className="mt-1 text-[12px] text-muted">
              {formatMeetingDay(meeting.date)} · {formatMeetingTime(meeting.date)} ·{' '}
              {formatDuration(meeting.durationSeconds)}
              {meeting.audio ? ` · ${meeting.audio.endsWith('.mp3') ? 'MP3' : 'WAV'}` : ''}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <Button size="sm" onClick={onRename}>
              <IconPencil size={13} /> Renombrar
            </Button>
            {meeting.hasTranscript && (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  onStartAction('title')
                  void library.suggestTitle(meeting.dir)
                }}
                disabled={library.busy}
                title="Pide al proveedor un nombre de 4 a 8 palabras a partir de la transcripción"
              >
                <IconWand size={13} /> Proponer nombre
              </Button>
            )}
            <Button size="sm" variant="ghost" onClick={() => void library.openFolder(meeting)}>
              <IconFolder size={13} /> Abrir carpeta
            </Button>
            <Button
              size="sm"
              variant="danger"
              onClick={onDelete}
              disabled={library.busy}
              title={library.busy ? 'Espera a que termine la captura o el procesamiento' : undefined}
            >
              <IconTrash size={13} /> Eliminar
            </Button>
          </div>
        </div>

        <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
          {meeting.hasTranscript ? (
            <StatusPill tone="ok">Transcripción</StatusPill>
          ) : (
            <StatusPill tone="warn">Sin transcribir</StatusPill>
          )}
          {meeting.hasImproved && <StatusPill tone="idle">Mejorada</StatusPill>}
          {meeting.hasReport && <StatusPill tone="idle">Informe</StatusPill>}
          {meeting.hasAnalysis && <StatusPill tone="idle">Análisis</StatusPill>}
          {meeting.warnings.length > 0 && <StatusPill tone="warn">Grabación incompleta</StatusPill>}
        </div>

        {meeting.warnings.length > 0 && (
          <div className="mt-2 rounded-xl border border-line bg-warn-soft px-3 py-2">
            <p className="flex items-center gap-1.5 text-[11.5px] font-medium text-warn">
              <IconAlert size={13} /> La captura no salió completa
            </p>
            <ul className="mt-1 space-y-1 text-[11.5px] text-written">
              {meeting.warnings.map((warning) => (
                <li key={warning} className="flex gap-1.5">
                  <span aria-hidden="true">·</span>
                  <span className="min-w-0 flex-1">{warning}</span>
                </li>
              ))}
            </ul>
          </div>
        )}

        <TagEditor meeting={meeting} library={library} onStartAction={onStartAction} />

        {meeting.glossaries.length > 0 && (
          <p className="mt-1.5 flex flex-wrap items-center gap-1 text-[11.5px] text-muted">
            <IconBook size={12} />
            <span>
              {meeting.glossaries.length === 1
                ? `Glosario de ${meeting.glossaries[0]}, heredado de la etiqueta`
                : `Glosarios de ${meeting.glossaries.join(' y ')}, heredados de las etiquetas`}
            </span>
          </p>
        )}

        {meeting.hasTranscript && (
          <ParticipantsRow meeting={meeting} library={library} onStartAction={onStartAction} />
        )}

        {meeting.calendarEvent && (
          <p className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11.5px] text-muted">
            <IconMeetings size={12} />
            <span className="min-w-0">
              Evento del calendario: <span className="text-written">{meeting.calendarEvent.title}</span>
            </span>
            <button
              type="button"
              onClick={() => void library.unlinkCalendarEvent(meeting.dir)}
              disabled={library.busy}
              className="rounded px-1 underline decoration-dotted hover:text-accent focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:opacity-45"
            >
              Desvincular
            </button>
          </p>
        )}

        {audio.length > 0 && (
          <div className="mt-3 space-y-2 rounded-xl border border-line bg-card px-3 py-2">
            {missingMix && (
              <div className="flex items-start gap-2">
                <IconAlert size={13} className="mt-0.5 shrink-0 text-warn" />
                <p className="min-w-0 flex-1 text-[11.5px] text-muted">
                  Esta reunión no tiene el audio mezclado, así que se reproduce por pistas. Se pueden unir en un solo
                  archivo.
                </p>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => void library.remix(meeting.dir)}
                  disabled={library.busy}
                >
                  Unir las pistas
                </Button>
              </div>
            )}
            {audio.map((source) => (
              <div key={source.src}>
                {source.track && (
                  <p className="mb-0.5 text-[11px] font-medium uppercase tracking-wide text-muted">{source.label}</p>
                )}
                <AudioPlayer src={source.src} label={source.label} />
              </div>
            ))}
          </div>
        )}

        <div className="mt-3 flex flex-wrap items-center gap-1.5">
          {!meeting.hasTranscript && (
            <Button size="sm" variant="primary" onClick={onTranscribe} disabled={library.busy}>
              <IconWave size={13} /> Transcribir audio
            </Button>
          )}
          <Button size="sm" onClick={onOptimize} disabled={library.busy || !hasWav}>
            Convertir a MP3
          </Button>
          {meeting.hasTranscript && (!meeting.hasReport || !meeting.hasAnalysis) && (
            <Button
              size="sm"
              onClick={() => {
                onStartAction('summarize')
                void library.summarize(meeting.dir)
              }}
              disabled={library.busy}
              title={
                meeting.hasReport
                  ? 'Escribe el análisis que falta a partir de la transcripción'
                  : 'Envía la transcripción al proveedor y escribe el informe y el análisis'
              }
            >
              <IconBook size={13} /> {meeting.hasReport ? 'Generar el análisis' : 'Generar informe y análisis'}
            </Button>
          )}
          <Button size="sm" variant="ghost" onClick={() => void library.copyDocument()} disabled={!library.document}>
            <IconCopy size={13} /> {library.copied ? 'Copiado' : 'Copiar'}
          </Button>
          {library.busyLabel && (
            <span className="ml-1 inline-flex items-center gap-1.5 text-[11.5px] text-live">
              <span aria-hidden="true" className="spinner text-live" />
              {library.busyLabel}
              {busySince && <span className="text-muted tabular-nums">· {busySince}</span>}
            </span>
          )}
        </div>

        {library.busy && engine.state?.state === 'processing' && (
          <div className="mt-3 rounded-xl border border-line bg-card px-3 py-2">
            <ProgressIndicator
              progress={engine.progress}
              label={engine.state.detail || engine.state.title}
              ariaLabel="Progreso de la tarea de reunión"
            />
          </div>
        )}
      </header>

      {!meeting.hasTranscript && (
        <Card className="mt-4">
          <EmptyState
            icon={<IconWave />}
            title="Esta reunión solo tiene audio"
            description="Transcribe el audio para obtener la transcripción, el informe y el análisis. Mientras tanto, puedes ir escribiendo tus notas."
          />
        </Card>
      )}

      <div className="mt-4">
        <Tabs
          label="Documentos de la reunión"
          items={tabs.map((tab) => ({ id: tab.id, label: DOCUMENT_TITLES[tab.id] }))}
          value={active ?? tabs[0]!.id}
          onChange={(id) => library.setActiveKind(id as keyof typeof DOCUMENT_TITLES)}
        />
        {tabs.map((tab) => {
          const panel = library.documents[`${meeting.dir}:${tab.id}`]
          const value = active ?? tabs[0]!.id
          return (
            <TabPanel key={tab.id} id={tab.id} value={value}>
              <div className="py-3">
                {tab.id === 'notes' ? (
                  <NotesEditor
                    dir={meeting.dir}
                    text={library.notes}
                    loading={tab.id === value && library.notesLoading}
                    state={library.notesState}
                    onSave={library.saveNotes}
                  />
                ) : panel ? (
                  <Markdown text={panel.text} preserveLines={tab.id === 'transcript' || tab.id === 'improved'} />
                ) : tab.id === active && library.loadingDocument ? (
                  <Skeleton lines={6} />
                ) : tab.id === active ? (
                  <p className="text-[12.5px] text-muted">No se pudo leer el documento.</p>
                ) : null}
              </div>
            </TabPanel>
          )
        })}
      </div>
    </article>
  )
}

/**
 * The notes of one meeting: Markdown in a box that saves itself.
 *
 * Two things matter here and both are about not losing what someone typed: the
 * debounce is short enough to feel automatic, and leaving the tab or the meeting
 * flushes whatever is still waiting instead of dropping it.
 */
function NotesEditor({
  dir,
  text,
  loading,
  state,
  onSave,
}: {
  dir: string
  text: string | null
  loading: boolean
  state: NotesState
  onSave: (dir: string, text: string) => Promise<void>
}) {
  const [value, setValue] = useState(text ?? '')
  const [preview, setPreview] = useState(false)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const latest = useRef({ dir, text: text ?? '', pending: false })

  // Follow the meeting, and follow a late read — but never overwrite what the
  // user is in the middle of typing.
  useEffect(() => {
    if (latest.current.dir !== dir) {
      latest.current = { dir, text: text ?? '', pending: false }
      setValue(text ?? '')
      return
    }
    if (!latest.current.pending && text !== null) {
      latest.current.text = text
      setValue(text)
    }
  }, [dir, text])

  const flush = () => {
    if (timer.current) {
      clearTimeout(timer.current)
      timer.current = null
    }
    if (!latest.current.pending) return
    latest.current.pending = false
    void onSave(latest.current.dir, latest.current.text)
  }

  useEffect(() => () => {
    // Leaving the tab must not be how the last sentence gets lost.
    if (timer.current) clearTimeout(timer.current)
    if (latest.current.pending) {
      latest.current.pending = false
      void onSave(latest.current.dir, latest.current.text)
    }
  }, [])

  const change = (next: string) => {
    setValue(next)
    latest.current = { dir, text: next, pending: true }
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(flush, 800)
  }

  if (loading) return <Skeleton lines={6} />

  return (
    <div>
      <div className="flex flex-wrap items-center gap-1.5">
        <Button size="sm" variant={preview ? 'ghost' : 'secondary'} onClick={() => setPreview(false)}>
          <IconPencil size={12} /> Escribir
        </Button>
        <Button size="sm" variant={preview ? 'secondary' : 'ghost'} onClick={() => setPreview(true)}>
          <IconBook size={12} /> Vista previa
        </Button>
        <div className="flex-1" />
        <span aria-live="polite" className="text-[11.5px] text-muted">
          {state === 'saving' ? 'Guardando…' : state === 'saved' ? 'Guardado' : ''}
        </span>
      </div>

      {preview ? (
        value.trim() ? (
          <div className="mt-2 rounded-xl border border-line bg-card px-4 py-3">
            <Markdown text={value} />
          </div>
        ) : (
          <p className="mt-3 text-[12.5px] text-muted">Todavía no has escrito nada.</p>
        )
      ) : (
        <textarea
          value={value}
          onChange={(event) => change(event.target.value)}
          onBlur={flush}
          aria-label="Notas de la reunión"
          placeholder="Lo que quieras recordar de esta reunión: acuerdos, pendientes, a quién hay que llamar. Se guarda solo."
          spellCheck
          rows={14}
          className="mt-2 w-full resize-y rounded-xl border border-line bg-bg px-3 py-2 font-mono text-[12.5px] leading-relaxed text-ink outline-none placeholder:text-muted focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
        />
      )}
      <p className="mt-1.5 text-[11.5px] text-muted">
        Markdown. Se guarda en <span className="font-mono">meeting.json</span>, junto a la reunión, y el buscador lo
        encuentra como la transcripción.
      </p>
    </div>
  )
}

/** The tags of one meeting: one chip per tag, one box to add the next one. */
function TagEditor({
  meeting,
  library,
  onStartAction,
}: {
  meeting: MeetingSummary
  library: MeetingsController
  onStartAction: (kind: 'tags') => void
}) {
  const [draft, setDraft] = useState('')
  const [localError, setLocalError] = useState<string | null>(null)
  const optionsId = `tag-options-${meeting.dir}`
  const suggestions = library.knownTags.filter(
    (tag) => !meeting.tags.some((existing) => existing.toLowerCase() === tag.toLowerCase()),
  )

  const save = (tags: string[]) => {
    onStartAction('tags')
    void library.setTags(meeting.dir, tags)
  }

  const add = () => {
    // Same limits the engine enforces; catching them here keeps the chip in the
    // box instead of losing what the user just typed to a rejected round trip.
    const tag = draft.trim().replace(/\s+/g, ' ')
    if (!tag) return
    if (meeting.tags.length >= MAX_TAGS) {
      setLocalError(`Una reunión no puede tener más de ${MAX_TAGS} etiquetas.`)
      return
    }
    if (meeting.tags.some((existing) => existing.toLowerCase() === tag.toLowerCase())) {
      setDraft('')
      setLocalError(null)
      return
    }
    save([...meeting.tags, tag])
    setDraft('')
    setLocalError(null)
  }

  return (
    <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
      <span className="inline-flex items-center gap-1 text-[10.5px] font-semibold uppercase tracking-wide text-muted">
        <IconTag size={12} /> Etiquetas
      </span>
      {meeting.tags.map((tag) => (
        <span
          key={tag}
          className="inline-flex items-center gap-0.5 rounded-full border border-line bg-control py-0.5 pl-2 pr-0.5 text-[11.5px] text-written"
        >
          {tag}
          <IconButton
            label={`Quitar la etiqueta ${tag}`}
            disabled={library.busy}
            onClick={() => save(meeting.tags.filter((current) => current !== tag))}
          >
            <IconClose size={9} />
          </IconButton>
        </span>
      ))}
      <form
        className="flex items-center gap-1"
        onSubmit={(event) => {
          event.preventDefault()
          add()
        }}
      >
        <input
          value={draft}
          list={optionsId}
          maxLength={MAX_TAG_LENGTH}
          onChange={(event) => {
            setDraft(event.target.value)
            setLocalError(null)
          }}
          placeholder={meeting.tags.length === 0 ? 'Añadir una etiqueta' : 'Añadir otra'}
          aria-label="Añadir una etiqueta a la reunión"
          aria-describedby={localError ? `${optionsId}-error` : undefined}
          disabled={library.busy}
          className="h-[24px] w-[132px] rounded-full border border-line bg-bg px-2 text-[11.5px] text-ink outline-none placeholder:text-muted focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
        />
        <datalist id={optionsId}>
          {suggestions.map((tag) => (
            <option key={tag} value={tag} />
          ))}
        </datalist>
        <Button
          size="sm"
          type="submit"
          aria-label="Añadir la etiqueta"
          title="Añadir la etiqueta"
          disabled={library.busy || !draft.trim()}
          className="w-[26px] px-0"
        >
          <IconPlus size={12} />
        </Button>
      </form>
      {localError && (
        <span id={`${optionsId}-error`} className="text-[11px] text-warn">
          {localError}
        </span>
      )}
    </div>
  )
}

/** What a voice weighs in the meeting: how long it spoke, or how often. */
function speakingTime(speaker: Speaker): string {
  const turns = `${speaker.segments} ${speaker.segments === 1 ? 'intervención' : 'intervenciones'}`
  return speaker.seconds === null ? turns : `${turns} · ${formatDuration(speaker.seconds)}`
}

/** The voices of one meeting, with the names the user gave them. */
function ParticipantsRow({
  meeting,
  library,
  onStartAction,
}: {
  meeting: MeetingSummary
  library: MeetingsController
  onStartAction: (kind: 'participants' | 'summarize') => void
}) {
  // Bumped on every open, so the dialog starts from the names saved last.
  const [editing, setEditing] = useState(0)
  const [open, setOpen] = useState(false)
  const payload = library.participants
  if (!payload || payload.dir !== meeting.dir || payload.speakers.length === 0) return null
  const stale = payload.staleDocuments
  const staleLabel =
    stale.length === 2 ? 'El informe y el análisis se escribieron' : stale[0] === 'report' ? 'El informe se escribió' : 'El análisis se escribió'

  return (
    <>
      <div role="group" className="mt-1.5 flex flex-wrap items-center gap-1.5" aria-label="Participantes de la reunión">
        <span className="inline-flex items-center gap-1 text-[10.5px] font-semibold uppercase tracking-wide text-muted">
          <IconUsers size={12} /> Participantes
        </span>
        {payload.speakers.map((speaker) => (
          <span
            key={speaker.id}
            title={speaker.name ? `Transcrito como ${speaker.label}` : 'Sin nombre todavía'}
            className={cx(
              'inline-flex items-center rounded-full border border-line px-2 py-0.5 text-[11.5px]',
              speaker.name ? 'bg-control text-written' : 'border-dashed text-muted',
            )}
          >
            {speaker.name || speaker.label}
          </span>
        ))}
        <Button
          size="sm"
          variant="ghost"
          onClick={() => {
            setEditing((count) => count + 1)
            setOpen(true)
          }}
          disabled={library.busy}
          title={library.busy ? 'Espera a que termine la captura o el procesamiento' : 'Pon nombre a cada voz de la reunión'}
        >
          <IconPencil size={12} /> Nombrar
        </Button>
      </div>

      {stale.length > 0 && (
        <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[11.5px] text-muted">
          <IconAlert size={12} className="text-warn" />
          <span className="min-w-0 flex-1">{staleLabel} con los nombres anteriores.</span>
          <Button
            size="sm"
            variant="ghost"
            disabled={library.busy}
            title="Vuelve a escribirlos con los nombres actuales; los anteriores se guardan como .anterior.md"
            onClick={() => {
              onStartAction('summarize')
              void library.summarize(meeting.dir, { regenerate: true })
            }}
          >
            <IconRefresh size={12} /> Regenerar con los nombres
          </Button>
        </div>
      )}

      <ParticipantsDialog
        key={`${meeting.dir}:${editing}`}
        open={open}
        speakers={payload.speakers}
        onCancel={() => setOpen(false)}
        onConfirm={async (names) => {
          setOpen(false)
          if (Object.keys(names).length === 0) return
          onStartAction('participants')
          await library.saveParticipants(meeting.dir, names)
        }}
      />
    </>
  )
}

function ParticipantsDialog({
  open,
  speakers,
  onCancel,
  onConfirm,
}: {
  open: boolean
  speakers: Speaker[]
  onCancel: () => void
  /** Only the voices whose name changed. */
  onConfirm: (names: Record<string, string>) => Promise<void> | void
}) {
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(speakers.map((speaker) => [speaker.id, speaker.name])),
  )
  const invalid = speakers.find((speaker) => FORBIDDEN_NAME_CHARACTERS.test(values[speaker.id] ?? ''))

  const submit = () => {
    if (invalid) return
    const changed: Record<string, string> = {}
    for (const speaker of speakers) {
      const value = (values[speaker.id] ?? '').trim().replace(/\s+/g, ' ')
      if (value !== speaker.name) changed[speaker.id] = value
    }
    void onConfirm(changed)
  }

  return (
    <Dialog
      open={open}
      onClose={onCancel}
      title="Nombrar a los participantes"
      description="El nombre reemplaza a la etiqueta en la transcripción, la versión mejorada y el buscador. Déjalo vacío para volver a la etiqueta original."
      width={480}
      footer={
        <>
          <Button variant="ghost" onClick={onCancel}>
            Cancelar
          </Button>
          <Button variant="primary" onClick={submit} disabled={Boolean(invalid)}>
            Guardar nombres
          </Button>
        </>
      }
    >
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault()
          submit()
        }}
      >
        {speakers.map((speaker, index) => (
          <TextInput
            key={speaker.id}
            label={`${speaker.label} · ${speakingTime(speaker)}`}
            value={values[speaker.id] ?? ''}
            onChange={(value) => setValues((current) => ({ ...current, [speaker.id]: value }))}
            placeholder={speaker.label}
            maxLength={MAX_PARTICIPANT_NAME}
            autoFocus={index === 0}
            hint={
              invalid?.id === speaker.id ? (
                <span className="text-warn">El nombre no puede llevar corchetes, asteriscos ni comillas invertidas.</span>
              ) : undefined
            }
          />
        ))}
        {/* Enter submits from any field. */}
        <button type="submit" hidden />
      </form>
    </Dialog>
  )
}

function RenameDialog({
  open,
  title,
  onCancel,
  onConfirm,
}: {
  open: boolean
  title: string
  onCancel: () => void
  onConfirm: (title: string) => Promise<void> | void
}) {
  // The parent keys this component by folder, so a new meeting starts fresh.
  const [value, setValue] = useState(title)

  return (
    <Dialog
      open={open}
      onClose={onCancel}
      title="Renombrar reunión"
      description="El nombre se guarda en la carpeta de la reunión."
      width={440}
      footer={
        <>
          <Button variant="ghost" onClick={onCancel}>
            Cancelar
          </Button>
          <Button variant="primary" onClick={() => void onConfirm(value)} disabled={!value.trim()}>
            Guardar
          </Button>
        </>
      }
    >
      <form
        onSubmit={(event) => {
          event.preventDefault()
          void onConfirm(value)
        }}
      >
        <TextInput label="Nombre" value={value} onChange={setValue} autoFocus maxLength={120} />
      </form>
    </Dialog>
  )
}
